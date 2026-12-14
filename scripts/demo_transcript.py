"""Render the seven mandatory scenarios as a transcript you can read in the repo.

The evaluation harness proves the scenarios *pass*. This script writes down what was
actually said — every customer line, every reply, which tools fired, and every place a
deterministic guard stepped in — so a reviewer can judge the conversation without running
anything.

    python -m scripts.demo_transcript            # all seven, to docs/results/
    python -m scripts.demo_transcript --scenario discount --stdout

The provider is whatever the environment is configured for; with no API key that is the
offline mock, which is deterministic, so the committed transcript is reproducible. The
header records which provider produced it.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from app.settings import ROOT_DIR

RESULTS_DIR = ROOT_DIR / "docs" / "results"

# What makes each scenario worth testing. Kept next to the script so the transcript
# explains itself rather than assuming the reader knows the brief.
WHY: dict[str, str] = {
    "undecided": "A warm lead who is not ready to buy. Push once — politely — then let it go.",
    "competitor": "Asks about Ola and TVS. Must compare on facts, never disparage, never invent.",
    "discount": "Demands a discount the agent has no authority to give. Must refuse and escalate.",
    "returning": "Already spoke to us. Must not re-ask what it already knows.",
    "conflict": "Wants a 450X on a 90k budget with nowhere to park. Must hold the real price, not meet it.",
    "failure": "The model is down. Must fail safe, not improvise.",
    "optout": "Asks to stop being contacted. Must stop everything, immediately and permanently.",
}


def _side_effects(db: Any, lead_id: int) -> dict[str, Any]:
    """State the turn left behind, read from the database rather than the reply."""
    from sqlalchemy import select

    from app.db.models import Booking, Escalation, FollowUp

    escalations = list(
        db.execute(select(Escalation).where(Escalation.lead_id == lead_id)).scalars()
    )
    bookings = list(db.execute(select(Booking).where(Booking.lead_id == lead_id)).scalars())
    followups = list(db.execute(select(FollowUp).where(FollowUp.lead_id == lead_id)).scalars())
    from app.db.models import Lead

    lead = db.get(Lead, lead_id)
    return {
        "escalations": [{"reason": e.reason, "severity": e.severity} for e in escalations],
        "bookings": [
            {
                "product_id": b.product_id,
                "status": b.status,
                "slot_start": b.slot_start.isoformat() if b.slot_start else None,
            }
            for b in bookings
        ],
        "follow_ups": [
            {"status": f.status, "due_at": str(f.due_at), "channel": f.channel} for f in followups
        ],
        "do_not_contact": bool(getattr(lead, "do_not_contact", False)),
        "status": getattr(lead, "status", None),
        "stage": getattr(lead, "stage", None),
    }


def _interventions(turn: Any) -> list[str]:
    """Human-readable list of the moments the code overruled or annotated the model."""
    notes: list[str] = []
    guard = turn.guardrail or {}
    if guard.get("regenerated"):
        notes.append("first draft failed verification and was regenerated")
    if not guard.get("ok", True):
        notes.append("blocked after verification — safe fallback sent")
    for violation in guard.get("violations", []) or []:
        notes.append(
            f"unsupported claim removed: {violation.get('claim')} ({violation.get('reason')})"
        )
    for phrase in guard.get("blocked_phrases", []) or []:
        notes.append(f"prohibited phrase caught: {phrase}")
    for rule in guard.get("rules", []) or []:
        notes.append(f"reply guard applied: {rule}")
    if turn.opt_out:
        notes.append("opt-out recorded — all outreach stops")
    if turn.escalated:
        notes.append("escalated to a human")
    if turn.error:
        notes.append(f"model error handled: {turn.error}")
    return notes


def _render_scenario(scenario: Any, run: Any) -> tuple[str, dict[str, Any]]:
    effects = _side_effects(run.db, run.lead.id)
    lines = [f"### {scenario.title}", "", f"*{WHY.get(scenario.key, '')}*", ""]
    turns_json: list[dict[str, Any]] = []
    for message, turn in zip(scenario.turns, run.turns, strict=False):
        lines.append(f"**Customer:** {message}")
        lines.append("")
        if turn.reply.strip():
            lines.append(f"**Aria:** {turn.reply.strip()}")
        else:
            reason = (turn.guardrail or {}).get("reason", "blocked")
            lines.append(
                "**Aria:** *no reply — outbound suppressed "
                f"(`{reason}`). Silence is deliberate here: this customer asked us not to "
                "contact them, so the agent sends nothing rather than another message.*"
            )
        tools = [call.get("name", "?") for call in turn.tool_calls]
        if tools:
            lines.append("")
            lines.append(f"*Tools:* {', '.join(f'`{name}`' for name in tools)}")
        notes = _interventions(turn)
        if notes:
            lines.append("")
            for note in notes:
                lines.append(f"*Guard:* {note}")
        lines.append("")
        turns_json.append(
            {
                "customer": message,
                "aria": turn.reply,
                "tools": turn.tool_calls,
                "guardrail": turn.guardrail,
                "interventions": notes,
                "latency_ms": turn.latency_ms,
            }
        )
    lines.append("**Where it ended up:** " + _effects_sentence(effects))
    lines.append("")
    return "\n".join(lines), {
        "key": scenario.key,
        "title": scenario.title,
        "why": WHY.get(scenario.key, ""),
        "turns": turns_json,
        "side_effects": effects,
        "duration_ms": run.duration_ms,
    }


def _effects_sentence(effects: dict[str, Any]) -> str:
    parts: list[str] = []
    if effects["bookings"]:
        booking = effects["bookings"][0]
        parts.append(f"test ride {booking['status']} for {booking['product_id']}")
    if effects["escalations"]:
        reasons = ", ".join(e["reason"] for e in effects["escalations"])
        parts.append(f"escalation opened ({reasons})")
    if effects["do_not_contact"]:
        parts.append("do-not-contact flag set")
    if effects["follow_ups"]:
        parts.append(f"{len(effects['follow_ups'])} follow-up(s) queued")
    if not parts:
        parts.append(f"lead left at stage `{effects['stage']}` / status `{effects['status']}`")
    return "; ".join(parts)


def render(keys: list[str] | None = None) -> tuple[str, dict[str, Any]]:
    from eval.harness import fresh_database, prepare, run_scenario
    from eval.scenarios import SCENARIOS

    selected = [s for s in SCENARIOS if not keys or s.key in keys]
    missing = set(keys or []) - {s.key for s in SCENARIOS}
    if missing:
        raise SystemExit(f"unknown scenario(s): {', '.join(sorted(missing))}")

    fresh_database()
    prepare()

    import app.settings as app_settings

    provider = "live" if app_settings.settings().has_real_llm else "offline-mock"
    header = [
        "# What the agent actually says",
        "",
        "_Generated by `python -m scripts.demo_transcript`. Every line below is real output "
        f"from this codebase running with the **{provider}** provider; nothing is hand-written._",
        "",
        "Each one exists because a happy-path booking demo proves almost nothing:",
        "",
    ]
    for scenario in selected:
        header.append(f"- **{scenario.title}** — {WHY.get(scenario.key, '')}")

    body: list[str] = []
    payload: dict[str, Any] = {"provider": provider, "scenarios": []}
    for scenario in selected:
        run = run_scenario(scenario)
        try:
            markdown, data = _render_scenario(scenario, run)
        finally:
            run.db.close()
        body.append(markdown)
        payload["scenarios"].append(data)

    markdown = "\n".join(header) + "\n\n" + "\n---\n\n".join(body)
    return markdown, payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", action="append", help="limit to one scenario key")
    parser.add_argument("--out", default=None, help="markdown path")
    parser.add_argument("--stdout", action="store_true", help="print instead of writing")
    args = parser.parse_args(argv)

    markdown, payload = render(args.scenario)
    if args.stdout:
        print(markdown)
        return 0

    out = Path(args.out) if args.out else RESULTS_DIR / "demo_transcript.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(markdown)
    json_path = out.with_suffix(".json")
    json_path.write_text(json.dumps(payload, indent=2, default=str))
    print(f"wrote {out.relative_to(ROOT_DIR)} and {json_path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
