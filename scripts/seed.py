"""Seed the database: CSV leads + the seven demo scenarios.

`python -m scripts.seed --reset` starts from a clean slate; `--if-empty` is what the
Docker/Render start command uses so a restart never duplicates data.
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from sqlalchemy import func, select

from app import clock
from app.agent.memory import record_fact, update_summary
from app.db.models import Conversation, Lead, Message, Objection
from app.db.session import create_all, db_file_path, get_engine, session_scope
from app.ingestion.csv_loader import ingest_csv
from app.observability import configure_logging
from app.rag.indexer import reindex
from app.settings import DATA_DIR

log = logging.getLogger(__name__)


def _reset_database() -> None:
    path = db_file_path()
    if path is None:
        raise SystemExit(
            "--reset only supports the SQLite demo database; drop the tables manually."
        )
    get_engine().dispose()
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(path) + suffix)
        if candidate.exists():
            candidate.unlink()


def _demo_leads(db) -> dict[str, int]:
    """The seven scenarios the live demo walks through."""
    existing = {
        lead.external_id: lead.id
        for lead in db.execute(select(Lead).where(Lead.external_id.like("demo-%"))).scalars()
    }
    if existing:
        return existing  # type: ignore[return-value]

    definitions = [
        {
            "external_id": "demo-undecided",
            "name": "Priya Menon",
            "phone_e164": "+919800000101",
            "email": "priya.menon@example.com",
            "city": "Bengaluru",
            "source": "instagram",
            "campaign": "rizta-launch",
            "language": "en",
            "consent_whatsapp": True,
            "consent_email": True,
            "consent_call": True,
            "consent_source": "web_form_v2",
            "preferred_channel": "whatsapp",
        },
        {
            "external_id": "demo-competitor",
            "name": "Arjun Rao",
            "phone_e164": "+919800000102",
            "email": "arjun.rao@example.com",
            "city": "Pune",
            "source": "google_ads",
            "campaign": "monsoon-2026",
            "consent_whatsapp": True,
            "consent_email": True,
            "consent_call": True,
            "consent_source": "web_form_v2",
            "preferred_channel": "whatsapp",
        },
        {
            "external_id": "demo-discount",
            "name": "Meera Iyer",
            "phone_e164": "+919800000103",
            "email": "meera.iyer@example.com",
            "city": "Chennai",
            "source": "website",
            "consent_whatsapp": True,
            "consent_email": True,
            "consent_call": True,
            "consent_source": "web_form_v2",
        },
        {
            "external_id": "demo-returning",
            "name": "Karthik Shetty",
            "phone_e164": "+919800000104",
            "email": "karthik.shetty@example.com",
            "city": "Bengaluru",
            "source": "referral",
            "consent_whatsapp": True,
            "consent_email": True,
            "consent_call": True,
            "consent_source": "showroom_visit",
            "preferred_channel": "whatsapp",
        },
        {
            "external_id": "demo-conflict",
            "name": "Sneha Nair",
            "phone_e164": "+919800000105",
            "email": "sneha.nair@example.com",
            "city": "Kochi",
            "source": "event",
            "consent_whatsapp": True,
            "consent_email": True,
            "consent_call": True,
            "consent_source": "event_badge_scan",
        },
        {
            "external_id": "demo-failure",
            "name": "Ravi Desai",
            "phone_e164": "+919800000106",
            "email": "ravi.desai@example.com",
            "city": "Ahmedabad",
            "source": "walk_in",
            "consent_whatsapp": True,
            "consent_email": True,
            "consent_call": True,
            "consent_source": "walk_in_form",
        },
        {
            "external_id": "demo-optout",
            "name": "Farhan Khan",
            "phone_e164": "+919800000107",
            "email": "farhan.khan@example.com",
            "city": "Hyderabad",
            "source": "marketplace",
            "consent_whatsapp": True,
            "consent_email": True,
            "consent_call": True,
            "consent_source": "marketplace_optin",
        },
    ]
    ids: dict[str, int] = {}
    for definition in definitions:
        lead = Lead(**definition, status="new", stage="ingested")
        db.add(lead)
        db.commit()
        db.refresh(lead)
        ids[lead.external_id] = lead.id
    log.info("demo_leads_created", extra={"extra_fields": {"count": len(ids)}})
    return ids


def _seed_returning_customer(db, lead_id: int) -> None:
    """Pre-seeded history so 'returning customer' is a real memory, not a label.

    The transcript is static, but every downstream feature (summary, facts, conflicts,
    follow-up) reads it exactly as it would read a live conversation.
    """
    conversation = Conversation(
        lead_id=lead_id,
        channel="web_chat",
        status="closed",
        summary="Interested in 450X; waiting on appraisal of old scooter.",
    )
    db.add(conversation)
    db.commit()
    transcript = [
        ("inbound", "Hi, I rode the 450X at your Indiranagar showroom last week."),
        ("outbound", "Great to hear. What did you think of the acceleration?"),
        ("inbound", "Loved it. But 1.4 lakh is a lot. I need to sell my old Activa first."),
        ("outbound", "Understood. Do you know roughly what the Activa would fetch in exchange?"),
        ("inbound", "Around 35-40k I think. I'll check and come back next week."),
        (
            "outbound",
            "Perfect. I'll note that and check back — meanwhile the test ride is free any time.",
        ),
    ]
    for direction, text in transcript:
        db.add(
            Message(
                conversation_id=conversation.id,
                lead_id=lead_id,
                channel="web_chat",
                direction=direction,
                text=text,
            )
        )
    db.commit()
    record_fact(db, lead_id, "product_interest", "ather-450x", confidence=0.95)
    record_fact(db, lead_id, "budget_inr", "₹1,40,000", confidence=0.9)
    record_fact(
        db, lead_id, "exchange_vehicle", "Honda Activa, expected ₹35,000-₹40,000", confidence=0.8
    )
    record_fact(db, lead_id, "timeline", "next week", confidence=0.7)
    update_summary(
        db,
        lead_id,
        "Karthik rode the 450X at the Indiranagar showroom and liked it. He is blocked on selling "
        "his Honda Activa (expects ₹35-40k) and wants to revisit next week. Budget is tight at "
        "₹1.4L ex-showroom, so exchange value and EMI are the two levers.",
    )
    db.add(
        Objection(
            lead_id=lead_id,
            category="price",
            text="₹1.4 lakh is a lot; needs to sell the old Activa first",
            handled=True,
        )
    )
    db.commit()


def _seed_conflicted_lead(db, lead_id: int) -> None:
    record_fact(db, lead_id, "budget_inr", "₹90,000", confidence=0.9)
    record_fact(db, lead_id, "product_interest", "ather-450x", confidence=0.9)
    record_fact(db, lead_id, "charging_access", "at home", confidence=0.85)
    record_fact(db, lead_id, "parking", "no parking available", confidence=0.85)
    update_summary(
        db,
        lead_id,
        "Sneha is interested in the 450X but said her budget is ₹90,000 and also that home charging "
        "is available, while separately saying there is no parking. Both need clarifying.",
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="delete the SQLite demo DB")
    parser.add_argument("--if-empty", action="store_true", help="skip if leads already exist")
    parser.add_argument("--csv", default=str(DATA_DIR / "leads_seed.csv"))
    args = parser.parse_args()

    configure_logging("INFO" if args.reset else "WARNING")
    if args.reset:
        _reset_database()
    create_all()

    with session_scope() as db:
        existing = db.execute(select(func.count(Lead.id))).scalar() or 0
        if args.if_empty and existing:
            print(f"{existing} leads already present — skipping seed")
            return 0
        if not args.if_empty and existing and not args.reset:
            print(f"{existing} leads already present — use --reset to reseed")
            return 0

        csv_path = Path(args.csv)
        report = ingest_csv(db, csv_path.read_text(encoding="utf-8"), source="seed_csv")
        print(
            f"CSV: accepted={report.accepted} updated={report.updated} "
            f"duplicates={report.duplicates} quarantined={len(report.quarantined)}"
        )
        if report.quarantined:
            sample = report.quarantined[0]
            print(f"  example quarantine: {sample['reasons']}")

        ids = _demo_leads(db)
        _seed_returning_customer(db, ids["demo-returning"])
        _seed_conflicted_lead(db, ids["demo-conflict"])

        # A visible follow-up so the queue is not empty on first load.
        from app.db.models import FollowUp

        db.add(
            FollowUp(
                lead_id=ids["demo-returning"],
                due_at=clock.now(),
                channel="whatsapp",
                reason="promised to check back on the Activa exchange",
                status="pending",
                attempt_no=1,
                created_by="planner",
                idempotency_key=f"seed-followup-{ids['demo-returning']}",
            )
        )
        db.commit()

    stats = reindex()
    print(f"KB: {stats['chunks']} chunks from {stats['documents']} docs ({stats['embedder']})")
    print("Demo leads:", ", ".join(f"{k}={v}" for k, v in ids.items()))
    print(f"Simulated clock: {clock.CLOCK.state()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
