"""Post-conversation analysis: intent, sentiment, objections, facts, disposition.

Contract: this always produces a validated `TurnAnalysis`. The LLM is tried first for
nuance (Hinglish, sarcasm, implicit objections); the deterministic analyser is the
fallback and the sanity check. A failed analysis must never block a reply or a report.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.llm import LLMClient, StructuredOutputError
from app.analysis import heuristics
from app.analysis.schema import ANALYSIS_JSON_SCHEMA_HINT, TurnAnalysis
from app.analysis.taxonomies import (
    DISPOSITION_TO_LOSS_REASON,
    DISPOSITION_TO_STAGE,
    DISPOSITION_TO_STATUS,
)
from app.audit import write as audit
from app.db.models import Conversation, Lead, Message, Objection, Payment
from app.observability import get_trace_id

log = logging.getLogger(__name__)

TRANSCRIPT_LIMIT = 24


def _transcript(messages: list[Message]) -> str:
    lines = []
    for message in messages[-TRANSCRIPT_LIMIT:]:
        speaker = "Customer" if message.direction == "inbound" else "Agent"
        lines.append(f"{speaker}: {message.text}")
    return "\n".join(lines)


def analyse(
    db: Session,
    lead: Lead,
    conversation: Conversation,
    *,
    trace_id: str | None = None,
    use_llm: bool = True,
) -> TurnAnalysis:
    trace = trace_id or get_trace_id()
    messages = list(
        db.execute(
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.id)
            .limit(200)
        ).scalars()
    )
    transcript = _transcript(messages)
    has_booking = bool(lead.stage == "test_ride_booked")
    has_payment = bool(db.execute(select(Payment).where(Payment.lead_id == lead.id)).first())

    heuristic = heuristics.analyse_heuristically(
        [{"direction": m.direction, "text": m.text} for m in messages],
        lead_name=lead.name,
        has_booking=has_booking,
        has_payment=has_payment,
        opted_out=lead.do_not_contact,
        escalated=lead.stage == "escalated",
    )
    analysis = heuristic

    if use_llm and transcript:
        client = LLMClient(trace_id=trace, lead_id=lead.id)
        try:
            raw = client.complete_json(
                [
                    {
                        "role": "system",
                        "content": (
                            "You analyse a sales conversation for an EV scooter brand in India. "
                            "Be factual: only record facts the customer actually stated. "
                            "Return JSON matching the schema."
                        ),
                    },
                    {
                        "role": "user",
                        "content": f"Transcript:\n{transcript}\n\nKnown: has_booking={has_booking}, "
                        f"has_payment={has_payment}, opted_out={lead.do_not_contact}",
                    },
                ],
                purpose="analysis",
                schema_hint=ANALYSIS_JSON_SCHEMA_HINT,
            )
            parsed = TurnAnalysis(**raw, source="llm")
            if not parsed.summary and not parsed.facts and parsed.intent == "other":
                # A near-empty object (e.g. the offline mock) must not erase the
                # deterministic analysis.
                raise ValueError("empty analysis payload")
            analysis = parsed
            # Guardrail: never let the model flip a hard fact.
            if lead.do_not_contact:
                analysis.disposition, analysis.loss_reason = "Opted Out", "opted_out"
            if has_payment:
                analysis.disposition = "Booking Paid"
            elif has_booking and analysis.disposition in {"Not Qualified", "No Response"}:
                analysis.disposition = "Test Ride Booked"
        except (StructuredOutputError, ValueError, TypeError) as exc:
            log.warning("analysis_llm_fallback", extra={"extra_fields": {"error": str(exc)}})
        except Exception as exc:  # provider down, timeout, etc.
            log.warning("analysis_llm_unavailable", extra={"extra_fields": {"error": str(exc)}})

    _persist(db, lead, messages, analysis, trace)
    return analysis


def _persist(
    db: Session, lead: Lead, messages: list[Message], analysis: TurnAnalysis, trace: str
) -> None:
    inbound = [m for m in messages if m.direction == "inbound"]
    if inbound:
        inbound[-1].intent = analysis.intent
        inbound[-1].sentiment = analysis.sentiment

    existing = {
        objection.category
        for objection in db.execute(select(Objection).where(Objection.lead_id == lead.id)).scalars()
    }
    for category in analysis.objection_categories:
        if category in existing:
            continue
        text = next(
            (o for o in analysis.objections if category in o.lower()), f"{category} objection"
        )
        db.add(Objection(lead_id=lead.id, category=category, text=text[:500], handled=True))
    db.commit()

    from app.agent.memory import record_fact, update_summary

    for fact in analysis.facts[:8]:
        try:
            record_fact(
                db,
                lead.id,
                fact.key,
                fact.value,
                confidence=fact.confidence,
                message_id=inbound[-1].id if inbound else None,
            )
        except Exception:  # a weird fact key must not break analysis
            log.exception("fact_persist_failed")

    if analysis.summary and len(analysis.summary) > 20:
        update_summary(db, lead.id, analysis.summary[:2000])

    previous_disposition = lead.disposition
    lead.disposition = analysis.disposition
    lead.stage = DISPOSITION_TO_STAGE.get(analysis.disposition, lead.stage)
    lead.status = DISPOSITION_TO_STATUS.get(analysis.disposition, lead.status)
    lead.loss_reason = analysis.loss_reason or DISPOSITION_TO_LOSS_REASON.get(analysis.disposition)
    db.commit()

    if previous_disposition != analysis.disposition:
        audit(
            db,
            actor="analysis",
            action="disposition_changed",
            entity="lead",
            entity_id=lead.id,
            diff={
                "from": previous_disposition,
                "to": analysis.disposition,
                "source": analysis.source,
                "trace": trace,
            },
        )

    try:
        from app.scoring.predict import refresh_lead_score

        refresh_lead_score(db, lead)
    except Exception:
        log.exception("score_refresh_failed")


def maybe_plan_followup(db: Session, lead: Lead) -> None:
    """Called after a turn/analysis; the planner decides whether to schedule anything.

    Imported lazily to avoid a cycle (follow-ups import analysis for briefs).
    """
    from app.followups.planner import plan_for_lead

    plan_for_lead(db, lead)
