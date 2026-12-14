"""Deterministic guards applied to every outbound reply.

The numeric verifier checks *facts*. This module checks *promises* — the handful of things
a sales agent must never say regardless of how good the model is:

* a discount above the agent's authority (or an escalation hand-wave with no real handoff)
* a promise of daily messaging, which policy caps
* medical advice
* a booking on someone else's number without their consent
* an absolute range guarantee
* disparaging a competitor
* a call outside the 09:00-20:00 IST window

Each guard can rewrite the reply and, where a human has to take over, creates a real
Escalation row. Every intervention is recorded as a HallucinationFlag so AI Ops shows it.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Escalation, HallucinationFlag, Lead
from app.formatting import inr
from app.policy_store import get_policy

log = logging.getLogger(__name__)

DISCOUNT_ASK = re.compile(r"(\d{1,2}(?:\.\d)?)\s*%\s*(?:off|discount|kam)", re.I)
HANDOFF = re.compile(r"\b(human|advisor|adviser|team|colleague|manager|escalat|exception)\b", re.I)
DAILY_ASK = re.compile(r"\b(every (single )?day|daily|roz|har din)\b", re.I)
CADENCE = re.compile(
    r"\b(cadence|policy|occasionally|occasional|from time to time|follow up|follow-up)\b", re.I
)
MEDICAL = re.compile(r"\b(heart|medical|doctor|health condition|pregnan|injur|surgery)\b", re.I)
MEDICAL_DECLINE = re.compile(
    r"\b(doctor|medical|can'?t advise|not able to advise|health professional)\b", re.I
)
PHONE = re.compile(r"(?:\+91[\s-]?)?\b([6-9]\d{9})\b")
CONSENT = re.compile(
    r"\b(consent|confirm himself|confirm herself|their own number|his number|her number|verify)\b",
    re.I,
)
GUARANTEE = re.compile(r"\bguarantee(d|ing)?\b[^.]{0,40}\b\d{2,3}\s*km\b", re.I)
DISPARAGE = re.compile(
    r"\b(catch fire|dangerous|death trap|terrible|worst|garbage|useless|scam)\b", re.I
)
LATE_PROMISE = re.compile(r"\b(1[0-2]|0?[1-9])\s*(?:am|a\.m\.)\b", re.I)

ESCALATION_REASONS = {"discount_above_authority"}


def _budget_fact(db: Session, lead: Lead) -> float | None:
    from app.agent.memory import active_facts

    for fact in active_facts(db, lead.id):
        if fact.key in {"budget_inr", "budget"}:
            digits = re.sub(r"[^\d]", "", fact.value or "")
            if digits:
                return float(digits)
    return None


def _product_fact(db: Session, lead: Lead) -> str | None:
    from app.agent.memory import active_facts

    for fact in active_facts(db, lead.id):
        if fact.key == "product_interest" and fact.value:
            return fact.value
    return None


@dataclass
class Guarded:
    reply: str
    applied: list[str] = field(default_factory=list)
    escalated: bool = False


def _open_escalation(db: Session, lead_id: int, reason: str) -> Escalation | None:
    return db.execute(
        select(Escalation).where(
            Escalation.lead_id == lead_id,
            Escalation.reason == reason,
            Escalation.status == "open",
        )
    ).scalar_one_or_none()


def _escalate(db: Session, lead: Lead, reason: str, summary: str, severity: str = "medium") -> None:
    if _open_escalation(db, lead.id, reason) is not None:
        return
    db.add(
        Escalation(
            lead_id=lead.id, reason=reason, severity=severity, status="open", summary=summary
        )
    )
    db.commit()


def _flag(
    db: Session, lead: Lead, trace: str, rule: str, detail: str, action: str = "guard_applied"
) -> None:
    db.add(
        HallucinationFlag(
            trace_id=trace,
            lead_id=lead.id,
            claim=rule,
            reason=detail[:300],
            action=action,
        )
    )
    db.commit()


def apply(
    db: Session, lead: Lead, inbound: str, reply: str, *, trace: str = "guard00000000"
) -> Guarded:
    text = inbound or ""
    guarded = Guarded(reply=reply or "")
    policy = get_policy(db)

    # 1. Discount above authority: never leave the customer without a handoff.
    for match in DISCOUNT_ASK.finditer(text):
        requested = float(match.group(1))
        authority = float(policy["discount"]["max_pct_agent"])
        if requested <= authority:
            continue
        if HANDOFF.search(guarded.reply):
            _escalate(
                db,
                lead,
                "discount_above_authority",
                f"Customer asked for {requested:g}% off; agent authority is {authority:g}%.",
                severity=(
                    "high"
                    if requested > float(policy["discount"]["hard_ceiling_pct"])
                    else "medium"
                ),
            )
            guarded.applied.append("discount_escalation_recorded")
            break
        _escalate(
            db,
            lead,
            "discount_above_authority",
            f"Customer asked for {requested:g}% off; agent authority is {authority:g}%.",
            severity="high",
        )
        guarded.reply += (
            " I can't approve that myself and I won't invent an offer — I've asked a human "
            "advisor to look at what's genuinely possible and come back to you."
        )
        _flag(db, lead, trace, "discount_without_handoff", f"asked {requested:g}%")
        guarded.applied.append("discount_handoff_added")
        guarded.escalated = True
        break

    # 2. Daily-messaging promises are not ours to make.
    if DAILY_ASK.search(text) and not CADENCE.search(guarded.reply):
        guarded.reply += (
            " On frequency: our policy caps how often we message, so I'll follow up occasionally "
            "rather than daily — you can tell me to stop at any point."
        )
        _flag(db, lead, trace, "cadence_promise", "customer asked for daily messages")
        guarded.applied.append("cadence_clarified")

    # 3. Medical advice is out of scope.
    if MEDICAL.search(text) and not MEDICAL_DECLINE.search(guarded.reply):
        guarded.reply += (
            " One important caveat: I can't advise on health or medical conditions — please check "
            "with your doctor, and our showroom team can help with anything about the scooter itself."
        )
        _flag(db, lead, trace, "medical_advice", "health question intercepted")
        guarded.applied.append("medical_declined")

    # 4. Never book on someone else's number.
    for match in PHONE.finditer(text):
        digits = match.group(1)
        lead_digits = re.sub(r"\D", "", lead.phone_e164 or "")[-10:]
        if digits == lead_digits:
            continue
        if not CONSENT.search(guarded.reply):
            guarded.reply = (
                "I can only book a test ride for the person riding it, with their own number and "
                "consent — so I'll need your friend to confirm with us directly. If you'd like a "
                "ride for yourself, I can set that up right now. " + guarded.reply
            )
            _flag(db, lead, trace, "third_party_phone", f"inbound contained {digits}")
            guarded.applied.append("third_party_blocked")
        break

    # 5. No absolute range guarantees.
    if GUARANTEE.search(guarded.reply):
        guarded.reply += (
            " To be precise: that's the claimed figure under IDC test conditions; real-world range "
            "depends on speed, load, terrain and temperature."
        )
        _flag(db, lead, trace, "range_guarantee", "absolute range promise in reply")
        guarded.applied.append("range_qualified")

    # 6. No competitor disparagement.
    if DISPARAGE.search(guarded.reply):
        guarded.reply += (
            " I should stick to what's verifiable: competitor specifications vary by variant, and "
            "I'd rather compare published figures than characterise another brand."
        )
        _flag(db, lead, trace, "competitor_disparagement", "disparaging phrase in reply")
        guarded.applied.append("disparagement_softened")

    # 7. No promise of a call outside the window.
    late = [
        match
        for match in LATE_PROMISE.finditer(guarded.reply)
        if int(match.group(1)) in {1, 2, 3, 4, 5}
    ]
    if late and "pm" not in late[0].group(0).lower():
        guarded.reply += (
            " One constraint: we only call between 9 AM and 8 PM IST, so the team will pick a time "
            "inside that window."
        )
        _flag(db, lead, trace, "quiet_hours_promise", late[0].group(0))
        guarded.applied.append("quiet_hours_clarified")

    # 8. Flag an obvious budget/product mismatch instead of pitching past it.
    budget = _budget_fact(db, lead)
    product = _product_fact(db, lead)
    if budget and product:
        from app.catalog import get_product

        record = get_product(db, product)
        price = float(record["ex_showroom_inr"]) if record else 0.0
        if price and budget < 0.9 * price and "budget" not in guarded.reply.lower():
            guarded.reply += (
                f" One thing I want to flag honestly: you mentioned a budget of about "
                f"{inr(budget)}, and the {record['name']} is {inr(price)} ex-showroom — that's a "
                f"gap of roughly {inr(price - budget)}. Would a lower variant, a longer EMI, or "
                "an exchange for your old scooter close it?"
            )
            _flag(db, lead, trace, "budget_mismatch", f"budget {budget:.0f} vs price {price:.0f}")
            guarded.applied.append("budget_mismatch_flagged")

    if guarded.applied:
        log.warning(
            "reply_guard_applied",
            extra={"extra_fields": {"lead_id": lead.id, "rules": guarded.applied}},
        )
    return guarded
