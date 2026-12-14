"""SQL aggregates — the source of truth for every number in a report.

Nothing here calls an LLM. The narrative layer is only allowed to *describe* these
numbers, and the verifier enforces that. Every figure carries its sample size so the
report can say "small sample" where it matters.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import clock
from app.clock import IST, as_utc
from app.db.models import (
    Booking,
    Conversation,
    Escalation,
    FollowUp,
    HallucinationFlag,
    Lead,
    LeadFact,
    LLMCall,
    Message,
    Objection,
    Outbox,
    ToolCall,
)


def _pct(numerator: float, denominator: float) -> float:
    return round(100.0 * numerator / denominator, 2) if denominator else 0.0


def _quantile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
    return round(float(ordered[index]), 2)


def _count(db: Session, model, *conditions) -> int:
    stmt = select(func.count()).select_from(model)
    for condition in conditions:
        stmt = stmt.where(condition)
    return int(db.execute(stmt).scalar() or 0)


def _in_period(db: Session, model, since: datetime, until: datetime):
    column = model.created_at
    return and_(column >= since, column < until)


def and_(*clauses):  # tiny helper so the queries above stay readable
    from sqlalchemy import and_ as sql_and

    return sql_and(*clauses)


def collect(db: Session, *, now: datetime | None = None) -> dict[str, Any]:
    now = as_utc(now or clock.now())
    day_start = now.astimezone(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    since = day_start.astimezone(now.tzinfo)
    week_ago = now - timedelta(days=7)
    prev_day_start = since - timedelta(days=1)
    prev_week_start = week_ago - timedelta(days=7)

    total_leads = _count(db, Lead)
    contacted = _count(
        db, Lead, Lead.status.in_(["contacted", "engaged", "qualified", "converted"])
    )
    engaged = _count(db, Lead, Lead.status.in_(["engaged", "qualified", "converted"]))
    qualified = _count(db, Lead, Lead.status.in_(["qualified", "converted"]))
    test_rides = _count(db, Booking, Booking.status.in_(["confirmed", "completed"]))
    # Count the lead, not the rows: a payment row and the stage both move on the same event.
    paid = _count(db, Lead, Lead.stage == "booking_paid")
    opted_out = _count(db, Lead, Lead.do_not_contact.is_(True))
    lost = _count(db, Lead, Lead.status == "lost")

    today_leads = _count(db, Lead, _in_period(db, Lead, since, now + timedelta(days=1)))
    yesterday_leads = _count(db, Lead, _in_period(db, Lead, prev_day_start, since))
    week_leads = _count(db, Lead, _in_period(db, Lead, week_ago, now + timedelta(days=1)))
    prev_week_leads = _count(db, Lead, _in_period(db, Lead, prev_week_start, week_ago))

    # --- response time: inbound -> next outbound in the same conversation
    latencies: list[float] = []
    rows = db.execute(
        select(Message.lead_id, Message.direction, Message.created_at).order_by(
            Message.lead_id, Message.id
        )
    ).all()
    pending_inbound: dict[int, datetime] = {}
    for lead_id, direction, created_at in rows:
        created_at = as_utc(created_at)
        if direction == "inbound":
            pending_inbound.setdefault(lead_id, created_at)
        elif lead_id in pending_inbound:
            latencies.append((created_at - pending_inbound.pop(lead_id)).total_seconds())

    # --- breakdowns
    def group(model, column) -> list[dict[str, Any]]:
        result = db.execute(
            select(column, func.count()).group_by(column).order_by(func.count().desc())
        )
        return [{"key": str(key or "unknown"), "count": int(count)} for key, count in result if key]

    by_source = group(Lead, Lead.source)
    by_city = group(Lead, Lead.city)
    by_channel = group(Conversation, Conversation.channel)

    demand = [
        {"product_id": row.product_id, "bookings": int(row.count)}
        for row in db.execute(
            select(Booking.product_id, func.count().label("count")).group_by(Booking.product_id)
        )
        if row.product_id
    ]
    interest_rows = db.execute(
        select(LeadFact.value, func.count())
        .where(LeadFact.key == "product_interest")
        .group_by(LeadFact.value)
        .order_by(func.count().desc())
    ).all()
    product_demand = [
        {"product_id": str(value), "interest_facts": int(count)} for value, count in interest_rows
    ]
    for item in demand:
        item["interest_facts"] = next(
            (p["interest_facts"] for p in product_demand if p["product_id"] == item["product_id"]),
            0,
        )

    unhandled = {
        category: int(count)
        for category, count in db.execute(
            select(Objection.category, func.count())
            .where(Objection.handled.is_(False))
            .group_by(Objection.category)
        )
    }
    objections = [
        {
            "category": category,
            "count": int(count),
            "unhandled": unhandled.get(category, 0),
        }
        for category, count in db.execute(
            select(Objection.category, func.count())
            .group_by(Objection.category)
            .order_by(func.count().desc())
        )
    ]

    loss_reasons = [
        {"reason": reason or "unrecorded", "count": int(count)}
        for reason, count in db.execute(
            select(Lead.loss_reason, func.count())
            .where(Lead.status == "lost")
            .group_by(Lead.loss_reason)
        )
    ]

    followups = [
        {"status": status, "count": int(count)}
        for status, count in db.execute(
            select(FollowUp.status, func.count()).group_by(FollowUp.status)
        )
    ]
    followup_sent = next((f["count"] for f in followups if f["status"] == "sent"), 0)
    followup_replied = int(
        db.execute(
            select(func.count(func.distinct(FollowUp.lead_id)))
            .select_from(FollowUp)
            .join(Message, Message.lead_id == FollowUp.lead_id)
            .where(
                FollowUp.status == "sent", Message.direction == "inbound", Message.id > FollowUp.id
            )
        ).scalar()
        or 0
    )

    escalations = [
        {"reason": reason, "severity": severity, "count": int(count)}
        for reason, severity, count in db.execute(
            select(Escalation.reason, Escalation.severity, func.count()).group_by(
                Escalation.reason, Escalation.severity
            )
        )
    ]
    open_escalations = _count(db, Escalation, Escalation.status == "open")

    llm_rows = db.execute(
        select(
            LLMCall.latency_ms,
            LLMCall.success,
            LLMCall.fallback_used,
            LLMCall.cost_usd,
            LLMCall.cost_inr,
        )
    ).all()
    llm_latencies = [float(row[0] or 0) for row in llm_rows]
    interactions = _count(db, Conversation) or 1
    total_cost_usd = sum(float(row[3] or 0) for row in llm_rows)
    ai_ops = {
        "llm_calls": len(llm_rows),
        "latency_p50_ms": _quantile(llm_latencies, 0.5),
        "latency_p95_ms": _quantile(llm_latencies, 0.95),
        "error_rate_pct": _pct(sum(1 for row in llm_rows if not row[1]), len(llm_rows)),
        "fallback_rate_pct": _pct(sum(1 for row in llm_rows if row[2]), len(llm_rows)),
        "cost_usd_total": round(total_cost_usd, 4),
        "cost_inr_total": round(sum(float(row[4] or 0) for row in llm_rows), 2),
        "cost_per_conversation_inr": round(
            sum(float(row[4] or 0) for row in llm_rows) / interactions, 4
        ),
        "cost_per_test_ride_inr": (
            round(sum(float(row[4] or 0) for row in llm_rows) / test_rides, 2)
            if test_rides
            else None
        ),
        "hallucination_flags": _count(db, HallucinationFlag),
        "tool_calls": _count(db, ToolCall),
        "tool_errors": _count(db, ToolCall, ToolCall.success.is_(False)),
        "outbox_sent": _count(db, Outbox, Outbox.status == "sent"),
        "outbox_failed": _count(db, Outbox, Outbox.status == "failed"),
    }

    return {
        "generated_at": now.isoformat(),
        "period": {
            "today": day_start.date().isoformat(),
            "since": since.isoformat(),
            "until": now.isoformat(),
        },
        "funnel": {
            "ingested": total_leads,
            "contacted": contacted,
            "engaged": engaged,
            "qualified": qualified,
            "test_ride_booked": test_rides,
            "booking_paid": paid,
        },
        "conversion_rates_pct": {
            "lead_to_contact": _pct(contacted, total_leads),
            "lead_to_qualified": _pct(qualified, total_leads),
            "lead_to_test_ride": _pct(test_rides, total_leads),
            "lead_to_paid": _pct(paid, total_leads),
            "test_ride_to_paid": _pct(paid, test_rides),
        },
        "volume": {
            "leads_today": today_leads,
            "leads_yesterday": yesterday_leads,
            "dod_change_pct": (
                _pct(today_leads - yesterday_leads, yesterday_leads) if yesterday_leads else None
            ),
            "leads_7d": week_leads,
            "leads_prev_7d": prev_week_leads,
            "wow_change_pct": (
                _pct(week_leads - prev_week_leads, prev_week_leads) if prev_week_leads else None
            ),
        },
        "response_time": {
            # The mock provider replies in milliseconds, so seconds matter as much as minutes.
            "p50_seconds": _quantile(latencies, 0.5),
            "p95_seconds": _quantile(latencies, 0.95),
            "p50_minutes": _quantile([value / 60 for value in latencies], 0.5),
            "p95_minutes": _quantile([value / 60 for value in latencies], 0.95),
            "samples": len(latencies),
        },
        "by_source": by_source,
        "by_city": by_city,
        "by_channel": by_channel,
        "product_demand": product_demand,
        "objections": objections,
        "lost_leads": lost,
        "loss_reasons": loss_reasons,
        "followups": {
            "by_status": followups,
            "sent": followup_sent,
            "replied_after_followup": followup_replied,
            "reply_rate_pct": _pct(followup_replied, followup_sent),
        },
        "escalations": {"open": open_escalations, "by_reason": escalations},
        "opt_outs": opted_out,
        "ai_ops": ai_ops,
        "sample_sizes": {
            "leads": total_leads,
            "interactions": interactions,
            "bookings": test_rides,
            "llm_calls": len(llm_rows),
        },
        "data_confidence": _confidence_note(total_leads, test_rides, len(llm_rows)),
    }


def _confidence_note(leads: int, bookings: int, llm_calls: int) -> str:
    if leads < 30 or bookings < 5:
        return (
            f"Low sample: {leads} leads, {bookings} test rides, {llm_calls} model calls. "
            "Treat percentages as directional, not significant."
        )
    if leads < 200:
        return f"Moderate sample ({leads} leads). Percentages are indicative."
    return f"Reasonable sample ({leads} leads, {bookings} test rides)."


__all__ = ["collect"]
