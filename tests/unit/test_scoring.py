"""Scoring: feature contract, model output, rules fallback and refresh."""

from __future__ import annotations

from app.scoring.features import FEATURE_NAMES, SCORING_FEATURES, FeatureVector, features_for_lead
from app.scoring.predict import model_metrics, predict, refresh_lead_score
from app.scoring.rules_fallback import bucket
from app.scoring.rules_fallback import score as rules_score


def _vector(**overrides) -> FeatureVector:
    defaults = {
        "source_tier": 2.0,
        "has_consent_any": 1.0,
        "has_whatsapp_consent": 1.0,
        "language_non_english": 0.0,
        "preferred_channel_known": 1.0,
        "turns": 4.0,
        "objections_count": 1.0,
        "negative_sentiment": 0.0,
        "has_budget_fact": 0.0,
        "has_daily_km_fact": 0.0,
        "has_test_ride_booking": 0.0,
        "response_speed": 0.5,
    }
    defaults.update(overrides)
    return FeatureVector(**defaults)


def test_no_funnel_leak_in_features():
    # Booking/payment outcomes must never be inputs: the score has to be useful *before*
    # the booking exists (see docs/results/scoring_metrics.md).
    assert "has_test_ride_booking" not in SCORING_FEATURES
    assert not any("booking" in name or "paid" in name for name in SCORING_FEATURES)


def test_features_cover_expected_signals(db, make_lead):
    lead = make_lead(consent_whatsapp=True)
    values = features_for_lead(db, lead).to_dict()
    assert set(values) == set(FEATURE_NAMES)
    assert values["has_whatsapp_consent"] == 1.0
    assert 0.0 <= values["response_speed"] <= 1.0
    assert values["source_tier"] >= 1.0


def test_predict_returns_probability_bucket_and_explanation(db, make_lead):
    lead = make_lead()
    result = predict(db, lead)
    assert 0.0 <= result["probability"] <= 1.0
    assert result["bucket"] in {"Cold", "Warm", "Hot"}
    assert result["source"] in {"model", "rules"}
    assert isinstance(result["top_features"], list)
    assert result["caveat"]


def test_refresh_writes_score_to_lead(db, make_lead):
    lead = make_lead()
    assert lead.score is None
    refresh_lead_score(db, lead)
    db.refresh(lead)
    assert lead.score is not None and 0 <= lead.score <= 1
    assert lead.score_explanation["probability"] == lead.score


def test_rules_fallback_rewards_engagement(db):
    cold = _vector(turns=1.0, has_consent_any=0.0, has_whatsapp_consent=0.0, response_speed=0.1)
    warm = _vector(
        turns=12.0,
        has_budget_fact=1.0,
        has_daily_km_fact=1.0,
        response_speed=0.9,
        preferred_channel_known=1.0,
    )
    assert rules_score(warm) > rules_score(cold)
    assert bucket(0.02) != bucket(0.9)


def test_model_metrics_are_recorded_honestly():
    metrics = model_metrics()
    assert metrics.get("auc") is not None
    assert metrics["status"] == "trained"
    assert metrics["trained_on"] == "synthetic_outcomes.csv"
