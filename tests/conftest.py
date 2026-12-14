"""Shared pytest fixtures.

Tests never touch the developer's database: every test module gets an isolated
SQLite file, and the engine cache is reset around it.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def isolated_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    tmpdir = tempfile.mkdtemp(prefix="aria-test-")
    db_path = os.path.join(tmpdir, "test.db")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("ADMIN_TOKEN", "test-admin")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "hash")
    monkeypatch.setenv("OUTBOUND_MODE", "simulated")
    monkeypatch.setenv("FAILURE_INJECTION", "")

    from app import clock
    from app.db import session as db_session
    from app.settings import get_settings

    get_settings.cache_clear()
    db_session.reset_engine()
    clock.reset()
    db_session.create_all()
    yield
    db_session.reset_engine()
    get_settings.cache_clear()
    clock.reset()


@pytest.fixture()
def db():
    from app.db.session import SessionLocal

    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def make_lead(db):
    """Factory for leads with sane consent defaults."""
    from app.db.models import Lead

    def _make(**kwargs) -> Lead:
        defaults = {
            "name": "Test Customer",
            "phone_e164": "+919800000001",
            "city": "Bengaluru",
            "source": "website",
            "consent_whatsapp": True,
            "consent_email": True,
            "consent_call": True,
            "consent_source": "web_form_v1",
        }
        defaults.update(kwargs)
        lead = Lead(**defaults)
        db.add(lead)
        db.commit()
        db.refresh(lead)
        return lead

    return _make
