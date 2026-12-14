"""HMAC-signed lead webhook: forged payloads never reach the database."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient


def _signed(payload: dict) -> tuple[str, str]:
    """Match the server's canonicalisation: sorted keys, compact separators."""
    from app.ingestion.webhook import sign

    body = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    return body, sign(body)


def test_valid_signature_creates_a_lead():
    from app.main import app

    payload = {
        "name": "Webhook Customer",
        "phone": "9876500099",
        "city": "Pune",
        "source": "crm_webhook",
    }
    _, signature = _signed(payload)

    with TestClient(app) as client:
        response = client.post(f"/api/leads/webhook?signature={signature}", json=payload)
        assert response.status_code == 200
        body = response.json()
        assert body["accepted"] is True
        assert body["lead"]["phone_e164"] == "+919876500099"
        lead_id = body["lead"]["id"]

        detail = client.get(f"/api/leads/{lead_id}").json()
        assert detail["source"] == "crm_webhook"


def test_forged_signature_is_rejected_before_ingestion():
    from app.main import app

    payload = {"name": "Forged", "phone": "9876500100", "source": "crm_webhook"}
    _, signature = _signed(payload)
    tampered = {**payload, "name": "Tampered"}

    with TestClient(app) as client:
        response = client.post(f"/api/leads/webhook?signature={signature}", json=tampered)
        assert response.status_code == 401
        assert "signature" in response.json()["detail"]["reason"]

    from app.db.models import Lead
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        assert db.query(Lead).filter_by(phone_e164="+919876500100").count() == 0
    finally:
        db.close()


def test_missing_signature_is_rejected():
    from app.main import app

    with TestClient(app) as client:
        response = client.post(
            "/api/leads/webhook",
            json={"name": "Unsigned", "phone": "9876500101", "source": "crm_webhook"},
        )
        assert response.status_code == 401


def test_unusable_row_returns_422_with_reasons():
    from app.main import app

    payload = {"name": "No Contact", "city": "Pune", "source": "crm_webhook"}
    _, signature = _signed(payload)

    with TestClient(app) as client:
        response = client.post(f"/api/leads/webhook?signature={signature}", json=payload)
        assert response.status_code == 422
        assert response.json()["detail"]["reasons"]
