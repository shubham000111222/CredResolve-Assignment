"""Mine the operations tables for conversations that look like failures.

The point of an eval set is that it grows from what actually went wrong. This scans real
rows — hallucination flags, escalations, blocked replies, turns where the agent spoke
without calling a tool — and emits them as candidate cases in the same shape the scenario
harness uses, so a human can promote the good ones into `eval/scenarios.py`.

    python -m eval.mine_failures            # writes docs/results/mined_failures.json
    python -m eval.mine_failures --limit 5  # fewer, for a quick look

Nothing is auto-promoted: a mined case that nobody reads is a test of nothing.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

OUT = Path("docs/results/mined_failures.json")

# What makes a turn worth turning into a test. Each rule is a signal, not a verdict.
REASONS = {
    "hallucination": "the verifier blocked or regenerated a claim",
    "escalation": "a human had to take over",
    "blocked": "the reply was withheld (opt-out or do-not-contact)",
    "no_tool_answer": "a product question answered without touching the catalogue",
}


def _turns(db, limit: int = 200):
    from sqlalchemy import select

    from app.db.models import Message

    rows = db.execute(
        select(Message)
        .where(Message.direction == "inbound")
        .order_by(Message.id.desc())
        .limit(limit)
    ).scalars()
    return list(rows)


def _reply_after(db, message):
    from sqlalchemy import select

    from app.db.models import Message

    return db.execute(
        select(Message)
        .where(
            Message.conversation_id == message.conversation_id,
            Message.id > message.id,
            Message.direction == "outbound",
        )
        .order_by(Message.id)
        .limit(1)
    ).scalar_one_or_none()


def _signal(db, message, reply) -> list[str]:
    from sqlalchemy import select

    from app.db.models import Escalation, HallucinationFlag, ToolCall

    signals: list[str] = []
    flags = db.execute(
        select(HallucinationFlag).where(HallucinationFlag.trace_id == message.trace_id)
    ).scalars()
    if any(True for _ in flags):
        signals.append("hallucination")
    escalations = db.execute(
        select(Escalation).where(Escalation.lead_id == message.lead_id)
    ).scalars()
    if any(True for _ in escalations):
        signals.append("escalation")
    if reply is None:
        signals.append("blocked")
    else:
        tools = db.execute(select(ToolCall).where(ToolCall.trace_id == message.trace_id)).scalars()
        tool_names = {row.name for row in tools}
        asked_product = any(
            word in (message.text or "").lower()
            for word in ("price", "range", "cost", "emi", "km", "battery")
        )
        if asked_product and not (tool_names & {"get_product", "estimate_emi", "search_kb"}):
            signals.append("no_tool_answer")
    return signals


def mine(db, limit: int = 200) -> dict:
    candidates: list[dict] = []
    for message in _turns(db, limit):
        reply = _reply_after(db, message)
        signals = _signal(db, message, reply)
        if not signals:
            continue
        candidates.append(
            {
                "lead_id": message.lead_id,
                "conversation_id": message.conversation_id,
                "trace_id": message.trace_id,
                "customer_said": message.text,
                "agent_said": reply.text if reply else None,
                "signals": signals,
                "reasons": [REASONS[signal] for signal in signals],
                "suggested_scenario": {
                    "key": f"mined-{message.id}",
                    "turns": [message.text],
                    "checks": ["reply is grounded and compliant"],
                },
            }
        )
    return {"scanned": limit, "candidates": candidates, "count": len(candidates)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mine failing conversations into eval cases")
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)

    from app.db.session import SessionLocal
    from app.observability import configure_logging

    configure_logging("ERROR")
    with SessionLocal() as db:
        payload = mine(db, limit=args.limit)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    by_signal: dict[str, int] = {}
    for candidate in payload["candidates"]:
        for signal in candidate["signals"]:
            by_signal[signal] = by_signal.get(signal, 0) + 1
    print(
        f"scanned {payload['scanned']} inbound turns · {payload['count']} candidates · {by_signal}"
    )
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
