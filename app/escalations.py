"""One open escalation per (lead, reason).

Several layers can escalate the same lead for the same reason in one turn: the discount
tool, the reply guard, the orchestrator's failure path and the follow-up planner. Without a
single helper the same problem produces a queue of identical rows (and a
`scalar_one_or_none` on that queue eventually raises). This module is the only place that
creates escalations.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import write as audit
from app.db.models import Escalation

SEVERITY_ORDER = {"low": 1, "medium": 2, "high": 3}


def open_escalation(db: Session, lead_id: int, reason: str) -> Escalation | None:
    return (
        db.execute(
            select(Escalation)
            .where(
                Escalation.lead_id == lead_id,
                Escalation.reason == reason,
                Escalation.status == "open",
            )
            .order_by(Escalation.id)
        )
        .scalars()
        .first()
    )


def ensure_escalation(
    db: Session,
    lead_id: int,
    reason: str,
    summary: str,
    *,
    severity: str = "medium",
    actor: str = "agent",
    commit: bool = True,
) -> tuple[Escalation, bool]:
    """Return the open escalation for this lead/reason, creating it if needed.

    The boolean is True when a new row was created, so callers can avoid a duplicate audit
    entry when they merely joined an existing escalation.
    """
    existing = open_escalation(db, lead_id, reason)
    if existing is not None:
        if SEVERITY_ORDER.get(severity, 2) > SEVERITY_ORDER.get(existing.severity, 2):
            existing.severity = severity
        if commit:
            db.commit()
        return existing, False

    escalation = Escalation(
        lead_id=lead_id,
        reason=reason,
        severity=severity,
        status="open",
        summary=summary[:500],
    )
    db.add(escalation)
    if commit:
        db.commit()
        db.refresh(escalation)
    audit(
        db,
        actor=actor,
        action="escalation_created",
        entity="lead",
        entity_id=lead_id,
        diff={"reason": reason, "severity": severity, "summary": summary[:200]},
    )
    return escalation, True
