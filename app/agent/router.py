"""Model routing: cheap by default, expensive when it matters.

Escalating every turn to a frontier model is the easy (and expensive) choice. We
start on gpt-4o-mini and only escalate when there is a reason: a high-value lead, a
complex objection, or a turn that already failed guardrails. The decision and its
reason are stored on the trace so cost reviews can ask "was escalation worth it".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.db.models import Lead
from app.settings import get_settings, models_config

COMPLEX_OBJECTION_HINTS = (
    "competitor",
    "ola",
    "iqube",
    "chetak",
    "subsidy",
    "legal",
    "warranty claim",
    "refund",
    "complaint",
)


@dataclass
class RoutingDecision:
    model_spec: dict[str, str]
    reason: str
    escalated: bool
    signals: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        # Which model was *preferred*, and which one actually served the turn, are different
        # facts. Without provider credentials the offline double answers, and a trace that only
        # showed "gpt-4o-mini" would be describing a call that never happened.
        offline = not get_settings().has_real_llm
        return {
            "model": self.model_spec,
            "served_by": (
                {"provider": "mock", "model": "mock (offline)"} if offline else self.model_spec
            ),
            "reason": self.reason,
            "escalated": self.escalated,
            "signals": self.signals,
        }


def decide(
    *,
    lead: Lead | None,
    user_text: str,
    guardrail_failures: int = 0,
    turn: int = 0,
    purpose: str = "chat",
) -> RoutingDecision:
    cfg = models_config()
    routing = cfg.get("routing", {}).get(purpose, cfg["routing"]["chat"])
    rules = cfg.get("router", {}).get("escalate_when", {})
    primary = routing.get("primary")
    escalate_spec = routing.get("escalate")

    reasons: list[str] = []
    signals: dict[str, Any] = {}

    text = (user_text or "").lower()
    complex_objection = any(hint in text for hint in COMPLEX_OBJECTION_HINTS)
    if complex_objection:
        reasons.append("complex objection or comparison")

    low_confidence = guardrail_failures >= int(rules.get("failed_guardrail_checks_at", 2))
    if low_confidence:
        reasons.append(f"{guardrail_failures} failed guardrail checks")
        signals["guardrail_failures"] = guardrail_failures

    high_value = False
    if lead is not None and lead.score is not None:
        threshold = float(rules.get("high_value_score_above", 0.8))
        high_value = lead.score >= threshold
        signals["lead_score"] = lead.score
        if high_value:
            reasons.append(f"high-value lead (score {lead.score:.2f})")

    if escalate_spec and reasons:
        return RoutingDecision(escalate_spec, "; ".join(reasons), True, signals)
    return RoutingDecision(primary, "default cheap model", False, signals)
