"""Print the seven demo scenarios with the lead id and opening line.

python -m scripts.demo_scenarios [--json]
"""

from __future__ import annotations

import argparse
import json

from app.admin.scenarios import list_scenarios
from app.db.session import SessionLocal, create_all
from app.observability import configure_logging


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    configure_logging("WARNING")
    create_all()
    with SessionLocal() as db:
        scenarios = list_scenarios(db)

    if args.json:
        print(json.dumps(scenarios, indent=2))
        return 0

    print("\nAria demo scenarios  (open the chat at http://localhost:8000/ )\n")
    for scenario in scenarios:
        flags = ", ".join(scenario["failure_flags"]) or "none"
        print(f"— {scenario['title']}")
        print(f"  lead #{scenario['lead_id']} ({scenario['lead_name']}) · failure flags: {flags}")
        print(f"  type: {scenario['prompt']}")
        print(f"  point out: {scenario['what_to_point_out']}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
