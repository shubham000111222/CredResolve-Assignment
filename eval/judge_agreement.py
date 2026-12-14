"""Judge–human agreement, computed from `eval/human_labels.csv`.

The judge is only worth trusting if a person agrees with it on the same transcripts. This
reads the 20 sampled turns, and once both score columns are filled, reports Cohen's kappa.

Until a human fills the `human_score_1_5` column the run is `not_run` — deliberately, and
visibly. A judge grading itself, or an assistant filling in plausible-looking numbers, would
make the calibration claim worse than having none.

    python -m eval.judge_agreement           # -> docs/results/judge_agreement.md
    python -m eval.judge_agreement --judge   # also ask the judge to score any unlabelled rows
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

LABELS = Path("eval/human_labels.csv")
OUT = Path("docs/results/judge_agreement.md")


def load_rows(path: Path = LABELS) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _score(value: str) -> int | None:
    try:
        parsed = int(float(str(value).strip()))
    except (TypeError, ValueError):
        return None
    return parsed if 1 <= parsed <= 5 else None


def labelled_pairs(rows: list[dict[str, str]]) -> list[tuple[int, int]]:
    pairs: list[tuple[int, int]] = []
    for row in rows:
        human = _score(row.get("human_score_1_5", ""))
        machine = _score(row.get("judge_score_1_5", ""))
        if human is not None and machine is not None:
            pairs.append((human, machine))
    return pairs


def grade_with_judge(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Fill the judge column for rows that have a human score but no judge score."""
    from eval.judge import available, judge_transcript

    if not available():
        return rows
    for row in rows:
        if _score(row.get("judge_score_1_5", "")) is not None:
            continue
        transcript = [
            {"role": "customer", "text": row.get("customer_said", "")},
            {"role": "agent", "text": row.get("agent_said", "")},
        ]
        result = judge_transcript("", transcript, rubric_name="conversation_quality")
        if result.get("status") == "graded":
            row["judge_score_1_5"] = str(result["score"])
    return rows


def build_report(rows: list[dict[str, str]]) -> dict:
    from eval.judge import agreement

    pairs = labelled_pairs(rows)
    humans = sum(1 for row in rows if _score(row.get("human_score_1_5", "")) is not None)
    judges = sum(1 for row in rows if _score(row.get("judge_score_1_5", "")) is not None)
    return {
        "sampled": len(rows),
        "human_labelled": humans,
        "judge_scored": judges,
        "pairs": len(pairs),
        "agreement": agreement(pairs),
    }


def _markdown(report: dict) -> str:
    lines = [
        "# Judge–human agreement",
        "",
        f"Sampled turns: **{report['sampled']}** · human-labelled: **{report['human_labelled']}** · "
        f"judge-scored: **{report['judge_scored']}** · comparable pairs: **{report['pairs']}**",
        "",
    ]
    result = report["agreement"]
    if result.get("status") != "measured":
        lines += [
            f"**Not yet run.** {result.get('reason')}.",
            "",
            "The sample lives in `eval/human_labels.csv`; the `human_score_1_5` column is blank "
            "because scoring transcripts is a human judgement, not something this repository "
            "can generate for itself. Fill it in and re-run `python -m eval.judge_agreement`.",
        ]
    else:
        lines += [
            "| Metric | Value |",
            "|---|---:|",
            f"| Pairs | {result['pairs']} |",
            f"| Observed agreement | {result['observed_agreement']} |",
            f"| Cohen's kappa | {result['cohens_kappa']} |",
            "",
            'Kappa rather than raw agreement: a judge that says "4" to everything would '
            "otherwise look decent on a friendly sample.",
        ]
    lines += ["", "Reproduce with `python -m eval.judge_agreement`.", ""]
    return "\n".join(lines)


def _write_rows(rows: list[dict[str, str]], path: Path = LABELS) -> None:
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Judge vs human agreement")
    parser.add_argument("--judge", action="store_true", help="score unlabelled rows with the judge")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)

    from app.observability import configure_logging

    configure_logging("ERROR")
    rows = load_rows()
    if args.judge:
        rows = grade_with_judge(rows)
        _write_rows(rows)
    report = build_report(rows)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(_markdown(report), encoding="utf-8")
    status = report["agreement"].get("status")
    print(f"{report['pairs']} comparable pairs · status {status} · wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
