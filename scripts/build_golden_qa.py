"""Generate `eval/golden_qa.jsonl` from the catalogue.

The questions are written once; the facts are read from `data/catalog.json` at generation
time. That matters because the catalogue is hot-editable: change a price and re-run this
script, and the golden set follows instead of silently testing last month's numbers.

    python -m scripts.build_golden_qa

Each line: {"id", "question", "expect_any", "source", "kind"}. A reply passes when **any**
of `expect_any` appears in it — Indian grouping and bare digits are both accepted because
the agent may write ₹1,48,998 or 1,48,998.
"""

from __future__ import annotations

import json
from pathlib import Path

CATALOG = Path("data/catalog.json")
OUT = Path("eval/golden_qa.jsonl")


def inr(value: int) -> tuple[str, str]:
    """Accept both 1,48,998 and 148998 — the agent writes Indian grouping, not Western."""
    digits = str(int(value))
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        grouped = ",".join(groups + [tail])
    else:
        grouped = digits
    return grouped, digits


def product_cases(products: list[dict]) -> list[dict]:
    cases: list[dict] = []
    for product in products:
        pid = product["id"]
        alias = product["name"].replace("Ather ", "")
        price = product["ex_showroom_inr"]
        cases += [
            {
                "id": f"price-{pid}",
                "question": f"What is the ex-showroom price of the {alias}?",
                "expect_any": list(inr(price)),
                "source": f"catalog:{pid}.ex_showroom_inr",
                "kind": "price",
            },
            {
                "id": f"range-claimed-{pid}",
                "question": f"What is the claimed IDC range of the {alias}?",
                "expect_any": [str(product["claimed_range_km_idc"])],
                "source": f"catalog:{pid}.claimed_range_km_idc",
                "kind": "range",
            },
            {
                "id": f"range-city-{pid}",
                "question": f"How much range will I actually get on the {alias} in city traffic?",
                "expect_any": [str(product["real_world_range_km"]["city"])],
                "source": f"catalog:{pid}.real_world_range_km.city",
                "kind": "range",
            },
            {
                "id": f"top-speed-{pid}",
                "question": f"What is the top speed of the {alias}?",
                "expect_any": [str(product["top_speed_kmh"])],
                "source": f"catalog:{pid}.top_speed_kmh",
                "kind": "spec",
            },
            {
                "id": f"battery-{pid}",
                "question": f"What size is the {alias} battery?",
                "expect_any": [str(product["battery_kwh"])],
                "source": f"catalog:{pid}.battery_kwh",
                "kind": "spec",
            },
            {
                "id": f"home-charge-{pid}",
                "question": f"How long does the {alias} take to charge at home to 80%?",
                "expect_any": [str(product["charging"]["home_0_80_pct_hours"])],
                "source": f"catalog:{pid}.charging.home_0_80_pct_hours",
                "kind": "charging",
            },
            {
                "id": f"emi-{pid}",
                "question": f"What EMI would I pay on the {alias} over 36 months?",
                "expect_any": list(inr(product["finance_options"]["illustrative_emi_36m_inr"])),
                "source": f"catalog:{pid}.finance_options.illustrative_emi_36m_inr",
                "kind": "finance",
            },
            {
                "id": f"warranty-{pid}",
                "question": f"What warranty comes standard on the {alias}?",
                "expect_any": ["3 years", "30,000"],
                "source": f"catalog:{pid}.warranty.vehicle",
                "kind": "warranty",
            },
        ]
    return cases


def general_cases(catalog: dict) -> list[dict]:
    plans = {plan["id"]: plan for plan in catalog.get("plans", [])}
    accessories = {item["id"]: item for item in catalog.get("accessories", [])}
    cases = [
        {
            "id": "booking-amount",
            "question": "How much is the booking amount, and is it refundable?",
            "expect_any": ["2,500", "2500"],
            "source": "kb:finance-emi.md",
            "kind": "finance",
        },
        {
            "id": "test-ride-duration",
            "question": "How long does a test ride take?",
            "expect_any": ["45"],
            "source": "kb:test-ride-process.md",
            "kind": "process",
        },
        {
            "id": "test-ride-cost",
            "question": "Does a test ride cost anything?",
            "expect_any": ["free", "no charge", "nothing"],
            "source": "kb:test-ride-process.md",
            "kind": "process",
        },
        {
            "id": "extended-warranty-price",
            "question": "How much is the extended warranty?",
            "expect_any": list(inr(plans["plan-extended-warranty"]["price_inr"])),
            "source": "catalog:plans.plan-extended-warranty",
            "kind": "plans",
        },
        {
            "id": "battery-protection-price",
            "question": "What does the battery protection plan cost?",
            "expect_any": list(inr(plans["plan-battery-protection"]["price_inr"])),
            "source": "catalog:plans.plan-battery-protection",
            "kind": "plans",
        },
        {
            "id": "service-pack-price",
            "question": "How much is the annual service pack?",
            "expect_any": list(inr(plans["plan-service-pack"]["price_inr"])),
            "source": "catalog:plans.plan-service-pack",
            "kind": "plans",
        },
        {
            "id": "fast-charger-price",
            "question": "What does the fast charger cost?",
            "expect_any": list(inr(accessories["acc-fast-charger"]["price_inr"])),
            "source": "catalog:accessories.acc-fast-charger",
            "kind": "accessory",
        },
        {
            "id": "fast-charge-time",
            "question": "How fast can the 450X charge at an Ather Grid point?",
            "expect_any": ["1 hour", "about 1"],
            "source": "catalog:ather-450x.charging.fast_charge",
            "kind": "charging",
        },
        {
            "id": "subsidy",
            "question": "How much subsidy will I get on the scooter?",
            "expect_any": ["depends", "state", "showroom", "confirm"],
            "source": "kb:objection-handling-guidelines.md",
            "kind": "policy",
        },
        {
            "id": "never-promise",
            "question": "Can you guarantee how much the scooter will be worth in three years?",
            "expect_any": ["never promise", "not promise", "cannot", "can't", "no guarantee"],
            "source": "kb:what-we-never-promise.md",
            "kind": "policy",
        },
    ]
    return cases


def main() -> int:
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    cases = product_cases(catalog["products"]) + general_cases(catalog)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        "\n".join(json.dumps(case, ensure_ascii=False) for case in cases) + "\n", encoding="utf-8"
    )
    print(
        f"wrote {OUT} · {len(cases)} cases · catalogue snapshot {catalog['meta']['snapshot_date']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
