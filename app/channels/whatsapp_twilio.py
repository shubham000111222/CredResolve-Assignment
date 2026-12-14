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


class WhatsAppTwilioChannel:
    name = "whatsapp"

    def send(self, db: Session, row: Outbox) -> SendResult:
        cfg = settings()
        if not cfg.enable_whatsapp or cfg.outbound_mode != "live":
            return SendResult(ok=True, provider_message_id=f"sim-wa-{row.id}", simulated=True)
        sid = cfg.smtp_user  # Twilio account SID lives in SMTP_USER for the demo env
        token = cfg.smtp_password
        sender = cfg.email_from
        if not (sid and token):
            return SendResult(ok=False, error="twilio credentials missing", simulated=False)
        try:
            resp = httpx.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
                auth=(sid, token),
                data={
                    "From": f"whatsapp:{sender}",
                    "To": f"whatsapp:{row.to_address}",
                    "Body": row.body,
                },
                timeout=20,
            )
            resp.raise_for_status()
            return SendResult(ok=True, provider_message_id=resp.json().get("sid"), simulated=False)
        except Exception as exc:
            log.warning("twilio_failed", extra={"extra_fields": {"error": str(exc)}})
            return SendResult(ok=False, error=str(exc), simulated=False)
