"""What happens after a reply is sent (kept out of the hot path).

Order matters: analysis writes facts/disposition/score, and only then may the planner
schedule a follow-up that depends on those facts.
"""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.analysis.analyzer import analyse, maybe_plan_followup
from app.db.models import Conversation, Lead

log = logging.getLogger(__name__)


def process_turn(db: Session, lead: Lead, conversation: Conversation, trace_id: str) -> None:
    try:
        analyse(db, lead, conversation, trace_id=trace_id)
    except Exception:
        log.exception("analysis_failed")
        return
    try:
        maybe_plan_followup(db, lead)
    except Exception:
        log.exception("followup_planning_failed")
