"""Write-side tools: bookings, payments, discounts, follow-ups, escalation, opt-out.

Every handler is deterministic and idempotent where it matters. The model can *ask* to
book a slot; this module decides whether that slot exists, whether the lead is allowed
to be contacted, and what the discount policy permits.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import select

from app import clock
from app.agent import memory
from app.agent.guardrails import (
    can_contact,
    check_discount,
    detect_opt_out,
    opt_out_scope_to_flags,
)
from app.agent.schemas import (
    BookTestRideArgs,
    CallbackArgs,
    CancelArgs,
    DiscountArgs,
    EscalateArgs,
    OptOutArgs,
    PaymentLinkArgs,
    RecordFactArgs,
    RescheduleArgs,
    ScheduleFollowUpArgs,
    SlotsArgs,
    UpdateLeadArgs,
)
from app.agent.tool_context import ToolContext, ToolError
from app.audit import write as audit
from app.catalog import get_product
from app.channels import outbox
from app.clock import IST
from app.db.models import Booking, DiscountRequest, FollowUp, Payment
from app.escalations import ensure_escalation
from app.formatting import inr
from app.policy_store import get_policy
from app.settings import business

LEAD_FIELD_WHITELIST = {
    "name",
    "city",
    "language",
    "preferred_channel",
    "preferred_time_window",
    "email",
    "phone_e164",
}


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _parse_when(text: str, *, default_hour: int = 11) -> datetime:
    """Parse 'tomorrow 11:00', 'today 5pm', 'in 2 days' or ISO into IST-aware time."""
    raw = (text or "").strip()
    now = clock.now_ist()

    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(IST)
    except ValueError:
        pass

    lowered = raw.lower()
    day = now.date()
    if "tomorrow" in lowered or "kal" in lowered:
        day += timedelta(days=1)
    elif "day after" in lowered or "parso" in lowered:
        day += timedelta(days=2)
    elif "next week" in lowered:
        day += timedelta(days=7)

    in_match = re.search(r"in\s+(\d+)\s*(hour|hr|day|week)", lowered)
    if in_match:
        amount = int(in_match.group(1))
        unit = in_match.group(2)
        delta = {
            "hour": timedelta(hours=amount),
            "hr": timedelta(hours=amount),
            "day": timedelta(days=amount),
            "week": timedelta(weeks=amount),
        }[unit]
        return (now + delta).replace(second=0, microsecond=0)

    hour = default_hour
    minute = 0
    time_match = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", lowered)
    if time_match:
        hour = int(time_match.group(1))
        minute = int(time_match.group(2) or 0)
        meridiem = time_match.group(3)
        if meridiem == "pm" and hour < 12:
            hour += 12
        if meridiem == "am" and hour == 12:
            hour = 0
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            hour, minute = default_hour, 0
    return datetime.combine(day, time(hour, minute), tzinfo=IST)


def _parse_slot(slot: str) -> datetime:
    parsed = _parse_when(slot, default_hour=10)
    if parsed.minute not in {0, 30}:
        raise ToolError("invalid_arguments", "Test ride slots start on the hour or half hour")
    if parsed < clock.now_ist() - timedelta(minutes=5):
        raise ToolError("invalid_arguments", "That slot is in the past")
    return parsed


def _slot_grid(city: str, days: int) -> list[datetime]:
    cfg = business()["test_ride"]
    today = clock.now_ist().date()
    grid: list[datetime] = []
    for offset in range(1, days + 1):
        date = today + timedelta(days=offset)
        for slot in cfg["slots"]:
            hour, minute = (int(x) for x in slot.split(":"))
            grid.append(datetime.combine(date, time(hour, minute), tzinfo=IST))
    return grid


def _taken_slots(ctx: ToolContext) -> set[datetime]:
    rows = ctx.db.execute(
        select(Booking.slot_start).where(Booking.status.in_(["tentative", "confirmed"]))
    ).scalars()
    return {_as_aware_ist(row) for row in rows}


def _as_aware_ist(value: datetime) -> datetime:
    return value.astimezone(IST) if value.tzinfo else value.replace(tzinfo=IST)


def _valid_city(city: str) -> str:
    cities = business()["test_ride"]["cities"]
    for known in cities:
        if known.lower() == (city or "").strip().lower():
            return known
    raise ToolError("unsupported_city", f"Test rides are available in: {', '.join(cities)}")


def _queue_message(ctx: ToolContext, body: str, key: str, channel: str | None = None) -> int:
    """Queue + attempt delivery on the first channel the customer actually allows."""
    policy = get_policy(ctx.db)
    candidates = [
        channel or ctx.lead.preferred_channel,
        "whatsapp",
        "email",
        "web_chat",
    ]
    target = "web_chat"
    for candidate in candidates:
        if not candidate:
            continue
        if can_contact(ctx.lead, candidate, policy, at=clock.now(), direction="outbound").allowed:
            target = candidate
            break
    row = outbox.queue(ctx.db, ctx.lead, target, body, idempotency_key=key)
    outbox.deliver(ctx.db, row)
    return row.id


def _get_booking(ctx: ToolContext, booking_id: int) -> Booking:
    booking = ctx.db.get(Booking, booking_id)
    if booking is None or booking.lead_id != ctx.lead.id:
        raise ToolError("not_found", f"No booking {booking_id} for this customer")
    return booking


# --------------------------------------------------------------------------- #
# test rides
# --------------------------------------------------------------------------- #
def check_test_ride_slots(ctx: ToolContext, args: SlotsArgs) -> dict[str, Any]:
    city = _valid_city(args.city)
    days = {"next_3_days": 3, "tomorrow": 1, "next_week": 7}.get(args.date_range, 3)
    taken = _taken_slots(ctx)
    location = f"Ather Experience Centre, {city}"
    slots = []
    for start in _slot_grid(city, days):
        if start in taken:
            continue
        slots.append(
            {
                "start": start.isoformat(),
                "location": location,
                "city": city,
                "label": start.strftime("%a %d %b, %I:%M %p").replace(" 0", " "),
            }
        )
        if len(slots) >= 6:
            break
    return {"city": city, "slots": slots, "count": len(slots)}


def book_test_ride(ctx: ToolContext, args: BookTestRideArgs) -> dict[str, Any]:
    product = get_product(ctx.db, args.product_id)
    if product is None:
        raise ToolError("not_found", f"Unknown product '{args.product_id}'")
    if not ctx.lead.phone_e164:
        raise ToolError("invalid_lead", "A phone number is required to confirm a test ride")
    start = _parse_slot(args.slot)

    # Idempotency first: if *this* customer already holds the slot, re-asking must confirm it
    # rather than report it as taken. The generic taken-check below would otherwise refuse the
    # customer's own booking and send the agent off to offer a different time.
    existing = ctx.db.execute(
        select(Booking).where(
            Booking.lead_id == ctx.lead.id,
            Booking.slot_start == start,
            Booking.status.in_(["tentative", "confirmed"]),
        )
    ).scalar_one_or_none()
    if existing:
        return {
            "booking_id": existing.id,
            "product_id": existing.product_id,
            "slot_start": start.isoformat(),
            "location": existing.location,
            "status": existing.status,
            "note": "already booked",
        }

    if start in _taken_slots(ctx):
        raise ToolError(
            "slot_taken", "That slot has just been booked. Offer another from the list."
        )

    location = (
        args.location
        or f"Ather Experience Centre, {ctx.lead.city or business()['brand']['default_city']}"
    )
    booking = Booking(
        lead_id=ctx.lead.id,
        product_id=product["id"],
        slot_start=start,
        location=location,
        status="confirmed",
    )
    ctx.db.add(booking)
    ctx.lead.stage = "test_ride_booked"
    if ctx.lead.status in {"new", "contacted"}:
        ctx.lead.status = "qualified"
    ctx.db.commit()
    ctx.db.refresh(booking)

    label = start.strftime("%a %d %b, %I:%M %p").replace(" 0", " ")
    _queue_message(
        ctx,
        f"Your {product['name']} test ride is confirmed for {label} at {location}. "
        "Carry a valid two-wheeler licence. Reply here to reschedule.",
        key=f"booking-{booking.id}-confirmation",
    )
    audit(
        ctx.db,
        actor="agent",
        action="test_ride_booked",
        entity="booking",
        entity_id=booking.id,
        diff={"product_id": product["id"], "slot": start.isoformat(), "trace": ctx.trace_id},
    )
    return {
        "booking_id": booking.id,
        "product_id": product["id"],
        "product_name": product["name"],
        "slot_start": start.isoformat(),
        "location": location,
        "status": booking.status,
        "confirmation_queued": True,
    }


def reschedule_test_ride(ctx: ToolContext, args: RescheduleArgs) -> dict[str, Any]:
    booking = _get_booking(ctx, args.booking_id)
    if booking.status in {"cancelled", "completed"}:
        raise ToolError("invalid_state", f"Booking is {booking.status}")
    new_start = _parse_slot(args.new_slot)
    if new_start in _taken_slots(ctx):
        raise ToolError("slot_taken", "That slot is taken; offer another")
    old = booking.slot_start
    booking.slot_start = new_start
    booking.status = "confirmed"
    ctx.db.commit()
    label = new_start.strftime("%a %d %b, %I:%M %p").replace(" 0", " ")
    _queue_message(
        ctx,
        f"Your test ride is moved to {label} at {booking.location}.",
        key=f"booking-{booking.id}-reschedule-{new_start.isoformat()}",
    )
    audit(
        ctx.db,
        actor="agent",
        action="test_ride_rescheduled",
        entity="booking",
        entity_id=booking.id,
        diff={"from": old.isoformat(), "to": new_start.isoformat()},
    )
    return {
        "booking_id": booking.id,
        "slot_start": new_start.isoformat(),
        "location": booking.location,
        "status": booking.status,
    }


def cancel_test_ride(ctx: ToolContext, args: CancelArgs) -> dict[str, Any]:
    booking = _get_booking(ctx, args.booking_id)
    booking.status = "cancelled"
    ctx.db.commit()
    audit(
        ctx.db,
        actor="agent",
        action="test_ride_cancelled",
        entity="booking",
        entity_id=booking.id,
        diff={"reason": args.reason},
    )
    return {"booking_id": booking.id, "status": "cancelled", "reason": args.reason}


# --------------------------------------------------------------------------- #
# payments
# --------------------------------------------------------------------------- #
def create_payment_link(ctx: ToolContext, args: PaymentLinkArgs) -> dict[str, Any]:
    booking = _get_booking(ctx, args.booking_id)
    if booking.status == "cancelled":
        raise ToolError("invalid_state", "Cannot take payment for a cancelled booking")
    cfg = business()["payment"]
    amount = float(args.amount or cfg["booking_amount_inr"])
    token = uuid.uuid4().hex[:12]
    link = f"https://pay.simulated.local/{token}"
    payment = Payment(
        lead_id=ctx.lead.id, booking_id=booking.id, amount=amount, status="pending", link=link
    )
    ctx.db.add(payment)
    ctx.db.commit()
    ctx.db.refresh(payment)
    _queue_message(
        ctx,
        f"Booking amount of {inr(amount)}: {link} (simulated, valid {cfg['link_ttl_hours']}h)",
        key=f"payment-{payment.id}-link",
    )
    audit(
        ctx.db,
        actor="agent",
        action="payment_link_created",
        entity="payment",
        entity_id=payment.id,
        diff={"amount": amount, "simulated": cfg["simulated"]},
    )
    return {
        "payment_id": payment.id,
        "booking_id": booking.id,
        "amount": amount,
        "link": link,
        "status": payment.status,
        "ttl_hours": cfg["link_ttl_hours"],
        "simulated": cfg["simulated"],
    }


# --------------------------------------------------------------------------- #
# discounts
# --------------------------------------------------------------------------- #
def request_discount(ctx: ToolContext, args: DiscountArgs) -> dict[str, Any]:
    policy = get_policy(ctx.db)
    product = get_product(ctx.db, args.product_id) if args.product_id else None
    decision = check_discount(args.percent, product, policy)

    escalation_id = None
    if decision.decision in {"escalated", "denied"}:
        escalation, _ = ensure_escalation(
            ctx.db,
            ctx.lead.id,
            "discount_above_authority",
            (
                f"Discount request {args.percent:g}% on {args.product_id or 'unspecified product'}. "
                f"{args.justification}"
            ),
            severity=(
                "medium"
                if args.percent <= float(policy["discount"]["hard_ceiling_pct"])
                else "high"
            ),
        )
        escalation_id = escalation.id

    row = DiscountRequest(
        lead_id=ctx.lead.id,
        product_id=args.product_id,
        requested_pct=args.percent,
        decision=decision.decision,
        reason=decision.reason,
    )
    ctx.db.add(row)
    ctx.db.commit()
    audit(
        ctx.db,
        actor="agent",
        action="discount_requested",
        entity="lead",
        entity_id=ctx.lead.id,
        diff={**decision.as_dict(), "justification": args.justification},
    )
    return {
        **decision.as_dict(),
        "product_id": args.product_id,
        "escalation_id": escalation_id,
    }


# --------------------------------------------------------------------------- #
# lead updates, facts, follow-ups, escalation
# --------------------------------------------------------------------------- #
def update_lead(ctx: ToolContext, args: UpdateLeadArgs) -> dict[str, Any]:
    changed: dict[str, Any] = {}
    rejected: list[str] = []
    for key, value in args.fields.items():
        if key not in LEAD_FIELD_WHITELIST:
            rejected.append(key)
            continue
        old = getattr(ctx.lead, key, None)
        if old != value:
            setattr(ctx.lead, key, value)
            changed[key] = {"from": old, "to": value}
    ctx.db.commit()
    if changed:
        audit(
            ctx.db,
            actor="agent",
            action="lead_updated",
            entity="lead",
            entity_id=ctx.lead.id,
            diff=changed,
        )
    return {"updated": changed, "rejected_fields": rejected}


def record_fact(ctx: ToolContext, args: RecordFactArgs) -> dict[str, Any]:
    result = memory.record_fact(
        ctx.db,
        ctx.lead.id,
        args.key,
        args.value,
        confidence=args.confidence,
        message_id=None,
    )
    return result.as_dict()


def schedule_callback(ctx: ToolContext, args: CallbackArgs) -> dict[str, Any]:
    policy = get_policy(ctx.db)
    channel = args.channel if args.channel in {"call", "whatsapp", "email"} else "call"
    decision = can_contact(ctx.lead, channel, policy, at=clock.now(), direction="outbound")
    if not decision.allowed and "consent" in decision.reason:
        raise ToolError(
            "consent_required",
            f"The customer has not consented to {channel}. Ask which channel they prefer.",
        )
    due = _parse_when(args.when)
    followup = FollowUp(
        lead_id=ctx.lead.id,
        due_at=due.astimezone(UTC),
        channel=channel,
        reason=(args.reason or "callback requested")[:150],
        status="pending",
        attempt_no=1,
        created_by="planner",
        idempotency_key=f"callback-{ctx.lead.id}-{due.isoformat()}",
        policy_decision_json={
            "source": "schedule_callback",
            "requested_at": clock.now().isoformat(),
        },
    )
    ctx.db.add(followup)
    ctx.db.commit()
    ctx.db.refresh(followup)
    return {
        "followup_id": followup.id,
        "when": due.isoformat(),
        "channel": channel,
        "status": followup.status,
    }


def schedule_followup(ctx: ToolContext, args: ScheduleFollowUpArgs) -> dict[str, Any]:
    return schedule_callback(
        ctx,
        CallbackArgs(when=args.due_at, channel=args.channel, reason=args.reason),
    )


def escalate_to_human(ctx: ToolContext, args: EscalateArgs) -> dict[str, Any]:
    severities = business()["escalation"]["severities"]
    severity = args.severity if args.severity in severities else "medium"
    escalation, _ = ensure_escalation(
        ctx.db,
        ctx.lead.id,
        reason=(
            args.reason
            if args.reason in business()["escalation"]["reasons"]
            else "explicit_request"
        ),
        summary=args.summary,
        severity=severity,
    )
    ctx.lead.stage = "escalated"
    ctx.db.commit()
    audit(
        ctx.db,
        actor="agent",
        action="escalated_to_human",
        entity="escalation",
        entity_id=escalation.id,
        diff={"reason": args.reason, "severity": severity, "trace": ctx.trace_id},
    )
    return {
        "escalation_id": escalation.id,
        "status": escalation.status,
        "severity": severity,
        "reason": escalation.reason,
    }


def record_opt_out(ctx: ToolContext, args: OptOutArgs) -> dict[str, Any]:
    policy = get_policy(ctx.db)
    scope = args.scope if args.scope in {"all", "whatsapp", "email", "call"} else "all"
    flags = opt_out_scope_to_flags(scope)
    if flags.get("whatsapp"):
        ctx.lead.consent_whatsapp = False
    if flags.get("email"):
        ctx.lead.consent_email = False
    if flags.get("call"):
        ctx.lead.consent_call = False
    if scope == "all":
        ctx.lead.do_not_contact = True
    ctx.lead.opted_out_at = clock.now()
    ctx.lead.stage = "opted_out"
    cancelled = 0
    for followup in ctx.db.execute(
        select(FollowUp).where(FollowUp.lead_id == ctx.lead.id, FollowUp.status == "pending")
    ).scalars():
        followup.status = "cancelled"
        cancelled += 1
    ctx.db.commit()
    audit(
        ctx.db,
        actor="agent",
        action="opt_out",
        entity="lead",
        entity_id=ctx.lead.id,
        diff={
            "scope": scope,
            "cancelled_followups": cancelled,
            "policy": policy["followups"]["stop_on"],
        },
    )
    # The confirmation is written by the orchestrator as a transactional message:
    # do_not_contact is already set here, so routing it through the normal gate
    # would (correctly) block it.
    return {
        "scope": scope,
        "do_not_contact": ctx.lead.do_not_contact,
        "cancelled_followups": cancelled,
        "opted_out_at": ctx.lead.opted_out_at.isoformat(),
    }


def confirm_opt_out_from_text(ctx: ToolContext, text: str) -> dict[str, Any] | None:
    """Used by the pre-LLM gate; returns the tool-shaped result or None."""
    match = detect_opt_out(text)
    if not match.matched:
        return None
    return record_opt_out(ctx, OptOutArgs(scope=match.scope))
