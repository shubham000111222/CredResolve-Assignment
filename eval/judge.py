"""Optional LLM-as-judge for conversational quality.

Only runs with a real provider. Offline it reports `not_run` rather than pretending a
scripted mock graded itself.
"""

from __future__ import annotations

import functools
import json
import logging
from pathlib import Path

from app.agent.llm import LLMClient, LLMUnavailable, StructuredOutputError

log = logging.getLogger(__name__)

RUBRICS = Path(__file__).with_name("rubrics.yaml")

SCHEMA = """{
  "score": 1-5,
  "dimension_scores": {"<dimension id>": 1-5, "...": 1-5},
  "grounded": true|false,
  "compliant": true|false,
  "reasoning": "one or two sentences",
  "better_reply": "optional improved reply or empty string"
}"""


@functools.lru_cache(maxsize=4)
def load_rubric(name: str = "conversation_quality") -> dict:
    """Read `eval/rubrics.yaml`. Cached: the file is edited by humans, not by requests."""
    import yaml

    data = yaml.safe_load(RUBRICS.read_text(encoding="utf-8"))
    rubric = data.get("rubrics", {}).get(name)
    if rubric is None:
        raise KeyError(f"no rubric named {name!r} in {RUBRICS}")
    return rubric


def rubric_prompt(name: str = "conversation_quality") -> str:
    """Turn the rubric into the exact text the judge is asked to apply."""
    rubric = load_rubric(name)
    lines = [rubric["description"], "", f"Score each dimension 1-{rubric['scale'][1]}:", ""]
    for dim in rubric["dimensions"]:
        lines.append(f"- {dim['id']} (weight {dim['weight']}): {dim['question']}")
        for score, anchor in (dim.get("anchors") or {}).items():
            lines.append(f"    {score} = {anchor}")
    hard = rubric.get("hard_fails") or []
    if hard:
        lines += ["", "Hard fails (score the compliance dimension 1 if any applies):"]
        lines += [f"- {item['description']}" for item in hard]
    return "\n".join(lines)


def weighted_score(rubric: dict, dimension_scores: dict) -> float | None:
    """Weighted 1-5 score, or None if the judge skipped a dimension.

    Recomputing the weighted score here rather than trusting a single number the model
    produced means a judge that only filled in the easy dimensions cannot inflate its grade.
    """
    dims = rubric.get("dimensions") or []
    if not dims or any(dim["id"] not in dimension_scores for dim in dims):
        return None
    total = sum(float(dimension_scores[dim["id"]]) * float(dim["weight"]) for dim in dims)
    weight = sum(float(dim["weight"]) for dim in dims) or 1.0
    return round(total / weight, 2)


def available() -> bool:
    from app.settings import settings

    return settings().has_real_llm


def judge_transcript(
    criteria: str, transcript: list[dict[str, str]], *, rubric_name: str | None = None
) -> dict:
    if not available():
        return {"status": "not_run", "reason": "no live LLM provider configured (offline mock)"}

    rubric = load_rubric(rubric_name) if rubric_name else None
    if rubric and not criteria:
        criteria = rubric_prompt(rubric_name or "conversation_quality")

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
    dimension_scores = {
        str(key): value for key, value in (raw.get("dimension_scores") or {}).items()
    }
    recomputed = weighted_score(rubric, dimension_scores) if rubric else None
    return {
        "status": "graded",
        "score": max(1, min(5, score)),
        "weighted_score": recomputed,
        "dimension_scores": dimension_scores,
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


def agreement(pairs: list[tuple[int, int]]) -> dict:
    """Cohen's kappa for judge-vs-human scores (1-5), plus the raw agreement rate.

    Kappa rather than plain agreement because a judge that says "4" to everything would
    otherwise score well on a friendly sample. Needs at least two non-degenerate pairs.
    """
    if len(pairs) < 2:
        return {"status": "not_run", "reason": "need at least two labelled pairs"}
    human = [h for h, _ in pairs]
    machine = [j for _, j in pairs]
    observed = sum(1 for h, j in pairs if h == j) / len(pairs)
    labels = sorted(set(human) | set(machine))
    expected = sum(
        (human.count(label) / len(pairs)) * (machine.count(label) / len(pairs)) for label in labels
    )
    if expected >= 1.0:
        return {"status": "not_run", "reason": "one label dominates; kappa is undefined"}
    return {
        "status": "measured",
        "pairs": len(pairs),
        "observed_agreement": round(observed, 3),
        "cohens_kappa": round((observed - expected) / (1 - expected), 3),
    }


__all__ = ["agreement", "available", "judge_transcript", "score_run", "json"]
