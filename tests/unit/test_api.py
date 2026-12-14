"""HTTP surface: ingestion, chat, admin auth."""

from __future__ import annotations

from fastapi.testclient import TestClient


def _client():
    from app.main import app

    return TestClient(app)


def test_csv_import_accepts_then_deduplicates():
    csv = (
        "name,phone,email,city,source\n"
        "Asha,9876500011,asha@example.com,Pune,google_ads\n"
        "Ravi,9876500012,,Bengaluru,instagram\n"
    )
    with _client() as client:
        first = client.post("/api/leads/import", files={"file": ("leads.csv", csv, "text/csv")})
        assert first.status_code == 200
        assert first.json()["accepted"] == 2

        second = client.post("/api/leads/import", files={"file": ("leads.csv", csv, "text/csv")})
        assert second.json()["duplicates"] == 2
        assert second.json()["accepted"] == 0


def test_chat_returns_grounded_reply_and_records_outbound():
    from app.db.models import Lead, Outbox
    from app.db.session import SessionLocal

    db = SessionLocal()
    lead = Lead(
        name="API Customer",
        phone_e164="+919800000321",
        email="api@example.com",
        city="Bengaluru",
        source="website",
        status="engaged",
        stage="qualified",
        consent_whatsapp=True,
        consent_source="test",
    )
    db.add(lead)
    db.commit()
    lead_id = lead.id
    db.close()

    with _client() as client:
        response = client.post(
            "/api/chat",
            json={"lead_id": lead_id, "message": "How much does the 450X cost?"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["reply"]
        assert body["guardrail"]["ok"] is True
        assert isinstance(body["tool_calls"], list)

    db = SessionLocal()
    assert db.query(Outbox).filter_by(lead_id=lead_id, status="sent").count() >= 1
    db.close()


def test_admin_requires_token():
    with _client() as client:
        assert client.get("/admin/state").status_code == 401
        assert (
            client.get("/admin/state", headers={"X-Admin-Token": "test-admin"}).status_code == 200
        )
