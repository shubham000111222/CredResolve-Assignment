"""Controlled vocabularies.

Reporting is only as good as its categories. These lists are the single contract
between the analyser, the dashboard, the eval rubric and the report — adding an
objection category here is the only change needed to make it appear everywhere
(also documented in docs/OWNERSHIP.md).
"""

from __future__ import annotations

INTENTS = [
    "greeting",
    "product_information",
    "pricing",
    "finance_emi",
    "range_question",
    "charging_question",
    "warranty_question",
    "service_question",
    "subsidy_question",
    "resale_question",
    "exchange_question",
    "test_ride_request",
    "booking_request",
    "payment",
    "competitor_comparison",
    "discount_request",
    "objection",
    "callback_request",
    "escalation_request",
    "opt_out",
    "small_talk",
    "other",
]

OBJECTION_CATEGORIES = [
    "price",
    "range",
    "charging",
    "resale",
    "service",
    "competitor",
    "timing",
    "trust",
    "subsidy",
    "other",
]

DISPOSITIONS = [
    "Test Ride Booked",
    "Booking Paid",
    "Interested-Follow-up",
    "Callback Requested",
    "Needs Human",
    "Not Interested-Price",
    "Not Interested-Competitor",
    "Not Interested-Range/Charging",
    "Not Qualified",
    "Opted Out",
    "No Response",
    "Invalid Lead",
]

LOSS_REASONS = [
    "price",
    "competitor",
    "range",
    "charging",
    "timing",
    "trust",
    "service",
    "opted_out",
    "invalid_lead",
    "no_response",
    "other",
]

SENTIMENTS = ["positive", "neutral", "negative", "mixed"]

DISPOSITION_TO_STAGE = {
    "Test Ride Booked": "test_ride_booked",
    "Booking Paid": "booking_paid",
    "Interested-Follow-up": "qualified",
    "Callback Requested": "callback_requested",
    "Needs Human": "escalated",
    "Not Interested-Price": "lost",
    "Not Interested-Competitor": "lost",
    "Not Interested-Range/Charging": "lost",
    "Not Qualified": "lost",
    "Opted Out": "opted_out",
    "No Response": "contacted",
    "Invalid Lead": "invalid",
}

DISPOSITION_TO_STATUS = {
    "Test Ride Booked": "qualified",
    "Booking Paid": "converted",
    "Interested-Follow-up": "engaged",
    "Callback Requested": "engaged",
    "Needs Human": "engaged",
    "Not Interested-Price": "lost",
    "Not Interested-Competitor": "lost",
    "Not Interested-Range/Charging": "lost",
    "Not Qualified": "lost",
    "Opted Out": "closed",
    "No Response": "contacted",
    "Invalid Lead": "lost",
}

DISPOSITION_TO_LOSS_REASON = {
    "Not Interested-Price": "price",
    "Not Interested-Competitor": "competitor",
    "Not Interested-Range/Charging": "range",
    "Not Qualified": "other",
    "Opted Out": "opted_out",
    "Invalid Lead": "invalid_lead",
    "No Response": "no_response",
}


def coerce(value: str | None, allowed: list[str], default: str) -> str:
    """Never let an invented category break the dashboard."""
    if not value:
        return default
    cleaned = value.strip()
    for option in allowed:
        if option.lower() == cleaned.lower():
            return option
    aliases = {
        "price objection": "price",
        "too expensive": "price",
        "range anxiety": "range",
        "not interested": "other",
        "test ride": "Test Ride Booked",
    }
    return aliases.get(cleaned.lower(), default)
