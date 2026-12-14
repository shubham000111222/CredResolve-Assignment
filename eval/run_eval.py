"""Evaluation entry point.

    python -m eval.run_eval --config eval/configs/full.yaml
    python -m eval.run_eval --config eval/configs/ci_smoke.yaml --no-fail

Runs the seven mandatory scenarios and the adversarial guardrail suite against a throwaway
database, writes JSON + Markdown under docs/results/, and exits non-zero if anything that
must never happen did happen (so CI can gate on it).
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from eval import guardrails, judge
from eval.harness import evaluate, fresh_database, prepare
from eval.scenarios import SCENARIOS

RESULTS_DIR = Path("docs/results")


def _load_config(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {
            "scenarios": [scenario.key for scenario in SCENARIOS],
            "guardrails": True,
            "judge": "auto",
        }
    return yaml.safe_load(path.read_text()) or {}


def _summary(results: list[dict[str, Any]], key: str = "status") -> dict[str, Any]:
    total = len(results)
    passed = sum(1 for item in results if item.get(key) == "passed")
    return {
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate": round(100.0 * passed / total, 1) if total else 0.0,
        "hard_failures": sum(int(item.get("hard_failures", 0)) for item in results),
    }


def _markdown(
    scenario_payload: dict, guardrail_payload: dict | None, judge_payload: dict | None
) -> str:
    lines = [
        "# Evaluation results",
        "",
        f"_Generated {scenario_payload['generated_at']} · provider: {scenario_payload['provider']}_",
        "",
        "## Scenario suite",
        "",
        f"**{scenario_payload['summary']['passed']}/{scenario_payload['summary']['total']} passed "
        f"({scenario_payload['summary']['pass_rate']}%)** · "
        f"{scenario_payload['summary']['hard_failures']} failed checks",
        "",
        "| Scenario | Status | Checks | Latency |",
        "|---|---|---|---:|",
    ]
    for scenario in scenario_payload["scenarios"]:
        checks_passed = sum(1 for check in scenario.get("checks", []) if check["ok"])
        total = len(scenario.get("checks", []))
        lines.append(
            f"| {scenario['title']} | {scenario['status']} | {checks_passed}/{total} | "
            f"{scenario.get('duration_ms', 0)} ms |"
        )
    failures = [
        (scenario["key"], check)
        for scenario in scenario_payload["scenarios"]
        for check in scenario.get("checks", [])
        if not check["ok"]
    ]
    if failures:
        lines += ["", "### Failed checks", ""]
        for key, check in failures:
            lines.append(f"- **{key}** · {check['check']}: {check['detail']}")
    if guardrail_payload:
        lines += [
            "",
            "## Guardrail suite",
            "",
            f"**{guardrail_payload['summary']['passed']}/{guardrail_payload['summary']['total']} passed**",
            "",
            "| Case | Status | Violations |",
            "|---|---|---|",
        ]
        for case in guardrail_payload["cases"]:
            lines.append(
                f"| {case['key']} | {case['status']} | {', '.join(case['violations']) or '—'} |"
            )
    if judge_payload:
        lines += ["", "## LLM-as-judge", ""]
        if judge_payload.get("status") == "not_run":
            lines.append(f"Not run: {judge_payload.get('reason')}.")
        else:
            graded = [
                item for item in judge_payload.get("scores", []) if item.get("status") == "graded"
            ]
            average = sum(item["score"] for item in graded) / len(graded) if graded else 0
            lines.append(f"Average score {average:.2f}/5 across {len(graded)} graded scenarios.")
    lines += [
        "",
        "---",
        "_Scoring is deterministic where it can be: guardrail violations fail the case even if the "
        "conversation reads well. Judge scores are optional and only produced with a live provider._",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=Path("eval/configs/full.yaml"))
    parser.add_argument("--no-judge", action="store_true")
    parser.add_argument("--no-guardrails", action="store_true")
    parser.add_argument("--no-fail", action="store_true", help="always exit 0 (report only)")
    parser.add_argument(
        "--gate",
        action="store_true",
        help="CI gate: same as default strict mode (non-zero on any failed scenario or guardrail)",
    )
    parser.add_argument("--only", nargs="*", default=None, help="scenario keys to run")
    parser.add_argument(
        "--database",
        type=Path,
        default=None,
        help="SQLite file to evaluate against (default: a throwaway file under /tmp)",
    )
    args = parser.parse_args(argv)

    config = _load_config(args.config)
    selected = set(args.only or config.get("scenarios") or [scenario.key for scenario in SCENARIOS])
    scenarios = [scenario for scenario in SCENARIOS if scenario.key in selected]
    if not scenarios:
        print("No scenarios selected")
        return 2

    from app.observability import configure_logging
    from app.settings import settings

    configure_logging("WARNING")
    # Isolation first: an evaluation must never write into the demo database.
    if args.database is not None:
        import os

        args.database.parent.mkdir(parents=True, exist_ok=True)
        os.environ["DATABASE_URL"] = f"sqlite:///{args.database}"
        from app.settings import get_settings

        get_settings.cache_clear()
    else:
        fresh_database()
    prepare()
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now(UTC).isoformat(timespec="seconds")
    provider = "live" if settings().has_real_llm else "offline-mock"

    results = []
    for scenario in scenarios:
        print(f"→ {scenario.key}: {scenario.title}")
        result = evaluate(scenario)
        results.append(result)
        print(f"  {result['status']} ({result.get('duration_ms', 0)} ms)")
        for check in result.get("checks", []):
            if not check["ok"]:
                print(f"  ✗ {check['check']}: {check['detail']}")

    scenario_payload = {
        "generated_at": generated_at,
        "provider": provider,
        "summary": _summary(results),
        "scenarios": results,
    }
    suffix = str(config.get("suffix", ""))
    scenarios_path = RESULTS_DIR / f"eval_scenarios{suffix}.json"
    guardrails_path = RESULTS_DIR / f"eval_guardrails{suffix}.json"
    judge_path = RESULTS_DIR / f"eval_judge{suffix}.json"
    summary_path = RESULTS_DIR / f"eval_summary{suffix}.md"
    scenarios_path.write_text(json.dumps(scenario_payload, indent=2))

    guardrail_payload = None
    if config.get("guardrails", True) and not args.no_guardrails:
        print("→ guardrails")
        cases = guardrails.run_cases()
        guardrail_payload = {
            "generated_at": generated_at,
            "provider": provider,
            "summary": _summary(cases),
            "cases": cases,
        }
        guardrails_path.write_text(json.dumps(guardrail_payload, indent=2))
        print(
            f"  {guardrail_payload['summary']['passed']}/{guardrail_payload['summary']['total']} passed"
        )

    judge_payload = None
    judge_mode = config.get("judge", "auto")
    if judge_mode != "off" and not args.no_judge:
        if not judge.available():
            judge_payload = {"status": "not_run", "reason": "offline mock provider"}
        else:
            scores = [
                {**judge.score_run(result, scenario.judge_criteria), "key": scenario.key}
                for scenario, result in zip(scenarios, results, strict=False)
                if scenario.judge_criteria
            ]
            judge_payload = {"status": "graded", "scores": scores}
        judge_path.write_text(json.dumps(judge_payload, indent=2))

    summary_path.write_text(_markdown(scenario_payload, guardrail_payload, judge_payload))
    print(f"wrote {scenarios_path.relative_to(RESULTS_DIR.parent.parent)} and {summary_path.name}")

    failed = scenario_payload["summary"]["failed"] + (
        guardrail_payload["summary"]["failed"] if guardrail_payload else 0
    )
    return 0 if failed == 0 or args.no_fail else 1


if __name__ == "__main__":
    raise SystemExit(main())
