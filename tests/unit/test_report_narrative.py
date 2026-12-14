"""The report narrative must never survive an unsupported number.

This is the anti-fabrication contract for the daily report: the model sees aggregates, every
number it writes is verified against them, and provider failure still ships a truthful
report. The stub provider makes all three branches testable offline.
"""

from __future__ import annotations

import json

import pytest

from tests.unit.test_live_provider import StubProvider


def _aggregates() -> dict:
    return {
        "funnel": {
            "ingested": 197,
            "contacted": 50,
            "engaged": 49,
            "qualified": 29,
            "test_ride_booked": 29,
            "booking_paid": 12,
        },
        "conversion_rates_pct": {"lead_to_test_ride": 14.72, "test_ride_to_paid": 41.38},
        "response_time": {"p50_seconds": 42.0, "samples": 161},
        "objections": [{"category": "range", "count": 14, "unhandled": 0}],
        "loss_reasons": [{"reason": "no_response", "count": 11}],
        "followups": {"sent": 49, "replied_after_followup": 39, "reply_rate_pct": 79.59},
        "escalations": {
            "open": 1,
            "by_reason": [{"reason": "discount_above_authority", "count": 1}],
        },
        "opt_outs": 7,
        "ai_ops": {"hallucination_flags": 12, "tool_errors": 1, "llm_calls": 668},
        "leads_needing_attention": ["#193 Meera Iyer — discount_above_authority"],
    }


GOOD_NARRATIVE = {
    "key_patterns": ["197 leads ingested; 29 test rides booked (14.72% conversion)."],
    "problems": ["49 follow-ups produced 39 replies, a 79.59% reply rate."],
    "recommended_actions": [
        {
            "action": "Build a range objection play.",
            "metric": "14 conversations",
            "expected_impact": "fewer repeats",
        }
    ],
    "leads_needing_attention": ["#193 Meera Iyer — discount_above_authority"],
    "experiments": ["Two slots vs one in the booking prompt."],
}

BAD_NARRATIVE = {
    "key_patterns": ["Revenue rose 42% month on month after the new campaign."],
    "problems": ["Discounts of 18% were approved by agents."],
    "recommended_actions": [
        {"action": "Hire 3 more agents.", "metric": "42%", "expected_impact": "faster"}
    ],
    "leads_needing_attention": [],
    "experiments": ["Test a 25% referral bonus."],
}


@pytest.fixture()
def stub(monkeypatch):
    from app.agent import llm as llm_module
    from app.settings import get_settings

    with StubProvider() as server:
        monkeypatch.setenv("OPENAI_API_KEY", "test-key")
        monkeypatch.setenv("OPENAI_BASE_URL", server.base_url)
        monkeypatch.setenv("GEMINI_API_KEY", "")
        get_settings.cache_clear()
        real = llm_module.models_config
        monkeypatch.setattr(
            llm_module,
            "models_config",
            lambda: {
                **real(),
                "timeouts": {"request_seconds": 5, "max_retries": 0, "retry_backoff_seconds": 0},
            },
        )
        yield server
    get_settings.cache_clear()


def test_template_narrative_uses_only_aggregate_numbers():
    from app.reporting.insights import generate

    narrative = generate(_aggregates(), use_llm=False)

    assert narrative["source"] == "template"
    joined = " ".join(narrative["key_patterns"] + narrative["problems"])
    assert "197" in joined and "29" in joined
    assert "42%" not in joined  # nothing invented
    assert any("range" in action["action"] for action in narrative["recommended_actions"])


def test_grounded_model_narrative_is_kept(stub):
    from app.reporting.insights import generate

    stub.scripted = [json.dumps(GOOD_NARRATIVE)]
    narrative = generate(_aggregates())

    assert narrative["source"] == "llm"
    assert narrative["key_patterns"] == GOOD_NARRATIVE["key_patterns"]
    assert len(stub.requests) == 1


def test_invented_numbers_force_a_rewrite_then_fallback_to_the_template(stub):
    from app.reporting.insights import generate

    # First answer is fabricated, second answer is fabricated too: the report falls back.
    stub.scripted = [json.dumps(BAD_NARRATIVE), json.dumps(BAD_NARRATIVE)]
    narrative = generate(_aggregates())

    assert narrative["source"] == "template_after_rejection"
    text = " ".join(narrative["key_patterns"] + narrative["problems"])
    assert "42%" not in text
    assert "18%" not in text
    assert "197" in text  # the deterministic narrative is what ships
    assert narrative["rejected_claims"]
    assert len(stub.requests) >= 2


def test_provider_outage_still_produces_a_labelled_report(stub):
    from app.reporting.insights import generate

    stub.mode = "error"
    narrative = generate(_aggregates())

    assert narrative["source"] == "template"
    assert narrative["narrative_note"]
    assert "197" in " ".join(narrative["key_patterns"])
