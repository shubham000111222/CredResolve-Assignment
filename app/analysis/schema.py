"""Structured output contract for post-turn analysis (LLM + heuristic both fill it)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.analysis import taxonomies as tax


class FactCandidate(BaseModel):
    key: str
    value: str
    confidence: float = Field(default=0.8, ge=0, le=1)


class TurnAnalysis(BaseModel):
    intent: str = "other"
    sentiment: str = "neutral"
    sentiment_score: float = Field(default=0.0, ge=-1, le=1)
    objection_categories: list[str] = Field(default_factory=list)
    objections: list[str] = Field(default_factory=list)
    facts: list[FactCandidate] = Field(default_factory=list)
    qualification: dict[str, Any] = Field(default_factory=dict)
    disposition: str = "Interested-Follow-up"
    loss_reason: str | None = None
    next_best_action: str = "follow_up"
    summary: str = ""
    source: str = "heuristic"

    @field_validator("intent")
    @classmethod
    def _intent(cls, value: str) -> str:
        return tax.coerce(value, tax.INTENTS, "other")

    @field_validator("sentiment")
    @classmethod
    def _sentiment(cls, value: str) -> str:
        return tax.coerce(value, tax.SENTIMENTS, "neutral")

    @field_validator("disposition")
    @classmethod
    def _disposition(cls, value: str) -> str:
        return tax.coerce(value, tax.DISPOSITIONS, "Interested-Follow-up")

    @field_validator("loss_reason")
    @classmethod
    def _loss(cls, value: str | None) -> str | None:
        if value in (None, "", "null"):
            return None
        return tax.coerce(value, tax.LOSS_REASONS, "other")

    @field_validator("objection_categories")
    @classmethod
    def _objections(cls, values: list[str]) -> list[str]:
        return [tax.coerce(v, tax.OBJECTION_CATEGORIES, "other") for v in values][:5]


ANALYSIS_JSON_SCHEMA_HINT = f"""{{
  "intent": one of {tax.INTENTS},
  "sentiment": one of {tax.SENTIMENTS},
  "sentiment_score": number -1..1,
  "objection_categories": subset of {tax.OBJECTION_CATEGORIES},
  "objections": short quotes of objections raised,
  "facts": [{{"key": "daily_km|charging_access|parking|budget_inr|timeline|product_interest|decision_maker|city|exchange_vehicle|licence|family_use", "value": "string", "confidence": 0.0}}],
  "qualification": {{"need": "string", "budget": "string", "authority": "string", "timeline": "string"}},
  "disposition": one of {tax.DISPOSITIONS},
  "loss_reason": one of {tax.LOSS_REASONS} or null,
  "next_best_action": "short instruction",
  "summary": "three sentences, factual, no speculation"
}}"""
