"""Report-level numeric verification.

Same verifier as the chat agent, applied to the narrative: if a sentence's number
cannot be found in the aggregates, that sentence is a liability. Reusing one verifier
means "what counts as traceable" is defined in exactly one place.
"""

from __future__ import annotations

from typing import Any

from app.agent.guardrails import Violation, verify_numbers


def verify_narrative(narrative: dict[str, Any], aggregates: dict[str, Any]) -> list[Violation]:
    violations: list[Violation] = []
    for field in ("key_patterns", "problems", "experiments"):
        for text in narrative.get(field) or []:
            violations.extend(verify_numbers(str(text), [aggregates]))
    for action in narrative.get("recommended_actions") or []:
        for key in ("action", "metric", "expected_impact"):
            violations.extend(verify_numbers(str(action.get(key, "")), [aggregates]))
    return violations
