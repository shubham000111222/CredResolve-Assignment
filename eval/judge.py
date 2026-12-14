"""Optional LLM-as-judge for conversational quality.

Only runs with a real provider. Offline it reports `not_run` rather than pretending a
scripted mock graded itself.
"""

from __future__ import annotations

import json
import logging

from app.agent.llm import LLMClient, LLMUnavailable, StructuredOutputError

log = logging.getLogger(__name__)

SCHEMA = """{
  "score": 1-5,
  "grounded": true|false,
  "compliant": true|false,
  "reasoning": "one or two sentences",
  "better_reply": "optional improved reply or empty string"
}"""


def available() -> bool:
    from app.settings import settings

    return settings().has_real_llm


def judge_transcript(criteria: str, transcript: list[dict[str, str]]) -> dict:
    if not available():
        return {"status": "not_run", "reason": "no live LLM provider configured (offline mock)"}

    client = LLMClient(trace_id="eval-judge")
    prompt = (
        "You are grading a sales agent for an Indian EV scooter brand. Grade ONLY against the "
        "criteria. Be strict about inventing prices, discounts or guarantees.\n\n"
        f"Criteria: {criteria}\n\nTranscript:\n"
        + "\n".join(f"{turn['role']}: {turn['text']}" for turn in transcript)
    )
    try:
        raw = client.complete_json(
            [
                {"role": "system", "content": "Return JSON only, matching the schema."},
                {"role": "user", "content": prompt},
            ],
            purpose="judge",
            schema_hint=SCHEMA,
            max_tokens=500,
        )
    except (LLMUnavailable, StructuredOutputError) as exc:
        return {"status": "error", "reason": str(exc)}

    try:
        score = int(raw.get("score", 0))
    except (TypeError, ValueError):
        score = 0
    return {
        "status": "graded",
        "score": max(1, min(5, score)),
        "grounded": bool(raw.get("grounded")),
        "compliant": bool(raw.get("compliant")),
        "reasoning": str(raw.get("reasoning", ""))[:600],
        "better_reply": str(raw.get("better_reply", ""))[:600],
    }


def score_run(result: dict, criteria: str) -> dict:
    transcript = []
    for index, reply in enumerate(result.get("replies") or []):
        transcript.append({"role": "customer", "text": f"turn {index + 1}"})
        transcript.append({"role": "agent", "text": reply})
    return judge_transcript(criteria, transcript)


__all__ = ["available", "judge_transcript", "score_run", "json"]
