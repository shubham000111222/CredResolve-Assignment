"""Before/after comparison for an eval run.

The improvement loop the brief asks for is: run → read the failures → change one thing →
run again → **show the delta**, including the cases that got worse. This tool diffs two
result files and writes `docs/results/eval_before_after.md`.

    python -m eval.compare \
        --before docs/results/retrieval_eval_before.json \
        --after  docs/results/retrieval_eval.json

The "before" file is a committed artefact from the previous run, not a re-run of old code —
so the comparison is honest about what actually changed in the output.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

OUT = Path("docs/results/eval_before_after.md")


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _per_case(payload: dict) -> dict[str, dict]:
    return {row.get("question") or row.get("id"): row for row in payload.get("results", [])}


def compare_retrieval(before: dict, after: dict) -> dict:
    old, new = _per_case(before), _per_case(after)
    fixed, broke, unchanged_miss = [], [], []
    for question, row in new.items():
        was = old.get(question)
        if was is None:
            continue
        if not was.get("top1") and row.get("top1"):
            fixed.append(question)
        elif was.get("top1") and not row.get("top1"):
            broke.append(question)
        elif not row.get("top1"):
            unchanged_miss.append(question)
    return {
        "kind": "retrieval",
        "before": {
            "top1": before.get("top1_accuracy"),
            "top3": before.get("top3_accuracy"),
        },
        "after": {"top1": after.get("top1_accuracy"), "top3": after.get("top3_accuracy")},
        "fixed": fixed,
        "broke": broke,
        "still_missing": unchanged_miss,
    }


def _delta(before: float | None, after: float | None) -> str:
    if before is None or after is None:
        return "—"
    change = round(after - before, 1)
    return f"{'+' if change >= 0 else ''}{change} pp"


def render(result: dict, change_note: str) -> str:
    lines = [
        "# Evaluation: before and after",
        "",
        f"**Change under test.** {change_note}",
        "",
        "| Metric | Before | After | Δ |",
        "|---|---:|---:|---:|",
        f"| Top-1 accuracy | {result['before']['top1']}% | {result['after']['top1']}% | "
        f"{_delta(result['before']['top1'], result['after']['top1'])} |",
        f"| Top-3 accuracy | {result['before']['top3']}% | {result['after']['top3']}% | "
        f"{_delta(result['before']['top3'], result['after']['top3'])} |",
        "",
        f"## Fixed ({len(result['fixed'])})",
        "",
    ]
    lines += [f"- {question}" for question in result["fixed"]] or ["None."]
    lines += ["", f"## Regressed ({len(result['broke'])})", ""]
    lines += [f"- {question}" for question in result["broke"]] or [
        "None — the change did not cost a single case."
    ]
    lines += ["", f"## Still missing ({len(result['still_missing'])})", ""]
    lines += [f"- {question}" for question in result["still_missing"]] or ["None."]
    lines += [
        "",
        "Cases that were already right and stayed right are not listed; the counts above are "
        "the whole story.",
        "",
        "Reproduce: `python -m eval.compare --before <old.json> --after <new.json>`.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare two eval result files")
    parser.add_argument("--before", required=True, type=Path)
    parser.add_argument("--after", required=True, type=Path)
    parser.add_argument(
        "--note",
        default=(
            "query expansion in `app/rag/retriever.py`: domain synonyms are appended to the "
            "query before hybrid scoring (deterministic, inspectable, no learned rewriter)."
        ),
    )
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)

    result = compare_retrieval(_load(args.before), _load(args.after))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render(result, args.note), encoding="utf-8")
    print(
        f"top-1 {result['before']['top1']}% -> {result['after']['top1']}% · "
        f"fixed {len(result['fixed'])} · regressed {len(result['broke'])} · wrote {args.out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
