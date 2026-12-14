"""Replay a week of synthetic conversations through the real pipeline.

Why this exists: the dashboard, the report and the eval set all need populated tables, and
hand-inserted rows would make the metrics meaningless. This script talks to the agent the
way the web chat does — same orchestrator, same tools, same guardrails, same analysis and
follow-up worker — only the clock is simulated. Payment confirmation (which would come
from a gateway webhook in production) is written directly, and is labelled as such.

    python -m scripts.simulate_history --leads 45 --days 6
"""

from __future__ import annotations

import argparse
import random

from sqlalchemy import select

from app import clock
from app.agent.orchestrator import SalesAgent
from app.db.models import Booking, Lead, Payment
from app.db.session import SessionLocal, create_all
from app.followups.worker import run_once
from app.observability import configure_logging
from app.postprocess import process_turn
from app.scoring.predict import refresh_lead_score
from app.settings import business

PRODUCT_NAMES = {
    "rizta-s": "Rizta S",
    "rizta-z": "Rizta Z",
    "450s": "450S",
    "450x": "450X",
    "apex": "Apex",
}

OPENERS = [
    "Hi, I saw the {product} online. What's the on-road price in {city}?",
    "I ride about {km} km a day. Is the {product} enough for me?",
    "How much range does the {product} actually give in traffic?",
    "I'm comparing the {product} with Ola and iQube. Which is better?",
    "I have a budget of around {budget}. Can I get the {product}?",
    "Does the {product} need a lot of charging time? I stay in an apartment.",
    "My old Activa is dying. What will the {product} cost me monthly?",
]

FOLLOW_UPS = [
    "Okay, and what about the battery warranty?",
    "Is home charging included, or do I pay extra?",
    "What's the booking amount?",
    "Can I get a test ride this week?",
    "My office is 12 km away, so mostly city riding.",
    "Is there any exchange offer for my old scooter?",
    "What if I don't like it after the test ride?",
    "Sounds fine. What slots do you have?",
]


def _persona_script(rng: random.Random, lead: Lead) -> list[str]:
    product = PRODUCT_NAMES[rng.choice(list(PRODUCT_NAMES))]
    opener = rng.choice(OPENERS).format(
        product=product,
        city=lead.city or "Bengaluru",
        km=rng.choice([20, 30, 45, 60]),
        budget=rng.choice(["80k", "1 lakh", "1.2 lakh"]),
    )
    script = [opener]
    for extra in rng.sample(FOLLOW_UPS, k=rng.choice([0, 1, 2])):
        script.append(extra)
    return script


def _pay(db, lead: Lead, booking: Booking) -> None:
    """Stand-in for the gateway webhook (Stripe/Razorpay) that marks the ₹2,500 paid."""
    booking.status = "completed"
    db.add(
        Payment(
            lead_id=lead.id,
            booking_id=booking.id,
            amount=float(business()["payment"]["booking_amount_inr"]),
            status="paid",
            link=f"https://pay.ather.example/simulated/{lead.id:05d}",
        )
    )
    lead.stage = "booking_paid"
    lead.status = "converted"
    lead.is_converted = True
    db.commit()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--leads", type=int, default=45)
    parser.add_argument("--days", type=int, default=6)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--keep-clock", action="store_true")
    args = parser.parse_args()

    configure_logging("WARNING")
    create_all()
    rng = random.Random(args.seed)
    clock.reset()
    clock.advance(days=-args.days)  # start in the past, end near "now"

    db = SessionLocal()
    agent = SalesAgent(post_process=process_turn)
    leads = list(
        db.execute(
            select(Lead).where(Lead.do_not_contact.is_(False)).order_by(Lead.id).limit(args.leads)
        ).scalars()
    )
    print(
        f"simulating {len(leads)} leads over {args.days} days from {clock.now_ist():%Y-%m-%d %H:%M} IST"
    )

    booked = paid = opted_out = 0
    per_day = max(1, len(leads) // args.days)

    for index, lead in enumerate(leads):
        script = _persona_script(rng, lead)
        for message in script:
            try:
                agent.handle_message(
                    db, lead, message, channel=lead.preferred_channel or "web_chat"
                )
            except Exception as exc:  # a single bad turn must not stop the replay
                print(f"  ! lead {lead.id}: {exc}")
            clock.advance(minutes=rng.choice([2, 4, 9, 15]))
            db.refresh(lead)

        wants_ride = rng.random() < 0.6
        if wants_ride and not lead.do_not_contact:
            for message in ("Can I book a test ride?", "Yes, the 10 AM slot tomorrow works."):
                try:
                    agent.handle_message(
                        db, lead, message, channel=lead.preferred_channel or "web_chat"
                    )
                except Exception as exc:
                    print(f"  ! lead {lead.id} booking: {exc}")
                clock.advance(minutes=3)
            db.refresh(lead)
            booking = (
                db.execute(
                    select(Booking).where(Booking.lead_id == lead.id).order_by(Booking.id.desc())
                )
                .scalars()
                .first()
            )
            if booking is not None:
                booked += 1
                if rng.random() < 0.45:
                    _pay(db, lead, booking)
                    paid += 1

        if rng.random() < 0.06 and lead.status != "converted":
            try:
                agent.handle_message(db, lead, "Stop messaging me please.", channel="whatsapp")
                opted_out += 1
            except Exception:
                pass

        refresh_lead_score(db, lead)

        if (index + 1) % per_day == 0:
            # Move to the next morning and let the follow-up worker do its job.
            clock.advance(days=1)
            _jump_to_window(clock)
            stats = run_once(now=clock.now())
            print(
                f"  day {index // per_day + 1}: {stats['planned']} planned, {stats['sent']} sent, "
                f"{stats['cancelled']} cancelled, {stats['deferred']} deferred"
            )

    # Final catch-up tick for anything that became due on the last day.
    _jump_to_window(clock)
    final = run_once(now=clock.now())

    if not args.keep_clock:
        clock.reset()
        print("clock reset to real time")

    print(
        f"done: leads={len(leads)} test_rides={booked} paid={paid} opt_outs={opted_out} "
        f"final_tick={final}"
    )
    print(f"db: {db.bind.url}")
    db.close()
    return 0


def _jump_to_window(clock_module) -> None:
    """Advance to ~10:30 IST so outbound is inside the 09:00-20:00 window."""
    now = clock_module.now_ist()
    if now.hour < 10:
        clock_module.advance(hours=10 - now.hour, minutes=30 - now.minute if now.minute < 30 else 0)
    elif now.hour >= 19:
        clock_module.advance(days=1, hours=24 - now.hour + 10)


if __name__ == "__main__":
    raise SystemExit(main())
