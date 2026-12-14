"""Sample 20 real turns into `eval/human_labels.csv` for judge calibration.

The labels are left blank on purpose. Filling them is a *human* act — writing plausible
numbers here would turn a calibration check into a decoration. Once a person scores the 20
rows, `eval.judge.agreement()` computes Cohen's kappa against the judge's scores.

    python -m scripts.sample_human_labels
"""

from __future__ import annotations

import csv
import random
from pathlib import Path

OUT = Path("eval/human_labels.csv")
COLUMNS = [
    "case_id",
    "lead_id",
    "customer_said",
    "agent_said",
    "human_score_1_5",
    "judge_score_1_5",
    "notes",
]


def main() -> int:
    from sqlalchemy import select

    from app.db.models import Message
    from app.db.session import SessionLocal
    from app.observability import configure_logging

    configure_logging("ERROR")
    rows: list[dict[str, str]] = []
    with SessionLocal() as db:
        inbound = list(
            db.execute(
                select(Message)
                .where(Message.direction == "inbound")
                .order_by(Message.id.desc())
                .limit(120)
            ).scalars()
        )
        for message in inbound:
            reply = db.execute(
                select(Message)
                .where(
                    Message.conversation_id == message.conversation_id,
                    Message.id > message.id,
                    Message.direction == "outbound",
                )
                .order_by(Message.id)
                .limit(1)
            ).scalar_one_or_none()
            if reply is None or not reply.text:
                continue
            rows.append(
                {
                    "case_id": f"turn-{message.id}",
                    "lead_id": str(message.lead_id),
                    "customer_said": (message.text or "").replace("\n", " ")[:400],
                    "agent_said": reply.text.replace("\n", " ")[:800],
                    "human_score_1_5": "",
                    "judge_score_1_5": "",
                    "notes": "",
                }
            )

    random.Random(7).shuffle(rows)  # stable sample, reproducible
    sample = rows[:20]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(sample)
    print(f"wrote {OUT} · {len(sample)} rows (unlabelled by design)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
