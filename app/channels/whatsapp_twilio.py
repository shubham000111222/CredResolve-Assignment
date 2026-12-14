"""Twilio WhatsApp (sandbox) adapter — optional, behind `ENABLE_WHATSAPP`.

Deliberately thin: WhatsApp Business requires pre-approved message templates and
DLT/consent handling that are out of scope for this build (see docs/limitations.md).
The adapter exists to show where a real provider plugs in, and to exercise the
allowlist path in live mode.
"""

from __future__ import annotations

import logging

import httpx
from sqlalchemy.orm import Session

from app.channels.base import SendResult
from app.db.models import Outbox
from app.settings import settings

log = logging.getLogger(__name__)


def _whatsapp_address(number: str) -> str:
    """Twilio wants the `whatsapp:` scheme exactly once, whoever typed the config value."""
    return number if number.startswith("whatsapp:") else f"whatsapp:{number}"


class WhatsAppTwilioChannel:
    name = "whatsapp"

    def send(self, db: Session, row: Outbox) -> SendResult:
        cfg = settings()
        if not cfg.enable_whatsapp or cfg.outbound_mode != "live":
            return SendResult(ok=True, provider_message_id=f"sim-wa-{row.id}", simulated=True)
        sid = cfg.twilio_account_sid
        token = cfg.twilio_auth_token
        sender = cfg.twilio_whatsapp_from
        if not (sid and token and sender):
            return SendResult(
                ok=False,
                error=(
                    "twilio not configured: set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and "
                    "TWILIO_WHATSAPP_FROM"
                ),
                simulated=False,
            )
        try:
            resp = httpx.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
                auth=(sid, token),
                data={
                    "From": _whatsapp_address(sender),
                    "To": _whatsapp_address(row.to_address or ""),
                    "Body": row.body,
                },
                timeout=20,
            )
            resp.raise_for_status()
            return SendResult(ok=True, provider_message_id=resp.json().get("sid"), simulated=False)
        except Exception as exc:
            log.warning("twilio_failed", extra={"extra_fields": {"error": str(exc)}})
            return SendResult(ok=False, error=str(exc), simulated=False)
