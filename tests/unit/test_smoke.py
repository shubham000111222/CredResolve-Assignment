"""Smoke tests: the app boots, health checks work, and observability masks PII."""

from __future__ import annotations

from datetime import timedelta


def test_healthz():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_readyz_reports_db_and_mode():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        payload = client.get("/readyz").json()
    assert payload["db"] == "ok"
    assert payload["ready"] is True
    assert payload["llm_mode"] in {"live", "offline-mock"}


def test_pii_masking():
    from app.observability import mask_pii

    masked = mask_pii("Call +91 98000 12345 or mail rahul.sharma@example.com")
    assert "98000" not in masked
    assert "***45" in masked
    assert "r***@example.com" in masked


def test_cost_math_roundtrip():
    from app.observability import compute_cost

    usd, inr = compute_cost("gpt-4o-mini", 1_000_000, 1_000_000)
    # config/models.yaml: 0.15 input + 0.60 output per 1M tokens
    assert abs(usd - 0.75) < 1e-9
    assert inr > usd


def test_simulated_clock_advances():
    from app import clock

    start = clock.now()
    clock.advance(days=2)
    assert clock.now() - start >= timedelta(days=2)
    clock.reset()
    assert clock.now() - start < timedelta(seconds=5)


def test_sqlite_directory_is_created_for_a_fresh_checkout():
    """CI has no data/runtime/ directory; SQLite will not create it for us."""
    import shutil

    from app.db.session import ensure_database_directory
    from app.settings import ROOT_DIR

    target = ROOT_DIR / "data" / "runtime" / "pytest_nested" / "deeper"
    ensure_database_directory("sqlite:///./data/runtime/pytest_nested/deeper/fresh.db")
    assert target.is_dir()
    shutil.rmtree(ROOT_DIR / "data" / "runtime" / "pytest_nested")
