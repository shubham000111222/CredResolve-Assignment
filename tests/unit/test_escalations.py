"""Escalation de-duplication: one open row per lead and reason."""

from __future__ import annotations

from app.db.models import Escalation, Lead
from app.db.session import SessionLocal
from app.escalations import ensure_escalation, open_escalation


def _lead(db) -> Lead:
    lead = Lead(
        name="Escalation Tester",
        phone_e164="+919700000001",
        email="esc@example.com",
        city="Pune",
        source="test",
        status="engaged",
        stage="qualified",
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return lead


def test_ensure_escalation_is_idempotent_per_reason():
    db = SessionLocal()
    lead = _lead(db)
    first, created_first = ensure_escalation(db, lead.id, "discount_above_authority", "10% asked")
    second, created_second = ensure_escalation(
        db, lead.id, "discount_above_authority", "asked again"
    )

    assert created_first is True
    assert created_second is False
    assert first.id == second.id
    assert db.query(Escalation).filter_by(lead_id=lead.id).count() == 1
    db.close()


def test_different_reason_creates_a_second_row_and_severity_upgrades():
    db = SessionLocal()
    lead = _lead(db)
    ensure_escalation(db, lead.id, "discount_above_authority", "10%", severity="medium")
    ensure_escalation(db, lead.id, "explicit_request", "human please", severity="low")
    assert db.query(Escalation).filter_by(lead_id=lead.id).count() == 2

    upgraded, created = ensure_escalation(
        db, lead.id, "explicit_request", "urgent now", severity="high"
    )
    assert created is False
    assert upgraded.severity == "high"
    assert open_escalation(db, lead.id, "explicit_request").id == upgraded.id
    db.close()


def test_repeated_discount_turns_keep_one_escalation():
    """The tool escalates, then the reply guard tries again: still one row."""

    from fastapi.testclient import TestClient

    from app.main import app
    from app.settings import get_settings

    headers = {"X-Admin-Token": get_settings().admin_token}
    with TestClient(app) as client:
        scenario = client.post("/admin/scenarios/discount/activate", headers=headers).json()
        lead_id = scenario["lead_id"]
        for _ in range(2):
            reply = client.post(
                "/api/chat", json={"lead_id": lead_id, "message": "Give me 10% off the 450X."}
            )
            assert reply.status_code == 200

    db = SessionLocal()
    assert db.query(Escalation).filter_by(lead_id=lead_id).count() == 1
    db.close()
