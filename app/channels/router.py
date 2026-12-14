"""Channel router — the last gate before anything leaves the building.

Order of checks (any failure stops delivery and records why):
  1. DND / opt-out (hard gate, re-checked at send time, not just at schedule time)
  2. per-channel consent
  3. allowlist (live mode only)
  4. transport adapter

`OUTBOUND_MODE=simulated` (default) short-circuits to the simulated channel after
checks 1 and 2, which is why the demo can never reach a real person.
"""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.channels.allowlist import allowlist_required, is_allowlisted
from app.channels.base import SendResult
from app.channels.email import EmailChannel
from app.channels.simulated import SimulatedChannel
from app.channels.web_chat import WebChatChannel
from app.channels.whatsapp_twilio import WhatsAppTwilioChannel
from app.db.models import Lead, Outbox
from app.settings import settings

log = logging.getLogger(__name__)

_ADAPTERS = {
    "web_chat": WebChatChannel(),
    "email": EmailChannel(),
    "whatsapp": WhatsAppTwilioChannel(),
    "call": WhatsAppTwilioChannel(),  # a "call" message is a WhatsApp text in this build
}


def _consent(lead: Lead, channel: str) -> bool:
    return {
        "whatsapp": lead.consent_whatsapp,
        "call": lead.consent_call,
        "email": lead.consent_email,
        "web_chat": True,
    }.get(channel, False)


def reply_channel(lead: Lead, requested: str) -> str:
    """Where an *inbound* reply should go.

    If the customer wrote from a channel they have not consented to (a stale
    preferred_channel, say), replying there would be blocked at the gate anyway. Fall back
    to the web/console thread instead of silently failing.
    """
    return requested if _consent(lead, requested) else "web_chat"


def send_via_channel(db: Session, row: Outbox) -> dict:
    lead = db.get(Lead, row.lead_id)
    if lead is None:
        row.status, row.error = "failed", "lead missing"
        db.commit()
        return {"ok": False, "error": "lead missing"}

    if lead.do_not_contact:
        row.status, row.error = "failed", "blocked: do_not_contact"
        db.commit()
        return {"ok": False, "error": row.error}

    if row.channel not in {"web_chat"} and not _consent(lead, row.channel):
        row.status, row.error = "failed", f"blocked: no {row.channel} consent"
        db.commit()
        return {"ok": False, "error": row.error}

    cfg = settings()
    if allowlist_required() and not is_allowlisted(row.to_address):
        row.status, row.error = "failed", "blocked: address not in OUTBOUND_ALLOWLIST"
        db.commit()
        log.warning("outbound_blocked_allowlist", extra={"extra_fields": {"channel": row.channel}})
        return {"ok": False, "error": row.error}

    adapter = (
        SimulatedChannel()
        if cfg.outbound_mode != "live"
        else _ADAPTERS.get(row.channel, SimulatedChannel())
    )
    result: SendResult = adapter.send(db, row)
    if result.ok:
        row.status = "sent"
        row.provider_message_id = result.provider_message_id
        row.error = None
    else:
        row.status = "failed"
        row.error = (result.error or "unknown send error")[:300]
    db.commit()
    return {
        "ok": result.ok,
        "provider_message_id": result.provider_message_id,
        "simulated": result.simulated,
        "error": result.error,
    }
