"""Response shaping shared by the API and the dashboard."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.memory import active_facts, cross_key_conflicts, get_summary
from app.db.models import Booking, FollowUp, Lead, Message, Objection


def lead_summary(lead: Lead) -> dict[str, Any]:
    return {
        "id": lead.id,
        "name": lead.name,
        "phone_e164": lead.phone_e164,
        "email": lead.email,
        "city": lead.city,
        "source": lead.source,
        "status": lead.status,
        "stage": lead.stage,
        "score": lead.score,
        "disposition": lead.disposition,
        "language": lead.language,
        "do_not_contact": lead.do_not_contact,
        "consent": {
            "whatsapp": lead.consent_whatsapp,
            "email": lead.consent_email,
            "call": lead.consent_call,
            "source": lead.consent_source,
        },
    }


def lead_detail(db: Session, lead: Lead, *, message_limit: int = 50) -> dict[str, Any]:
    facts = active_facts(db, lead.id)
    messages = list(
        db.execute(
            select(Message)
            .where(Message.lead_id == lead.id)
            .order_by(Message.id.desc())
            .limit(message_limit)
        ).scalars()
    )[::-1]
    bookings = list(
        db.execute(
            select(Booking).where(Booking.lead_id == lead.id).order_by(Booking.id.desc())
        ).scalars()
    )
    followups = list(
        db.execute(
            select(FollowUp).where(FollowUp.lead_id == lead.id).order_by(FollowUp.due_at)
        ).scalars()
    )
    objections = list(
        db.execute(
            select(Objection).where(Objection.lead_id == lead.id).order_by(Objection.id.desc())
        ).scalars()
    )
    return {
        **lead_summary(lead),
        "score_explanation": lead.score_explanation,
        "loss_reason": lead.loss_reason,
        "summary": get_summary(db, lead.id),
        "conflicts": cross_key_conflicts(db, lead.id),
        "facts": [
            {
                "key": f.key,
                "value": f.value,
                "confidence": f.confidence,
                "status": f.status,
            }
            for f in facts
        ],
        "messages": [
            {
                "id": m.id,
                "direction": m.direction,
                "channel": m.channel,
                "text": m.text,
                "intent": m.intent,
                "sentiment": m.sentiment,
                "trace_id": m.trace_id,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in messages
        ],
        "bookings": [
            {
                "id": b.id,
                "product_id": b.product_id,
                "slot_start": b.slot_start.isoformat() if b.slot_start else None,
                "location": b.location,
                "status": b.status,
            }
            for b in bookings
        ],
        "followups": [
            {
                "id": f.id,
                "due_at": f.due_at.isoformat() if f.due_at else None,
                "channel": f.channel,
                "reason": f.reason,
                "status": f.status,
                "attempt_no": f.attempt_no,
                "created_by": f.created_by,
                "policy_decision": f.policy_decision_json,
            }
            for f in followups
        ],
        "objections": [
            {"id": o.id, "category": o.category, "text": o.text, "handled": o.handled}
            for o in objections
        ],
    }
