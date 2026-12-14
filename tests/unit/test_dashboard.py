"""Every dashboard page must render against a seeded database.

Streamlit's own test harness runs the real page functions, which is the only way to catch
the class of bug that once shipped here: a widget referencing a column that does not exist,
or naive/aware datetime arithmetic. Rendering all ten pages takes a couple of seconds.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

pytest.importorskip("streamlit", reason="dashboard dependencies are not installed")

from streamlit.testing.v1 import AppTest  # noqa: E402

PAGES = [
    "Overview",
    "Leads",
    "Conversations",
    "Products",
    "Follow-ups",
    "Escalations",
    "AI operations",
    "Evaluation",
    "Reports",
    "Admin & demo",
]


@pytest.fixture(scope="module")
def dashboard() -> AppTest:
    if str(ROOT / "dashboard") not in sys.path:
        sys.path.insert(0, str(ROOT / "dashboard"))
    at = AppTest.from_file(str(ROOT / "dashboard" / "main.py"), default_timeout=90)
    at.run()
    return at


def test_home_renders(dashboard: AppTest) -> None:
    assert not dashboard.exception
    assert dashboard.title or dashboard.markdown


@pytest.mark.parametrize("page", PAGES)
def test_each_page_renders(dashboard: AppTest, page: str) -> None:
    dashboard.radio[0].set_value(page)
    dashboard.run()
    assert not dashboard.exception, [e.value for e in dashboard.exception]


def test_escalations_page_shows_a_real_escalation(dashboard: AppTest) -> None:
    from app.db.models import Lead
    from app.db.session import SessionLocal
    from app.escalations import ensure_escalation

    db = SessionLocal()
    lead = Lead(
        name="Escalated Customer",
        phone_e164="+919700000042",
        city="Pune",
        source="test",
        status="engaged",
        stage="qualified",
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    ensure_escalation(db, lead.id, "discount_above_authority", "Asked for 10% off", severity="high")
    db.close()

    dashboard.radio[0].set_value("Escalations")
    dashboard.run()
    assert not dashboard.exception
    assert dashboard.dataframe, "escalation queue table is missing"
