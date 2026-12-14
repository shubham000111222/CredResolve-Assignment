"""Generate the report now and write the committed sample artefacts.

    python -m scripts.generate_sample_report [--force] [--no-llm]

Writes docs/results/sample_report.{html,md} so the README can link to a real artefact
produced by the same code path the scheduler uses.
"""

from __future__ import annotations

import argparse

from app.db.session import create_all
from app.observability import configure_logging
from app.reporting.deliver import generate_and_deliver


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--force", action="store_true", help="regenerate even if today's report exists"
    )
    parser.add_argument("--no-llm", action="store_true", help="template narrative only")
    args = parser.parse_args()

    configure_logging("WARNING")
    create_all()
    result = generate_and_deliver(force=args.force, use_llm=not args.no_llm, write_artifacts=True)
    print(
        f"status={result['status']} report_id={result.get('report_id')} date={result.get('report_date')}"
    )
    if result.get("reason"):
        print(f"reason: {result['reason']}")
    print(
        f"narrative={result.get('narrative_source')} verification_failures={result.get('verification_failures')}"
    )
    print(f"delivered_to={result.get('delivered_to')} simulated={result.get('simulated_email')}")
    print("artefacts: docs/results/sample_report.html, docs/results/sample_report.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
