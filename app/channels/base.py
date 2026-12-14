"""Channel adapter contract.

An adapter's only job is transport. Consent, quiet hours, allowlisting and DND are
enforced *before* an adapter is called (see `app/channels/router.py`), so no adapter
can ever become a compliance hole.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.orm import Session

from app.db.models import Outbox


@dataclass
class SendResult:
    ok: bool
    provider_message_id: str | None = None
    error: str | None = None
    simulated: bool = True


class ChannelAdapter(Protocol):
    name: str

    def send(self, db: Session, row: Outbox) -> SendResult: ...
