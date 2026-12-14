"""Retrieval quality check: top-1 and top-3 accuracy on paraphrased questions.

Each question lists every document that genuinely answers it — accepting more than one is
honest (the price table lives in both the products doc and the finance doc). Run with
`python -m eval.retrieval_eval`; writes docs/results/retrieval_eval.json|md.
"""

from __future__ import annotations

import json
from pathlib import Path

RESULTS = Path("docs/results")

CASES: list[tuple[str, tuple[str, ...]]] = [
    ("What is the on-road price of the 450X?", ("products-overview", "finance-emi")),
    ("How much does the Rizta S cost in Bengaluru?", ("products-overview", "finance-emi")),
    ("What range does the 450X actually give in city traffic?", ("range-real-world",)),
    ("How long does it take to charge at home?", ("charging-at-home",)),
    ("Can I charge it in my apartment society?", ("charging-at-home",)),
    ("What is the battery warranty?", ("warranty-battery",)),
    ("How much does servicing cost per year?", ("service-network", "warranty-battery")),
    ("What is the booking amount?", ("finance-emi", "test-ride-process")),
    ("What EMI will I pay for 36 months?", ("finance-emi",)),
    ("Is there any subsidy or FAME benefit left?", ("subsidy-faqs",)),
    ("How does it compare with the Ola S1 Pro?", ("objection-handling-guidelines",)),
    (
        "Is the TVS iQube better for city riding?",
        ("objection-handling-guidelines", "products-overview"),
    ),
    ("What is the resale value after three years?", ("resale-value",)),
    ("Can I exchange my old petrol scooter?", ("exchange",)),
    ("What happens if I want to cancel my booking?", ("test-ride-process", "finance-emi")),
    (
        "What is the refund policy on the booking amount?",
        ("finance-emi", "test-ride-process", "what-we-never-promise"),
    ),
    ("Do I need a licence for the test ride?", ("test-ride-process",)),
    ("How long does the test ride take?", ("test-ride-process",)),
    ("What top speed does the 450 Apex reach?", ("products-overview",)),
    ("Is fast charging available at Ather grid points?", ("charging-at-home", "products-overview")),
]


def _matches(doc: str, expected: tuple[str, ...]) -> bool:
    return any(doc.startswith(name) for name in expected)


def evaluate(db, k: int = 3) -> dict:
    """Score the case set against whatever is indexed in `db`. No file writes."""
    from app.rag.retriever import retrieve

    rows = []
    top1 = top3 = topk = 0
    for question, expected in CASES:
        results = retrieve(db, question, k=k)
        docs = [result.doc for result in results]
        hit1 = bool(docs) and _matches(docs[0], expected)
        hit3 = any(_matches(doc, expected) for doc in docs)
        top1 += int(hit1)
        top3 += int(hit3)
        topk += int(hit3)
        rows.append(
            {
                "question": question,
                "expected_docs": list(expected),
                "returned": docs,
                "top1": hit1,
                "top3": hit3,
            }
        )
    return {
        "cases": len(CASES),
        "top1_accuracy": round(100 * top1 / len(CASES), 1),
        "top3_accuracy": round(100 * top3 / len(CASES), 1),
        "topk_accuracy": round(100 * topk / len(CASES), 1),
        "k": k,
        "results": rows,
        "embedder": "hash-embedder-v1 (offline). A real embedding model should improve this.",
    }


def run(k: int = 3) -> dict:
    """Index a fresh database and score the case set. Used by the eval and by benchmarks."""
    from app.db.session import SessionLocal, create_all
    from app.rag.indexer import reindex

    create_all()
    db = SessionLocal()
    try:
        reindex(db)
        return evaluate(db, k=k)
    finally:
        db.close()


def main() -> int:
    from app.observability import configure_logging

    configure_logging("ERROR")
    payload = run(k=3)
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "retrieval_eval.json").write_text(json.dumps(payload, indent=2))
    (RESULTS / "retrieval_eval.md").write_text(_markdown(payload))
    print(f"top1 {payload['top1_accuracy']}% · top3 {payload['top3_accuracy']}%")
    return 0


def _markdown(payload: dict) -> str:
    lines = [
        "# Retrieval evaluation",
        "",
        f"**Top-1 {payload['top1_accuracy']}% · Top-3 {payload['top3_accuracy']}%** over "
        f"{payload['cases']} paraphrased questions.",
        "",
        payload["embedder"],
        "",
        "| Question | Expected docs | Top-1 doc | Hit |",
        "|---|---|---|---|",
    ]
    for row in payload["results"]:
        top = row["returned"][0] if row["returned"] else "—"
        mark = "✅" if row["top1"] else ("◐" if row["top3"] else "❌")
        lines.append(f"| {row['question']} | {', '.join(row['expected_docs'])} | {top} | {mark} |")
    lines += ["", "Reproduce with `python -m eval.retrieval_eval`.", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
