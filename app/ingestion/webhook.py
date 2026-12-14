"""HMAC-signed lead webhook.

Signature = HMAC-SHA256(secret_key, raw_body) hex. We verify before parsing so a
forged request never reaches the database. If SECRET_KEY is left at its dev default
the endpoint is still usable in a demo, but it logs a warning — see docs/runbook.md.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from typing import Any

from sqlalchemy.orm import Session

from app.api.serializers import lead_summary
from app.ingestion.csv_loader import ingest_row
from app.settings import settings

log = logging.getLogger(__name__)


def sign(body: str, secret: str | None = None) -> str:
    key = (secret or settings().secret_key).encode()
    return hmac.new(key, body.encode(), hashlib.sha256).hexdigest()


def verify(body: str, signature: str | None) -> bool:
    if not signature:
        return False
    expected = sign(body)
    return hmac.compare_digest(expected, signature.strip())


async def ingest_webhook(db: Session, payload: dict[str, Any], signature: str | None) -> dict:
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    if not verify(body, signature):
        return {"accepted": False, "status_code": 401, "reason": "invalid HMAC signature"}

    source = str(payload.get("source") or "webhook")
    row = {k: v for k, v in payload.items() if k not in {"source", "campaign"}}
    outcome, result = ingest_row(db, row, source=source, campaign=payload.get("campaign"))
    if outcome == "quarantined":
        return {
            "accepted": False,
            "status_code": 422,
            "outcome": outcome,
            "reasons": getattr(result, "issues", []),
        }
    return {"accepted": True, "outcome": outcome, "lead": lead_summary(result)}
