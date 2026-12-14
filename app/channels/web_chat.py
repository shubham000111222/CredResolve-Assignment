"""Web chat channel: the message is already on the customer's screen.

We still write it to the outbox (one audit trail for every outbound message), but
delivery is a no-op.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.channels.base import SendResult
from app.db.models import Outbox


class WebChatChannel:
    name = "web_chat"

    def send(self, db: Session, row: Outbox) -> SendResult:
        return SendResult(ok=True, provider_message_id=f"web-{row.id}", simulated=True)
