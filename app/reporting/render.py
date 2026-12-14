"""Render the report to HTML and Markdown from the same data.

Two formats because they have different jobs: HTML for the email/dashboard, Markdown
for the repo and for diffing in code review.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.settings import business

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"
_env = Environment(
    loader=FileSystemLoader(TEMPLATE_DIR),
    autoescape=select_autoescape(["html", "xml"]),
    trim_blocks=True,
    lstrip_blocks=True,
)

STAGE_LABELS = {
    "ingested": "Ingested",
    "contacted": "Contacted",
    "engaged": "Engaged",
    "qualified": "Qualified",
    "test_ride_booked": "Test ride booked",
    "booking_paid": "Booking paid",
}


def render_html(aggregates: dict[str, Any], narrative: dict[str, Any]) -> str:
    funnel = aggregates["funnel"]
    top = funnel["ingested"] or 1
    template = _env.get_template("report.html.j2")
    return template.render(
        a=aggregates,
        narrative=narrative,
        funnel_rows=[(STAGE_LABELS[k], v) for k, v in funnel.items()],
        stage_pcts={k: round(100 * v / top, 1) for k, v in funnel.items()},
        report_date=aggregates["period"]["today"],
        generated_at=aggregates["generated_at"][:16].replace("T", " "),
        data_confidence=aggregates["data_confidence"],
        brand=business()["brand"]["name"],
    )


def render_markdown(aggregates: dict[str, Any], narrative: dict[str, Any]) -> str:
    a = aggregates
    lines = [
        f"# Daily report — {a['period']['today']}",
        "",
        f"_{business()['brand']['name']} · generated {a['generated_at'][:16].replace('T', ' ')} · "
        f"{a['data_confidence']}_",
        "",
    ]
    if narrative.get("narrative_note"):
        lines += [f"> {narrative['narrative_note']}", ""]

    lines += ["## Key patterns", ""]
    lines += [f"- {item}" for item in narrative.get("key_patterns", [])] or ["- None recorded"]
    lines += ["", "## Problems", ""]
    lines += [f"- {item}" for item in narrative.get("problems", [])] or ["- None recorded"]
    lines += ["", "## Recommended actions", ""]
    for action in narrative.get("recommended_actions", []):
        lines.append(
            f"- **{action.get('action', '')}** — metric: {action.get('metric', '')}; "
            f"expected impact: {action.get('expected_impact', '')}"
        )

    lines += [
        "",
        "## Funnel",
        "",
        "| Stage | Count | % of leads |",
        "|---|---:|---:|",
    ]
    top = a["funnel"]["ingested"] or 1
    for stage, count in a["funnel"].items():
        lines.append(f"| {STAGE_LABELS[stage]} | {count} | {round(100 * count / top, 1)}% |")

    lines += [
        "",
        "## Objections",
        "",
        "| Category | Conversations | Unhandled |",
        "|---|---:|---:|",
    ]
    for row in a["objections"] or []:
        lines.append(f"| {row['category']} | {row['count']} | {row['unhandled']} |")
    if not a["objections"]:
        lines.append("| _none_ | 0 | 0 |")

    lines += ["", "## Lost sales and reasons", "", "| Reason | Leads |", "|---|---:|"]
    for row in a["loss_reasons"] or []:
        lines.append(f"| {row['reason']} | {row['count']} |")

    lines += ["", "## AI operations", "", "| Metric | Value |", "|---|---:|"]
    for key in (
        "llm_calls",
        "latency_p50_ms",
        "latency_p95_ms",
        "error_rate_pct",
        "fallback_rate_pct",
        "cost_inr_total",
        "cost_per_conversation_inr",
        "hallucination_flags",
        "tool_errors",
    ):
        lines.append(f"| {key} | {a['ai_ops'][key]} |")

    lines += [
        "",
        "## Follow-ups and escalations",
        "",
        f"- Follow-ups sent: {a['followups']['sent']}",
        f"- Replied after follow-up: {a['followups']['replied_after_followup']} "
        f"({a['followups']['reply_rate_pct']}%)",
        f"- Open escalations: {a['escalations']['open']}",
        f"- Opt-outs: {a['opt_outs']}",
        "",
    ]
    if narrative.get("leads_needing_attention"):
        lines += ["## Leads needing human attention", ""]
        lines += [f"- {item}" for item in narrative["leads_needing_attention"]]
        lines += [""]
    if narrative.get("experiments"):
        lines += ["## Experiments to try", ""]
        lines += [f"- {item}" for item in narrative["experiments"]]
        lines += [""]
    lines += [
        "---",
        f"_Narrative source: {narrative.get('source')}. Synthetic data; prices are an illustrative "
        "snapshot, not live pricing._",
    ]
    return "\n".join(lines)
