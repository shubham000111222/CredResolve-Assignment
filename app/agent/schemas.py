"""Pydantic argument schemas for every tool.

Two jobs:
1. Generate the JSON-schema shown to the model (`model_json_schema()`), so the spec
   and the validation can never drift apart.
2. Validate model output at the boundary. `extra="forbid"` matters: a model that
   invents a parameter gets a structured error it can correct, instead of a silent
   no-op.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SearchKBArgs(ToolArgs):
    query: str = Field(min_length=2, max_length=300, description="What to look up")
    doc: str | None = Field(
        default=None, description="Optional KB document filter, e.g. 'charging'"
    )
    k: int = Field(default=4, ge=1, le=8)


class GetProductArgs(ToolArgs):
    product_id: str = Field(description="Catalog id, e.g. ather-450x / rizta-s")


class ListProductsArgs(ToolArgs):
    segment: str | None = Field(default=None, description="family|commuter|performance|enthusiast")
    family: str | None = Field(default=None, description="Rizta or 450")
    max_price: int | None = Field(default=None, description="Budget ceiling in INR")


class CompareProductsArgs(ToolArgs):
    product_ids: list[str] = Field(min_length=2, max_length=3)


class CompetitorArgs(ToolArgs):
    name: str = Field(description="ola | iqube | chetak")


class OffersArgs(ToolArgs):
    product_id: str
    city: str | None = None


class PlansArgs(ToolArgs):
    plan_id: str | None = None
    kind: Literal["plan", "accessory"] | None = None


class EMIArgs(ToolArgs):
    product_id: str
    down_payment: float | None = Field(default=None, ge=0, description="INR; default 10% of price")
    tenure_months: int = Field(default=36, ge=6, le=60)


class SlotsArgs(ToolArgs):
    city: str
    date_range: str = Field(default="next_3_days", description="next_3_days | tomorrow | next_week")


class BookTestRideArgs(ToolArgs):
    product_id: str
    slot: str = Field(description="ISO start time returned by check_test_ride_slots")
    location: str | None = None


class RescheduleArgs(ToolArgs):
    booking_id: int
    new_slot: str


class CancelArgs(ToolArgs):
    booking_id: int
    reason: str | None = None


class PaymentLinkArgs(ToolArgs):
    booking_id: int
    amount: float | None = Field(default=None, description="Defaults to the booking amount")


class DiscountArgs(ToolArgs):
    product_id: str | None = None
    percent: float = Field(ge=0, le=100)
    justification: str = Field(min_length=3, max_length=300)


class UpdateLeadArgs(ToolArgs):
    fields: dict[str, str | bool | None] = Field(
        description="Whitelisted lead fields: name, city, language, preferred_channel, "
        "preferred_time_window, email, phone_e164"
    )


class RecordFactArgs(ToolArgs):
    key: str = Field(
        description="daily_km | charging_access | parking | budget_inr | timeline | "
        "product_interest | decision_maker | city | exchange_vehicle | licence | family_use"
    )
    value: str
    confidence: float = Field(default=0.85, ge=0, le=1)
    evidence: str | None = Field(default=None, description="Quote that supports the fact")


class CallbackArgs(ToolArgs):
    when: str = Field(description="Natural language: 'tomorrow 11:00', '2026-12-16T15:00'")
    channel: str = Field(default="call", description="call | whatsapp | email")
    reason: str | None = None


class ScheduleFollowUpArgs(ToolArgs):
    due_at: str
    channel: str
    reason: str
    context: str | None = None


class EscalateArgs(ToolArgs):
    reason: str = Field(
        description="complaint | high_value_stalled | legal | repeated_failure | "
        "explicit_request | out_of_scope"
    )
    severity: str = Field(default="medium", description="low | medium | high")
    summary: str = Field(min_length=5, max_length=500)


class OptOutArgs(ToolArgs):
    scope: str = Field(default="all", description="all | whatsapp | email | call")
