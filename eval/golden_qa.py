"""Golden product QA: 50 questions whose answers are facts, not opinions.

Two different questions are measured, because they fail for different reasons:

* **answer accuracy** - does the reply contain the verified figure? This is model quality.
  On the offline mock it is expected to be partial, and the misses are listed.
* **grounding** - did the verifier stay quiet (no invented number in the reply)? This is
  pipeline quality, and it must hold on any provider.

    python -m eval.golden_qa            # writes docs/results/golden_qa.{json,md}
"""

from __future__ import annotations

import json
import os
import tempfile
from collections import Counter
from pathlib import Path

CASES = Path("eval/golden_qa.jsonl")
RESULTS = Path("docs/results")


def load_cases() -> list[dict]:
    return [json.loads(line) for line in CASES.read_text(encoding="utf-8").splitlines() if line]


def _fresh_database() -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="aria-golden-")) / "golden.db"
    os.environ["DATABASE_URL"] = f"sqlite:///{tmp}"
    return tmp


def _lead(db, index: int):
    from app.db.models import Lead

    lead = Lead(
        name=f"Golden {index}",
        phone_e164=f"+9198777{index:05d}",
        email=f"golden{index}@example.com",
        city="Bengaluru",
        source="website",
        status="engaged",
        stage="new",
        consent_whatsapp=True,
        consent_email=True,
        consent_source="eval",
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return lead


def run() -> dict:
    from app.agent.orchestrator import SalesAgent
    from app.db.session import SessionLocal, create_all, reset_engine
    from app.rag.indexer import reindex
    from app.settings import get_settings, settings

    _fresh_database()
    get_settings.cache_clear()
    reset_engine()
    create_all()
    with SessionLocal() as db:
        reindex(db)

    agent = SalesAgent()
    rows: list[dict] = []
    for index, case in enumerate(load_cases()):
        db = SessionLocal()
        try:
            lead = _lead(db, index)
            turn = agent.handle_message(db, lead, case["question"], channel="web_chat")
        finally:
            db.close()

        reply = (turn.reply or "").lower()
        answered = any(str(needle).lower() in reply for needle in case["expect_any"])
        violations = (turn.guardrail or {}).get("violations") or []
        rows.append(
            {
                **case,
                "reply": turn.reply,
                "tools": [call.get("name") for call in turn.tool_calls],
                "answered": answered,
                "numeric_violations": len(violations),
                "blocked": bool(turn.blocked),
            }
        )

    by_kind: Counter[str] = Counter()
    kind_hits: Counter[str] = Counter()
    for row in rows:
        by_kind[row["kind"]] += 1
        kind_hits[row["kind"]] += int(row["answered"])

    return {
        "cases": len(rows),
        "answered": sum(1 for row in rows if row["answered"]),
        "answer_accuracy_pct": round(
            100 * sum(1 for row in rows if row["answered"]) / len(rows), 1
        ),
        "grounded": sum(1 for row in rows if not row["numeric_violations"]),
        "grounding_rate_pct": round(
            100 * sum(1 for row in rows if not row["numeric_violations"]) / len(rows), 1
        ),
        "by_kind": {
            kind: {
                "cases": by_kind[kind],
                "answered": kind_hits[kind],
                "pct": round(100 * kind_hits[kind] / by_kind[kind], 1),
            }
            for kind in sorted(by_kind)
        },
        "provider": "live" if settings().has_real_llm else "offline-mock",
        "rows": rows,
    }


def _markdown(payload: dict) -> str:
    lines = [
        "# Golden product QA",
        "",
        f"_{payload['cases']} questions generated from `data/catalog.json` + KB facts · "
        f"provider: {payload['provider']}_",
        "",
        f"**Answer accuracy {payload['answer_accuracy_pct']}%** "
        f"({payload['answered']}/{payload['cases']}) · "
        f"**grounding {payload['grounding_rate_pct']}%** "
        f"({payload['grounded']}/{payload['cases']} replies with no invented number)",
        "",
        "Accuracy is model quality; grounding is pipeline quality. On the offline mock the "
        "first is expected to be partial — the mock is a dictionary of scripts, not a model — "
        "while the second must hold on any provider.",
        "",
        "| Kind | Cases | Answered | % |",
        "|---|---:|---:|---:|",
    ]
    for kind, stats in payload["by_kind"].items():
        lines.append(f"| {kind} | {stats['cases']} | {stats['answered']} | {stats['pct']}% |")

    misses = [row for row in payload["rows"] if not row["answered"]]
    lines += ["", f"## Misses ({len(misses)})", ""]
    if misses:
        lines += ["| Question | Expected | Source |", "|---|---|---|"]
        lines += [
            f"| {row['question']} | {', '.join(map(str, row['expect_any']))} | {row['source']} |"
            for row in misses
        ]
    else:
        lines.append("None.")
    lines += ["", "Reproduce with `python -m eval.golden_qa`.", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    import argparse

    from app.observability import configure_logging

    parser = argparse.ArgumentParser(description="Golden product QA")
    parser.add_argument(
        "--gate-grounding",
        action="store_true",
        help="fail the process if any reply contains an unverifiable number (CI gate)",
    )
    args = parser.parse_args(argv)

    configure_logging("ERROR")
    payload = run()
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "golden_qa.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (RESULTS / "golden_qa.md").write_text(_markdown(payload), encoding="utf-8")
    print(
        f"answer accuracy {payload['answer_accuracy_pct']}% · "
        f"grounding {payload['grounding_rate_pct']}% · wrote {RESULTS}/golden_qa.md"
    )
    # Accuracy depends on the provider, so it is reported, not gated. Grounding is the
    # pipeline's own promise and must be absolute on any provider.
    if args.gate_grounding and payload["grounding_rate_pct"] < 100.0:
        print("GATE FAILED: a reply contained a number the verifier could not trace")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
