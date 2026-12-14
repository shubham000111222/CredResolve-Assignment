"""Reporting: aggregate shape, narrative verification, and idempotent delivery."""

from __future__ import annotations

from app.reporting.aggregates import collect
from app.reporting.deliver import generate, generate_and_deliver
from app.reporting.insights import generate as generate_insights
from app.reporting.verify import verify_narrative


def test_collect_returns_consistent_funnel(db, make_lead):
    lead = make_lead()
    lead.stage, lead.status = "booking_paid", "converted"
    db.commit()
    aggregates = collect(db)
    assert aggregates["funnel"]["ingested"] == 1
    assert aggregates["funnel"]["booking_paid"] == 1
    assert aggregates["conversion_rates_pct"]["lead_to_paid"] == 100.0
    assert "p50_seconds" in aggregates["response_time"]
    assert aggregates["data_confidence"]
    assert aggregates["sample_sizes"]["leads"] == 1
    for key in ("ai_ops", "objections", "followups", "escalations", "loss_reasons"):
        assert key in aggregates


def test_paid_leads_are_not_double_counted(db, make_lead):
    lead = make_lead()
    lead.stage, lead.status = "booking_paid", "converted"
    db.commit()
    from app.db.models import Payment

    db.add(Payment(lead_id=lead.id, amount=2500.0, status="paid"))
    db.commit()
    assert collect(db)["funnel"]["booking_paid"] == 1


def test_template_narrative_passes_verification(db):
    aggregates = collect(db)
    narrative = generate_insights(aggregates, use_llm=False)
    assert narrative["key_patterns"]
    assert narrative["recommended_actions"]
    assert verify_narrative(narrative, aggregates) == []


def test_generate_produces_markdown_and_html(db, make_lead):
    make_lead(name="Asha")
    result = generate(db, use_llm=False)
    assert "Key patterns" in result["markdown"]
    assert "<html" in result["html"]
    assert result["verification_failures"] == 0
    assert result["narrative"]["source"] == "template"


def test_delivery_is_idempotent_per_day(db):
    first = generate_and_deliver(use_llm=False)
    second = generate_and_deliver(use_llm=False)
    assert first["status"] in {"delivered", "delivery_failed"}
    assert second["status"] == "skipped"
    # Forced regeneration is allowed (the admin button needs it).
    forced = generate_and_deliver(force=True, use_llm=False)
    assert forced["status"] in {"delivered", "delivery_failed"}


def test_report_delivery_is_recorded_on_the_report_row(db):
    """The daily report is an internal ops email, not customer outreach.

    It therefore bypasses the customer consent/allowlist gates (which would be the wrong
    control for a management report) and records delivery on the Report row instead. In
    simulated mode nothing leaves the building, and that fact is stored, not implied.
    """
    from app.db.models import Report

    result = generate_and_deliver(use_llm=False)
    report = db.get(Report, result["report_id"])
    assert report.delivered_to
    assert report.delivered_at is not None
    assert report.status == "delivered"
    assert result["simulated_email"] is True


def test_offline_reports_say_why_the_narrative_is_deterministic(db, monkeypatch):
    """No model key must not look like a model failure in the artefact a reviewer reads."""
    from app.settings import get_settings

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    get_settings.cache_clear()

    result = generate(db, use_llm=True)

    assert result["narrative"]["source"] == "template"
    assert "deterministically" in (result["narrative"]["narrative_note"] or "")
    assert result["verification_failures"] == 0
    get_settings.cache_clear()
