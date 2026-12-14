"""Follow-up worker: plan, clamp, send, retry, stop.

Idempotency: a follow-up row has a unique `idempotency_key`, and the outbox has its
own — so a scheduler tick that overlaps a manual tick cannot double-send.

Concurrency: rows are claimed with a conditional UPDATE (`status='pending' ->
'sending'`) and the rowcount decides the winner. That is the portable version of
`FOR UPDATE SKIP LOCKED` and works identically on SQLite and Postgres.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import clock
from app.agent.guardrails import can_contact
from app.channels import outbox
from app.db.models import FollowUp, Lead, Message, SystemState
from app.db.session import session_scope
from app.followups import message_gen, planner
from app.observability import log_event, new_trace_id
from app.policy_store import get_policy

log = logging.getLogger(__name__)


def _claim(db: Session, followup_id: int) -> bool:
    result = db.execute(
        update(FollowUp)
        .where(FollowUp.id == followup_id, FollowUp.status == "pending")
        .values(status="sending")
    )
    db.commit()
    return bool(result.rowcount)


def _cancel(db: Session, followup: FollowUp, reason: str) -> None:
    followup.status = "cancelled"
    followup.policy_decision_json = {
        **(followup.policy_decision_json or {}),
        "send_blocked": reason,
    }
    db.commit()


def _send_one(db: Session, followup: FollowUp, now: datetime) -> str:
    lead = db.get(Lead, followup.lead_id)
    if lead is None:
        followup.status = "failed"
        db.commit()
        return "failed"

    decision = can_contact(lead, followup.channel, get_policy(db), at=now, direction="outbound")
    if not decision.allowed:
        # Hard gate at send time, not just at schedule time. Quiet hours are a *timing*
        # problem (reschedule); lost consent / DND are a *policy* problem (cancel).
        if "quiet hours" in decision.reason and decision.next_allowed_at:
            from datetime import UTC

            followup.due_at = decision.next_allowed_at.astimezone(UTC)
            followup.status = "pending"
            followup.policy_decision_json = {
                **(followup.policy_decision_json or {}),
                "deferred_to": decision.next_allowed_at.isoformat(),
                "deferred_reason": decision.reason,
            }
            db.commit()
            return "deferred"
        _cancel(db, followup, decision.reason)
        return "cancelled"

    text = message_gen.generate(db, lead, followup)
    row = outbox.queue(db, lead, followup.channel, text, idempotency_key=f"followup-{followup.id}")
    result = outbox.deliver(db, row)

    if result.get("ok"):
        followup.status = "sent"
        followup.attempt_no = int(followup.attempt_no or 1)
        followup.policy_decision_json = {
            **(followup.policy_decision_json or {}),
            "sent_at": now.isoformat(),
            "channel": followup.channel,
            "outbox_id": row.id,
        }
        db.add(
            Message(
                conversation_id=_conversation_id(db, lead, followup.channel),
                lead_id=lead.id,
                channel=followup.channel,
                direction="outbound",
                text=text,
                trace_id=f"followup-{followup.id}",
            )
        )
        if lead.status == "new":
            lead.status = "contacted"
        db.commit()
        log_event(
            "followup_sent",
            lead_id=lead.id,
            channel=followup.channel,
            attempt=followup.attempt_no,
            followup_id=followup.id,
        )
        return "sent"

    # Failure: retry twice with backoff, then dead-letter for a human.
    attempts = int(followup.attempt_no or 1)
    if attempts < 3:
        followup.status = "pending"
        followup.attempt_no = attempts + 1
        followup.due_at = now + timedelta(hours=2 * attempts)
        followup.policy_decision_json = {
            **(followup.policy_decision_json or {}),
            "retry": attempts,
            "last_error": result.get("error"),
        }
    else:
        followup.status = "failed"
        followup.policy_decision_json = {
            **(followup.policy_decision_json or {}),
            "dead_letter": True,
            "last_error": result.get("error"),
        }
    db.commit()
    return "failed"


def _conversation_id(db: Session, lead: Lead, channel: str) -> int:
    from app.db.models import Conversation

    convo = (
        db.execute(
            select(Conversation)
            .where(Conversation.lead_id == lead.id, Conversation.channel == channel)
            .order_by(Conversation.id.desc())
        )
        .scalars()
        .first()
    )
    if convo is None:
        convo = Conversation(lead_id=lead.id, channel=channel, status="active")
        db.add(convo)
        db.commit()
        db.refresh(convo)
    return convo.id


def send_due(db: Session, *, now: datetime | None = None, limit: int = 20) -> dict[str, int]:
    now = now or clock.now()
    stats = {"sent": 0, "cancelled": 0, "failed": 0, "deferred": 0}
    due = list(
        db.execute(
            select(FollowUp)
            .where(FollowUp.status == "pending", FollowUp.due_at <= now)
            .order_by(FollowUp.due_at)
            .limit(limit)
        ).scalars()
    )
    for followup in due:
        if not _claim(db, followup.id):
            continue  # another worker won the race
        db.refresh(followup)
        outcome = _send_one(db, followup, now)
        stats[outcome] += 1

    # Stop-condition sweep: opt-outs and converted leads must cancel *immediately*, not
    # at their due time — an opted-out customer should never sit in a pending queue.
    stale = list(
        db.execute(
            select(FollowUp).where(FollowUp.status == "pending", FollowUp.lead_id.is_not(None))
        ).scalars()
    )
    for followup in stale:
        lead = db.get(Lead, followup.lead_id)
        if lead and (
            lead.do_not_contact or lead.stage in {"test_ride_booked", "booking_paid", "opted_out"}
        ):
            _cancel(db, followup, "lead no longer eligible")
            stats["cancelled"] += 1
    return stats


def run_once(
    *, now: datetime | None = None, use_llm: bool = True, db: Session | None = None
) -> dict[str, Any]:
    """One scheduler tick: plan new follow-ups, then send everything due."""
    now = now or clock.now()
    trace = new_trace_id()
    if db is not None:
        return _run(db, now, use_llm, trace)
    with session_scope() as session:
        return _run(session, now, use_llm, trace)


def _run(db: Session, now: datetime, use_llm: bool, trace: str) -> dict[str, Any]:
    planned = planner.plan_all(db, now=now, use_llm=use_llm)
    sent = send_due(db, now=now)
    stats = {"planned": planned, **sent, "trace_id": trace, "at": now.isoformat()}
    row = db.get(SystemState, "last_followup_run")
    if row is None:
        db.add(SystemState(key="last_followup_run", value_json=stats))
    else:
        row.value_json = stats
    db.commit()
    log.info("followup_tick", extra={"extra_fields": stats})
    return stats
