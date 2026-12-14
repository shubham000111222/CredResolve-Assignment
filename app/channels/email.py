"""Email delivery (Resend API or SMTP).

Used for the daily management report and for consented email follow-ups. In
simulated mode we never open a socket — the outbox row is the artefact.
"""

from __future__ import annotations

import logging

import httpx
from sqlalchemy.orm import Session

from app.channels.base import SendResult
from app.db.models import Outbox
from app.settings import settings

log = logging.getLogger(__name__)


def send_email(to: str, subject: str, body: str, html: str | None = None) -> SendResult:
    cfg = settings()
    if cfg.outbound_mode != "live":
        return SendResult(ok=True, provider_message_id="simulated-email", simulated=True)
    if cfg.resend_api_key:
        try:
            resp = httpx.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {cfg.resend_api_key}"},
                json={
                    "from": cfg.email_from,
                    "to": [to],
                    "subject": subject,
                    "text": body,
                    "html": html or f"<pre>{body}</pre>",
                },
                timeout=20,
            )
            resp.raise_for_status()
            return SendResult(ok=True, provider_message_id=resp.json().get("id"), simulated=False)
        except Exception as exc:
            log.warning("resend_failed", extra={"extra_fields": {"error": str(exc)}})
            return SendResult(ok=False, error=str(exc), simulated=False)
    if cfg.smtp_host:
        import smtplib
        from email.mime.text import MIMEText

        try:
            msg = MIMEText(html or body, "html" if html else "plain")
            msg["Subject"] = subject
            msg["From"] = cfg.email_from
            msg["To"] = to
            with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=20) as server:
                server.starttls()
                if cfg.smtp_user:
                    server.login(cfg.smtp_user, cfg.smtp_password)
                server.send_message(msg)
            return SendResult(ok=True, provider_message_id="smtp", simulated=False)
        except Exception as exc:
            log.warning("smtp_failed", extra={"extra_fields": {"error": str(exc)}})
            return SendResult(ok=False, error=str(exc), simulated=False)
    return SendResult(ok=False, error="no email provider configured", simulated=False)


class EmailChannel:
    name = "email"

    def send(self, db: Session, row: Outbox) -> SendResult:
        return send_email(row.to_address, "Ather — a message from Aria", row.body)
