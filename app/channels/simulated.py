"""Simulated channel: writes to the outbox and nothing else.

This is the default for local demos, CI and the assignment. The `simulated inbox`
page in the dashboard shows exactly what would have been sent.
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.channels.base import SendResult
from app.db.models import Outbox


class SimulatedChannel:
    name = "simulated"

    def send(self, db: Session, row: Outbox) -> SendResult:
        return SendResult(
            ok=True, provider_message_id=f"sim-{uuid.uuid4().hex[:10]}", simulated=True
        )
