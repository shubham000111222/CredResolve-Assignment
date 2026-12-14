"""The outbox: every outbound message lands here before (or instead of) delivery.

Why an outbox and not a direct `send()`:
  * one auditable place to prove "no message was ever sent after an opt-out";
  * the simulated channel can show the message in the UI with zero provider setup;
  * retries and dead-lettering are a property of a row, not of a call stack;
  * an idempotency key makes duplicate follow-ups impossible.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Lead, Outbox
from app.reliability import inject

log = logging.getLogger(__name__)


def queue(
    db: Session,
    lead: Lead,
    channel: str,
    body: str,
    *,
    to_address: str | None = None,
    idempotency_key: str | None = None,
) -> Outbox:
    """Insert an outbound row. Returns the existing row if the key was already used."""
    if idempotency_key:
        existing = db.execute(
            select(Outbox).where(Outbox.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        if existing is not None:
            log.info(
                "outbox_duplicate_suppressed", extra={"extra_fields": {"key": idempotency_key}}
            )
            return existing
    row = Outbox(
        lead_id=lead.id,
        channel=channel,
        to_address=to_address or _address_for(lead, channel),
        body=body,
        status="queued",
        idempotency_key=idempotency_key or f"outbox-{uuid.uuid4().hex[:12]}",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _address_for(lead: Lead, channel: str) -> str:
    if channel in {"whatsapp", "call", "sms"}:
        return lead.phone_e164 or "unknown-phone"
    if channel == "email":
        return lead.email or "unknown-email"
    return f"web:{lead.id}"


def pending(db: Session, limit: int = 50) -> list[Outbox]:
    stmt = select(Outbox).where(Outbox.status == "queued").order_by(Outbox.id).limit(limit)
    return list(db.execute(stmt).scalars())


def deliver(db: Session, row: Outbox) -> dict[str, Any]:
    """Hand a queued row to its channel adapter. Never raises."""
    from app.channels.router import send_via_channel

    if inject.is_on("tool_error"):
        row.status = "failed"
        row.error = "injected: tool_error (channel send)"
        db.commit()
        return {"ok": False, "error": row.error}
    try:
        result = send_via_channel(db, row)
    except Exception as exc:  # pragma: no cover - defensive
        row.status = "failed"
        row.error = str(exc)[:300]
        db.commit()
        return {"ok": False, "error": str(exc)}
    return result


def mark_sent(db: Session, row: Outbox, provider_message_id: str | None = None) -> Outbox:
    row.status = "sent"
    row.provider_message_id = provider_message_id
    db.commit()
    return row


def mark_failed(db: Session, row: Outbox, error: str, retryable: bool = True) -> Outbox:
    # Three failures means a person should look at it, not another retry.
    row.status = (
        "queued" if retryable and (row.provider_message_id or "") != "retry-3" else "failed"
    )
    row.error = error[:300]
    row.provider_message_id = (
        "retry-3" if retryable and row.status == "failed" else row.provider_message_id
    )
    db.commit()
    return row


def inbox(db: Session, limit: int = 100) -> list[Outbox]:
    """What the simulated inbox page shows."""
    stmt = select(Outbox).order_by(Outbox.id.desc()).limit(limit)
    return list(db.execute(stmt).scalars())
