"""Narrative layer: patterns, problems, actions — with a numeric verifier.

The model only ever sees aggregates (plus a few sampled summaries). Every number in its
prose must appear in those aggregates; if not, we regenerate once, then strip the
offending sentence. If the provider is down the report still ships, with a clearly
labelled "AI narrative unavailable" note and the numbers intact.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.agent.guardrails import verify_numbers
from app.agent.llm import LLMClient, LLMUnavailable, StructuredOutputError

log = logging.getLogger(__name__)

NARRATIVE_SCHEMA = """{
  "key_patterns": ["3 short observations, each citing a number"],
  "problems": ["3 problems, each citing a number"],
  "recommended_actions": [{"action": "...", "metric": "the number it moves", "expected_impact": "..."}],
  "leads_needing_attention": ["lead ids or names copied from the input only"],
  "experiments": ["2 experiments to run next week"]
}"""


def _aggregates_for_prompt(aggregates: dict[str, Any]) -> str:
    slim = {
        key: aggregates[key]
        for key in (
            "funnel",
            "conversion_rates_pct",
            "volume",
            "response_time",
            "by_source",
            "by_city",
            "by_channel",
            "product_demand",
            "objections",
            "loss_reasons",
            "followups",
            "escalations",
            "opt_outs",
            "ai_ops",
            "sample_sizes",
        )
        if key in aggregates
    }
    return json.dumps(slim, indent=1, default=str)


def _template_narrative(aggregates: dict[str, Any], note: str | None = None) -> dict[str, Any]:
    funnel = aggregates["funnel"]
    rates = aggregates["conversion_rates_pct"]
    objections = aggregates.get("objections") or []
    top_objection = objections[0] if objections else None
    loss_reasons = aggregates.get("loss_reasons") or []
    top_loss = loss_reasons[0] if loss_reasons else None
    followups = aggregates.get("followups", {})
    ai_ops = aggregates.get("ai_ops", {})
    return {
        "key_patterns": [
            f"{funnel['ingested']} leads ingested; {funnel['test_ride_booked']} test rides booked "
            f"({rates['lead_to_test_ride']}% lead-to-test-ride).",
            f"Median first response {aggregates['response_time']['p50_seconds']} seconds across "
            f"{aggregates['response_time']['samples']} replies.",
            (
                f"Top objection: {top_objection['category']} ({top_objection['count']} conversations)."
                if top_objection
                else "No objections recorded yet."
            ),
        ],
        "problems": [
            f"{followups.get('sent', 0)} follow-ups sent and {followups.get('replied_after_followup', 0)} replies, "
            f"a {followups.get('reply_rate_pct', 0)}% reply rate.",
            (
                f"{top_loss['count']} lost leads cite '{top_loss['reason']}'."
                if top_loss
                else "Loss reasons are not being recorded — the biggest analytical gap right now."
            ),
            f"{ai_ops.get('hallucination_flags', 0)} guardrail flags and {ai_ops.get('tool_errors', 0)} tool errors "
            f"need review.",
        ],
        "recommended_actions": [
            {
                "action": (
                    f"Build an objection play for '{top_objection['category']}' in the KB."
                    if top_objection
                    else "Seed more leads to get a usable sample."
                ),
                "metric": (
                    f"{top_objection['count']} conversations" if top_objection else "sample size"
                ),
                "expected_impact": "Fewer repeat objections, faster qualification.",
            },
            {
                "action": "Tighten the follow-up cadence for leads that replied but did not book.",
                "metric": f"{followups.get('reply_rate_pct', 0)}% follow-up reply rate",
                "expected_impact": "More test rides from the same lead volume.",
            },
            {
                "action": "Review every guardrail flag and add the failing case to the eval set.",
                "metric": f"{ai_ops.get('hallucination_flags', 0)} flags",
                "expected_impact": "Lower hallucination rate next run.",
            },
        ],
        "leads_needing_attention": aggregates.get("leads_needing_attention", []),
        "experiments": [
            "Offer two specific slots in the first booking prompt and compare booking rate.",
            "Test Hinglish-first replies against English-first for the same segment.",
        ],
        "narrative_note": note,
        "source": "template",
    }


def _strip_unverified(text: str, aggregates: dict[str, Any]) -> tuple[str, list[str]]:
    """Remove sentences whose numbers cannot be traced to the aggregates."""
    removed: list[str] = []
    sentences = re.split(r"(?<=[.!?])\s+", text)
    kept = []
    for sentence in sentences:
        violations = verify_numbers(sentence, [aggregates])
        if violations:
            removed.append(sentence)
        else:
            kept.append(sentence)
    return " ".join(kept).strip(), removed


def generate(
    aggregates: dict[str, Any], *, summaries: list[str] | None = None, use_llm: bool = True
) -> dict[str, Any]:
    if not use_llm:
        return _template_narrative(aggregates)

    client = LLMClient(trace_id="report")
    prompt = (
        "You are the analyst for an EV scooter sales team in India. Using ONLY the JSON "
        "aggregates below, write 3 key patterns, 3 problems, 3 recommended actions (each tied "
        "to a metric and an expected impact), leads needing attention (only ids present in the "
        "input), and 2 experiments. Cite numbers exactly as given; never invent one. If the "
        "sample is small, say so.\n\n"
        f"Aggregates:\n{_aggregates_for_prompt(aggregates)}\n\n"
        f"Sampled call summaries (for colour only, do not invent numbers from them):\n"
        + "\n".join(f"- {s}" for s in (summaries or [])[:5])
    )
    messages = [
        {
            "role": "system",
            "content": "Return JSON only, matching the schema. Be specific and concise.",
        },
        {"role": "user", "content": prompt},
    ]

    for attempt in range(2):
        try:
            raw = client.complete_json(
                (
                    messages
                    if attempt == 0
                    else messages + [{"role": "system", "content": NARRATIVE_SCHEMA}]
                ),
                purpose="report",
                schema_hint=NARRATIVE_SCHEMA,
                max_tokens=1200,
            )
        except (LLMUnavailable, StructuredOutputError) as exc:
            log.warning("report_narrative_unavailable", extra={"extra_fields": {"error": str(exc)}})
            return _template_narrative(aggregates, note="AI narrative unavailable — numbers only.")

        narrative = _normalise(raw, aggregates)
        if not narrative["key_patterns"] and not narrative["problems"]:
            return _template_narrative(
                aggregates,
                note="AI narrative unavailable (model returned no usable narrative) — "
                "numbers and deterministic summary only.",
            )
        violations = verify_numbers(json.dumps(narrative, default=str), [aggregates])
        if not violations:
            narrative["narrative_note"] = None
            narrative["source"] = "llm"
            return narrative

        log.info(
            "report_narrative_unverified",
            extra={
                "extra_fields": {"claims": [v.claim for v in violations][:5], "attempt": attempt}
            },
        )
        if attempt == 0:
            messages = messages + [
                {
                    "role": "system",
                    "content": "Your previous answer contained unsupported numbers: "
                    + "; ".join(v.claim for v in violations)
                    + ". Rewrite using only numbers present in the aggregates.",
                }
            ]

    # Still bad: keep the structure, strip unverifiable sentences.
    cleaned = _template_narrative(aggregates)
    for field in ("key_patterns", "problems"):
        cleaned[field], removed = _strip_unverified(
            " ".join(narrative.get(field) or []), aggregates
        )
        cleaned[field] = [cleaned[field]] if cleaned[field] else []
    cleaned["narrative_note"] = (
        "Some narrative sentences were removed because they cited unsupported numbers."
    )
    cleaned["source"] = "llm_stripped"
    return cleaned


def _normalise(raw: dict[str, Any], aggregates: dict[str, Any]) -> dict[str, Any]:
    def as_list(value: Any) -> list[str]:
        if isinstance(value, list):
            return [str(item) for item in value][:5]
        if value:
            return [str(value)]
        return []

    actions = raw.get("recommended_actions") or []
    normalised_actions = []
    for item in actions[:3]:
        if isinstance(item, dict):
            normalised_actions.append(
                {
                    "action": str(item.get("action", ""))[:300],
                    "metric": str(item.get("metric", ""))[:200],
                    "expected_impact": str(item.get("expected_impact", ""))[:300],
                }
            )
        elif item:
            normalised_actions.append(
                {"action": str(item)[:300], "metric": "", "expected_impact": ""}
            )

    return {
        "key_patterns": as_list(raw.get("key_patterns"))[:3],
        "problems": as_list(raw.get("problems"))[:3],
        "recommended_actions": normalised_actions[:3],
        "leads_needing_attention": as_list(raw.get("leads_needing_attention"))[:5],
        "experiments": as_list(raw.get("experiments"))[:2],
    }
