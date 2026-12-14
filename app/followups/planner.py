"""The planner: decides *whether / when / how* to follow up.

LLM first (structured JSON, schema-validated, one retry), deterministic heuristic as
fallback. The output is never executed directly — `policy_engine.clamp` has the final
say and stores the reasoning on the follow-up row.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import clock
from app.agent import memory
from app.agent.llm import LLMClient, LLMUnavailable, StructuredOutputError
from app.analysis.heuristics import detect_objections
from app.audit import write as audit
from app.db.models import FollowUp, Lead, Message
from app.escalations import ensure_escalation
from app.followups import policy_engine
from app.observability import new_trace_id
from app.policy_store import get_policy

log = logging.getLogger(__name__)

COMPLAINT_PATTERNS = (
    r"\b(complain|complaint|angry|furious|cheated|fraud|scam|refund|lawyer|legal|consumer court|worst)\b",
    r"\b(manager|senior|escalate) (se|ko|please)",  # Hinglish escalation phrasing
)


class PlannerOutput(BaseModel):
    action: str = Field(description="follow_up | wait | stop | escalate")
    when: str | None = Field(default=None, description="ISO datetime or 'in 2 days'")
    channel: str | None = Field(default=None, description="whatsapp | email | call")
    reason: str = Field(min_length=3, max_length=300)
    message_brief: str = Field(default="", max_length=400)
    context_to_carry: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.6, ge=0, le=1)


PLANNER_SCHEMA_HINT = """{
  "action": "follow_up | wait | stop | escalate",
  "when": "ISO-8601 datetime or null",
  "channel": "whatsapp | email | call",
  "reason": "why this lead should (or should not) be contacted now",
  "message_brief": "one sentence the message writer should convey",
  "context_to_carry": ["facts worth referencing"],
  "confidence": 0.0
}"""


@dataclass
class PlanContext:
    lead: Lead
    attempt_no: int
    last_attempt_at: datetime | None
    last_inbound_at: datetime | None
    context: dict[str, Any]
    negative_sentiment: bool


def _sent_attempts(db: Session, lead_id: int) -> int:
    return int(
        db.execute(
            select(func.count(FollowUp.id)).where(
                FollowUp.lead_id == lead_id, FollowUp.status.in_(["sent", "skipped"])
            )
        ).scalar()
        or 0
    )


def _build_plan_context(db: Session, lead: Lead) -> PlanContext:
    context = memory.build_context(db, lead, None)
    last_followup = (
        db.execute(
            select(FollowUp)
            .where(FollowUp.lead_id == lead.id, FollowUp.status == "sent")
            .order_by(FollowUp.due_at.desc())
        )
        .scalars()
        .first()
    )
    last_inbound = (
        db.execute(
            select(Message)
            .where(Message.lead_id == lead.id, Message.direction == "inbound")
            .order_by(Message.id.desc())
        )
        .scalars()
        .first()
    )
    last_outbound = (
        db.execute(
            select(Message)
            .where(Message.lead_id == lead.id, Message.direction == "outbound")
            .order_by(Message.id.desc())
        )
        .scalars()
        .first()
    )
    # Escalate on a *complaint*, not on a price objection: sentiment alone is noisy
    # (analysis marks "expensive" as an objection, which is normal in sales).
    negative = any(
        re.search(pattern, (message.text or "").lower())
        for message in db.execute(
            select(Message).where(Message.lead_id == lead.id, Message.direction == "inbound")
        ).scalars()
        for pattern in COMPLAINT_PATTERNS
    )
    # "last attempt" = whichever of our outbound/follow-up came last.
    last_attempt = max(
        [
            _aware(value)
            for value in (
                last_outbound.created_at if last_outbound else None,
                last_followup.due_at if last_followup else None,
            )
            if value
        ],
        default=None,
    )
    return PlanContext(
        lead=lead,
        attempt_no=_sent_attempts(db, lead.id) + 1,
        last_attempt_at=last_attempt,
        last_inbound_at=_aware(last_inbound.created_at) if last_inbound else None,
        context=context,
        negative_sentiment=negative,
    )


def candidate_leads(db: Session, now: datetime | None = None, limit: int = 25) -> list[Lead]:
    """Open leads with nothing pending and enough silence to justify a nudge."""
    now = now or clock.now()
    policy = get_policy(db)
    min_gap = timedelta(hours=float(policy["followups"]["min_gap_hours"][0]))
    pending_lead_ids = set(
        db.execute(select(FollowUp.lead_id).where(FollowUp.status == "pending")).scalars()
    )
    leads = list(
        db.execute(
            select(Lead).where(
                Lead.do_not_contact.is_(False),
                Lead.status.in_(["new", "contacted", "engaged", "qualified"]),
                Lead.stage.notin_(["test_ride_booked", "booking_paid", "opted_out", "invalid"]),
            )
        ).scalars()
    )
    out = []
    for lead in leads:
        if lead.id in pending_lead_ids:
            continue
        last = db.execute(
            select(Message.created_at)
            .where(Message.lead_id == lead.id)
            .order_by(Message.id.desc())
            .limit(1)
        ).scalar()
        if last is None:
            # No interaction yet: this agent re-engages conversations, it does not cold-message
            # a purchased list. First contact is a separate, explicitly consented campaign.
            continue
        if (now - _aware(last)) >= min_gap:
            out.append(lead)
        if len(out) >= limit:
            break
    return out


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=clock.IST)


def _heuristic_plan(pc: PlanContext, policy: dict[str, Any]) -> PlannerOutput:
    lead = pc.lead
    gaps = policy["followups"]["min_gap_hours"]
    gap = float(gaps[min(pc.attempt_no - 1, len(gaps) - 1)])
    when = clock.now() + timedelta(hours=gap)

    replied_since_last_attempt = bool(
        pc.last_inbound_at
        and (pc.last_attempt_at is None or pc.last_inbound_at >= pc.last_attempt_at)
    )
    if (
        lead.score is not None
        and lead.score < 0.05
        and pc.attempt_no >= 3
        and not replied_since_last_attempt
    ):
        return PlannerOutput(
            action="stop",
            when=None,
            channel=None,
            reason=f"low conversion score ({lead.score:.2f}) after {pc.attempt_no - 1} attempt(s)",
            message_brief="",
            confidence=0.6,
        )
    if pc.negative_sentiment:
        return PlannerOutput(
            action="escalate",
            when=None,
            channel=None,
            reason="negative sentiment detected in the transcript",
            message_brief="",
            confidence=0.7,
        )
    if pc.last_inbound_at is None and pc.attempt_no == 1:
        brief = "First outreach: introduce Aria, ask about daily commute and charging access."
    else:
        objections = detect_objections(" ".join(f.value for f in pc.context["facts"]))
        topic = objections[0] if objections else "test ride"
        brief = f"Nudge on {topic}: add one new useful detail and propose a concrete next step."
    return PlannerOutput(
        action="follow_up",
        when=when.isoformat(),
        channel=lead.preferred_channel or ("whatsapp" if lead.consent_whatsapp else "email"),
        reason=f"no reply for {gap:g}h; attempt {pc.attempt_no}",
        message_brief=brief,
        context_to_carry=[f.value for f in pc.context["facts"]][:3],
        confidence=0.55,
    )


def _llm_plan(pc: PlanContext, policy: dict[str, Any]) -> PlannerOutput | None:
    client = LLMClient(trace_id=new_trace_id(), lead_id=pc.lead.id)
    prompt = {
        "lead": {
            "name": pc.lead.name,
            "city": pc.lead.city,
            "status": pc.lead.status,
            "stage": pc.lead.stage,
            "score": pc.lead.score,
            "preferred_channel": pc.lead.preferred_channel,
            "consent": {
                "whatsapp": pc.lead.consent_whatsapp,
                "email": pc.lead.consent_email,
                "call": pc.lead.consent_call,
            },
        },
        "facts": pc.context["facts_block"],
        "summary": pc.context["summary"],
        "attempt_no": pc.attempt_no,
        "last_attempt_at": pc.last_attempt_at.isoformat() if pc.last_attempt_at else None,
        "last_inbound_at": pc.last_inbound_at.isoformat() if pc.last_inbound_at else None,
        "negative_sentiment": pc.negative_sentiment,
        "now_ist": pc.context["now_ist"].isoformat(),
        "max_attempts": policy["followups"]["max_attempts"],
        "min_gap_hours": policy["followups"]["min_gap_hours"],
    }
    messages = [
        {
            "role": "system",
            "content": (
                "You are the follow-up planner for an EV scooter sales agent. Decide whether to "
                "follow up, wait, stop, or escalate. Be conservative: a lead that keeps not "
                "replying is a stop, not a chase. Never invent offers. Reply with JSON only."
            ),
        },
        {"role": "user", "content": str(prompt)},
    ]
    for attempt in range(2):  # one retry with a tighter instruction
        try:
            raw = client.complete_json(
                messages if attempt == 0 else messages + [
                    {"role": "system", "content": "Return ONLY valid JSON matching the schema."}
                ],
                purpose="planner",
                schema_hint=PLANNER_SCHEMA_HINT,
            )  # fmt: skip
            return PlannerOutput(**raw)
        except (ValidationError, StructuredOutputError, LLMUnavailable) as exc:
            log.info(
                "planner_llm_failed",
                extra={"extra_fields": {"error": str(exc), "attempt": attempt}},
            )
    return None


def _parse_when(value: str | None, default: datetime) -> datetime | None:
    if not value:
        return default
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=clock.IST)
    except ValueError:
        return default


def plan_for_lead(
    db: Session, lead: Lead, *, now: datetime | None = None, use_llm: bool = True
) -> FollowUp | None:
    """Produce (and persist) at most one pending follow-up for a lead."""
    now = now or clock.now()
    policy = get_policy(db)
    pending = db.execute(
        select(FollowUp).where(FollowUp.lead_id == lead.id, FollowUp.status == "pending")
    ).scalar_one_or_none()
    if pending is not None:
        return None

    pc = _build_plan_context(db, lead)
    plan = (_llm_plan(pc, policy) if use_llm else None) or _heuristic_plan(pc, policy)

    decision = policy_engine.clamp(
        lead,
        requested_action=plan.action,
        requested_when=(
            _parse_when(plan.when, now) if plan.action in {"follow_up", "wait"} else None
        ),
        requested_channel=plan.channel,
        attempt_no=pc.attempt_no,
        last_attempt_at=pc.last_attempt_at,
        now=now,
        policy=policy,
        negative_sentiment=pc.negative_sentiment,
        stalled_high_value=policy_engine.should_escalate_stalled(
            lead,
            attempt_no=pc.attempt_no,
            policy=policy,
            hours_since_last=(
                (now - _aware(pc.last_attempt_at)).total_seconds() / 3600
                if pc.last_attempt_at
                else 999
            ),
        ),
    )

    if decision.action == "stop":
        # A lead that has exhausted its attempts (or is invalid) is a lost lead, not an
        # open one. Recording that here is what makes the loss-reason table in the daily
        # report non-empty instead of a permanent gap.
        if (
            lead.loss_reason is None
            and lead.status != "converted"
            and lead.stage not in {"test_ride_booked", "booking_paid", "opted_out", "invalid"}
        ):
            lead.disposition = "No Response"
            lead.status = "lost"
            lead.loss_reason = "no_response"
            audit(
                db,
                actor="planner",
                action="lead_marked_lost",
                entity="lead",
                entity_id=lead.id,
                diff={"reason": "no_response", "why": decision.reasons},
            )
        db.commit()

    if decision.action == "escalate":
        ensure_escalation(
            db,
            lead.id,
            ("high_value_stalled" if lead.score and lead.score >= 0.6 else "explicit_request"),
            plan.reason,
            severity="high" if pc.negative_sentiment else "medium",
            actor="planner",
        )
        lead.stage = "escalated"
        db.commit()
        return None

    row = FollowUp(
        lead_id=lead.id,
        due_at=_to_utc(decision.due_at or now),
        channel=decision.channel,
        reason=plan.reason,
        context_json={
            "message_brief": plan.message_brief,
            "context_to_carry": plan.context_to_carry,
            "confidence": plan.confidence,
            "planner": "llm" if use_llm else "heuristic",
        },
        status="pending" if decision.action in {"send", "wait"} else "cancelled",
        attempt_no=pc.attempt_no,
        created_by="planner",
        idempotency_key=f"plan-{lead.id}-{pc.attempt_no}-{int(now.timestamp())}",
        policy_decision_json={
            **decision.as_dict(),
            "planner_action": plan.action,
            "planner_reason": plan.reason,
        },
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    log.info(
        "followup_planned",
        extra={
            "lead_id": lead.id,
            "extra_fields": {"action": decision.action, "due": decision.as_dict()["due_at"]},
        },
    )
    return row


def _to_utc(value: datetime) -> datetime:
    from datetime import UTC

    return value.astimezone(UTC)


def plan_all(db: Session, *, now: datetime | None = None, use_llm: bool = True) -> int:
    created = 0
    for lead in candidate_leads(db, now):
        if plan_for_lead(db, lead, now=now, use_llm=use_llm) is not None:
            created += 1
    return created
