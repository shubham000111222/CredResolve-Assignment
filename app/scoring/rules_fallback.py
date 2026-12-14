"""Rules-based fallback scorer.

The model is trained on synthetic data, so it can be missing, stale or simply wrong
for a new segment. The product must still rank leads. These rules are transparent
enough to defend in a review, and they are the floor the model must beat.
"""

from __future__ import annotations

from typing import Any

from app.scoring.features import FeatureVector


def score(vector: FeatureVector) -> float:
    """0-1 heuristic conversion likelihood, deliberately conservative."""
    value = 0.05
    value += 0.10 * min(vector.source_tier, 4) / 4
    value += 0.12 if vector.has_consent_any else 0
    value += 0.06 if vector.has_whatsapp_consent else 0
    value += min(vector.turns, 10) * 0.012
    value -= min(vector.objections_count, 4) * 0.02
    value -= 0.08 if vector.negative_sentiment else 0
    value += 0.06 if vector.has_daily_km_fact else 0
    value += 0.05 if vector.has_budget_fact else 0
    value += 0.20 if vector.has_test_ride_booking else 0
    value += 0.10 * vector.response_speed
    return round(max(0.01, min(0.97, value)), 4)


def bucket(probability: float) -> str:
    if probability >= 0.6:
        return "Hot"
    if probability >= 0.35:
        return "Warm"
    return "Cold"


def top_features(vector: FeatureVector, probability: float) -> list[dict[str, Any]]:
    """Which of the available signals pushed the score, in plain language."""
    contributions: list[tuple[str, float]] = [
        ("test ride already booked", 0.20 if vector.has_test_ride_booking else 0.0),
        ("strong lead source", 0.10 * min(vector.source_tier, 4) / 4),
        ("contactable with consent", 0.12 if vector.has_consent_any else 0.0),
        ("conversation depth", min(vector.turns, 10) * 0.012),
        (
            "qualification data captured",
            0.11 if (vector.has_daily_km_fact and vector.has_budget_fact) else 0.0,
        ),
        ("fast responses", 0.10 * vector.response_speed),
        ("objections raised", -min(vector.objections_count, 4) * 0.02),
        ("negative sentiment", -0.08 if vector.negative_sentiment else 0.0),
    ]
    ranked = sorted(contributions, key=lambda item: abs(item[1]), reverse=True)
    return [
        {"feature": name, "impact": round(value, 3)} for name, value in ranked[:4] if value != 0
    ]
