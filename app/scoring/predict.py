"""Conversion prediction at inference time.

Loads the trained model if present, otherwise falls back to rules. Either way the
output has the same shape (probability, bucket, explanation), so the UI and the
follow-up planner never care which one produced it.
"""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path

from sqlalchemy.orm import Session

from app.db.models import Lead
from app.scoring import rules_fallback
from app.scoring.features import (
    FEATURE_NAMES,
    SCORING_FEATURES,
    feature_explanations,
    features_for_lead,
)

log = logging.getLogger(__name__)
MODEL_PATH = Path(__file__).resolve().parent / "model.joblib"
METRICS_PATH = Path(__file__).resolve().parent / "model_metrics.json"


@lru_cache(maxsize=1)
def _load_model():  # noqa: ANN202 - joblib payload
    if not MODEL_PATH.exists():
        return None
    try:
        import joblib

        return joblib.load(MODEL_PATH)
    except Exception:  # version skew, corrupt file
        log.exception("model_load_failed")
        return None


def model_metrics() -> dict:
    if METRICS_PATH.exists():
        return json.loads(METRICS_PATH.read_text())
    return {"status": "not_trained"}


def predict(db: Session, lead: Lead) -> dict:
    vector = features_for_lead(db, lead)
    model = _load_model()
    source = "model"
    if model is not None:
        try:
            probability = float(model.predict_proba([vector.to_list(SCORING_FEATURES)])[0][1])
        except Exception:
            log.exception("model_predict_failed_falling_back_to_rules")
            probability, source = rules_fallback.score(vector), "rules"
    else:
        probability, source = rules_fallback.score(vector), "rules"

    explanation = {
        "source": source,
        "probability": round(probability, 4),
        "bucket": rules_fallback.bucket(probability),
        "top_features": rules_fallback.top_features(vector, probability),
        "feature_values": vector.to_dict(),
        "all_features": feature_explanations(vector),
        "model_metrics": model_metrics() if source == "model" else {"status": "rules_fallback"},
        "caveat": "Trained on synthetic outcomes; retrain on real conversions before using operationally.",
    }
    return explanation


def refresh_lead_score(db: Session, lead: Lead) -> dict:
    explanation = predict(db, lead)
    lead.score = explanation["probability"]
    lead.score_explanation = explanation
    db.commit()
    return explanation


def rescore_all(db: Session, limit: int = 500) -> int:
    from sqlalchemy import select

    leads = list(db.execute(select(Lead).limit(limit)).scalars())
    for lead in leads:
        refresh_lead_score(db, lead)
    return len(leads)


__all__ = [
    "predict",
    "refresh_lead_score",
    "rescore_all",
    "model_metrics",
    "FEATURE_NAMES",
    "SCORING_FEATURES",
]
