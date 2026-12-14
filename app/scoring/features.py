"""Feature extraction shared by training and inference.

If training and scoring used different features, the model would be silently wrong.
Everything therefore flows through `build_features`.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Lead, Message, Objection

SOURCE_TIERS = {
    "walk_in": 4,
    "referral": 3,
    "event": 3,
    "website": 2,
    "webhook": 2,
    "marketplace": 1,
    "google_ads": 1,
    "instagram": 1,
    "seed_csv": 1,
}

FEATURE_NAMES = [
    "source_tier",
    "has_consent_any",
    "has_whatsapp_consent",
    "language_non_english",
    "preferred_channel_known",
    "turns",
    "objections_count",
    "negative_sentiment",
    "has_budget_fact",
    "has_daily_km_fact",
    "has_test_ride_booking",
    "response_speed",
]

# The production scorer must work *before* a booking exists, so the funnel flag is
# excluded from the model. Keeping it in would inflate AUC while making the score
# useless for prioritising leads that have not converted yet.
SCORING_FEATURES = [name for name in FEATURE_NAMES if name != "has_test_ride_booking"]


@dataclass
class FeatureVector:
    source_tier: float = 1
    has_consent_any: float = 0
    has_whatsapp_consent: float = 0
    language_non_english: float = 0
    preferred_channel_known: float = 0
    turns: float = 0
    objections_count: float = 0
    negative_sentiment: float = 0
    has_budget_fact: float = 0
    has_daily_km_fact: float = 0
    has_test_ride_booking: float = 0
    response_speed: float = 0

    def to_list(self, features: list[str] | None = None) -> list[float]:
        data = asdict(self)
        return [float(data[name]) for name in (features or SCORING_FEATURES)]

    def to_dict(self) -> dict[str, float]:
        return {name: float(value) for name, value in asdict(self).items()}


def build_features(
    *,
    source: str | None,
    consent_whatsapp: bool,
    consent_email: bool,
    consent_call: bool,
    language: str | None,
    preferred_channel: str | None,
    turns: int,
    objections_count: int,
    negative_sentiment: bool,
    has_budget_fact: bool,
    has_daily_km_fact: bool,
    has_test_ride_booking: bool,
    median_reply_latency_min: float | None,
) -> FeatureVector:
    """Single construction point — used by both `train.py` and `predict.py`."""
    latency = median_reply_latency_min if median_reply_latency_min is not None else 180.0
    # Fast replies correlate with engagement; cap the signal so one outlier can't dominate.
    response_speed = max(0.0, min(1.0, (240.0 - latency) / 240.0))
    return FeatureVector(
        source_tier=float(SOURCE_TIERS.get((source or "").lower(), 1)),
        has_consent_any=float(any([consent_whatsapp, consent_email, consent_call])),
        has_whatsapp_consent=float(bool(consent_whatsapp)),
        language_non_english=float(bool(language and language.lower() not in {"en", "english"})),
        preferred_channel_known=float(bool(preferred_channel)),
        turns=float(min(turns, 40)),
        objections_count=float(min(objections_count, 8)),
        negative_sentiment=float(negative_sentiment),
        has_budget_fact=float(has_budget_fact),
        has_daily_km_fact=float(has_daily_km_fact),
        has_test_ride_booking=float(has_test_ride_booking),
        response_speed=round(response_speed, 3),
    )


def features_for_lead(db: Session, lead: Lead) -> FeatureVector:
    """Inference-time extraction from the live database."""
    from datetime import timedelta

    from app.db.models import Booking, LeadFact

    turns = int(
        db.execute(select(func.count(Message.id)).where(Message.lead_id == lead.id)).scalar() or 0
    )
    objections = int(
        db.execute(select(func.count(Objection.id)).where(Objection.lead_id == lead.id)).scalar()
        or 0
    )
    facts = {
        fact.key
        for fact in db.execute(select(LeadFact).where(LeadFact.lead_id == lead.id)).scalars()
    }
    negative = bool(
        db.execute(
            select(Message)
            .where(Message.lead_id == lead.id, Message.sentiment == "negative")
            .limit(1)
        ).first()
    )
    booking = bool(db.execute(select(Booking).where(Booking.lead_id == lead.id).limit(1)).first())

    # Median gap between an inbound message and the next outbound one.
    messages = list(
        db.execute(select(Message).where(Message.lead_id == lead.id).order_by(Message.id)).scalars()
    )
    gaps: list[float] = []
    for index, message in enumerate(messages[:-1]):
        if message.direction == "inbound" and messages[index + 1].direction == "outbound":
            from app.clock import as_utc

            gap = (as_utc(messages[index + 1].created_at) - as_utc(message.created_at)) / timedelta(
                minutes=1
            )
            gaps.append(max(0.0, float(gap)))
    gaps.sort()
    median_gap = gaps[len(gaps) // 2] if gaps else None

    return build_features(
        source=lead.source,
        consent_whatsapp=lead.consent_whatsapp,
        consent_email=lead.consent_email,
        consent_call=lead.consent_call,
        language=lead.language,
        preferred_channel=lead.preferred_channel,
        turns=turns,
        objections_count=objections,
        negative_sentiment=negative,
        has_budget_fact="budget_inr" in facts,
        has_daily_km_fact="daily_km" in facts,
        has_test_ride_booking=booking,
        median_reply_latency_min=median_gap,
    )


def feature_explanations(vector: FeatureVector) -> list[dict[str, Any]]:
    """Human-readable reasons, used in the UI when the model is unavailable."""
    labels = {
        "source_tier": "lead source quality",
        "has_consent_any": "contactable (consent on record)",
        "has_whatsapp_consent": "WhatsApp consent",
        "turns": "conversation depth",
        "objections_count": "objections raised",
        "negative_sentiment": "negative sentiment",
        "has_budget_fact": "budget captured",
        "has_daily_km_fact": "daily distance captured",
        "has_test_ride_booking": "test ride booked",
        "response_speed": "fast first response",
    }
    return [
        {"feature": name, "label": labels.get(name, name), "value": float(getattr(vector, name))}
        for name in FEATURE_NAMES
    ]
