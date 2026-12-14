"""Generate the synthetic lead CSV + outcomes CSV.

Deterministic (fixed RNG seed) so the committed files can be regenerated and reviewed
in a diff. Every row is fictional; phone numbers use the reserved-looking +91 9x range
and no message is ever sent in simulated mode.
"""

from __future__ import annotations

import csv
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

FIRST_NAMES = [
    "Rahul", "Priya", "Arjun", "Meera", "Karthik", "Sneha", "Farhan", "Ravi", "Ananya",
    "Vikram", "Divya", "Sanjay", "Neha", "Aditya", "Pooja", "Nikhil", "Lakshmi", "Suresh",
    "Ishita", "Manish", "Kavya", "Rohan", "Tanvi", "Harish", "Deepa", "Ajay", "Shruti",
    "Naveen", "Ritu", "Gaurav",
]  # fmt: skip
LAST_NAMES = [
    "Sharma", "Iyer", "Reddy", "Nair", "Patel", "Gupta", "Khan", "Desai", "Rao", "Menon",
    "Singh", "Kulkarni", "Bose", "Joshi", "Shetty", "Verma", "Pillai", "Mehta", "Das", "Naidu",
]  # fmt: skip
NON_ENGLISH = [
    ("ಅನನ್ಯ", "Kannada"), ("விக்ரம்", "Tamil"), ("స్నేహ", "Telugu"), ("দীপা", "Bengali"),
    ("ਪ੍ਰਿਯਾ", "Punjabi"), ("मीरा", "Hindi"), ("അർജുൻ", "Malayalam"), ("કવિતા", "Gujarati"),
    ("अर्जुन", "Hindi"), ("ശ്രുതി", "Malayalam"),
]  # fmt: skip
CITIES = ["Bengaluru", "Chennai", "Hyderabad", "Pune", "Mumbai", "Delhi", "Ahmedabad", "Kochi", "bengaluru", "Bangalore"]
SOURCES = ["website", "instagram", "google_ads", "walk_in", "referral", "event", "marketplace", "webhook"]
CHANNELS = ["whatsapp", "email", "call", ""]
NOTES = [
    "asked about range for office commute",
    "wants to compare with Ola",
    "family use, school drop",
    "budget conscious, asked for EMI",
    "dosti me discount chahiye",
    "kilometres kam hai, city ride only",
    "needs delivery before Diwali",
    "test rode last month, still deciding",
]


def make_rows(rng: random.Random, n: int = 200) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    used_phones: list[str] = []

    for i in range(1, n + 1):
        first = rng.choice(FIRST_NAMES)
        last = rng.choice(LAST_NAMES)
        name = f"{first} {last}"
        language = "en"
        if i % 17 == 0:
            name, language = NON_ENGLISH[(i // 17) % len(NON_ENGLISH)]
            language = language.lower()

        phone = f"+9198{rng.randint(10000000, 99999999)}"
        consent = rng.random() > 0.12
        row = {
            "external_id": f"lead-{i:04d}",
            "name": name,
            "phone": phone,
            "email": f"{first.lower()}.{last.lower()}{i}@example.com",
            "city": rng.choice(CITIES),
            "source": rng.choice(SOURCES),
            "campaign": rng.choice(["monsoon-2026", "rizta-launch", "festive", ""]),
            "language": language,
            "preferred_channel": rng.choice(CHANNELS),
            "consent_whatsapp": "true" if consent else "false",
            "consent_email": "true" if consent and rng.random() > 0.2 else "false",
            "consent_call": "true" if consent and rng.random() > 0.3 else "false",
            "consent_source": "web_form_v2" if consent else "",
            "do_not_contact": "true" if i % 33 == 0 else "false",
            "notes": rng.choice(NOTES),
        }
        used_phones.append(phone)

        # --- deliberate edge cases -------------------------------------
        if i % 20 == 0:  # duplicate phone of an earlier lead
            row["phone"] = used_phones[max(0, len(used_phones) - 2)]
            row["notes"] = "duplicate submission"
        if i % 25 == 0:  # junk phone
            row["phone"] = rng.choice(["0000000000", "12345", "9999999999", ""])
        if i % 30 == 0:  # junk email, still has phone
            row["email"] = rng.choice(["not-an-email", "test@", "x@y"])
        if i % 40 == 0:  # nothing valid at all -> quarantined
            row["phone"] = ""
            row["email"] = ""
            row["name"] = "junk row"
            row["city"] = "asdf"
        if i % 9 == 0:  # consent claimed with no provenance -> treated as no consent
            row["consent_source"] = ""
        if i % 11 == 0:  # Hindi/English mixed note
            row["notes"] = "ghar pe charging nahi hai, society se poochna hai"
        rows.append(row)
    return rows


def make_outcomes(rows: list[dict[str, str]], rng: random.Random) -> list[dict[str, str]]:
    """Synthetic historical outcomes for lead-score bootstrapping (clearly synthetic)."""
    out = []
    for row in rows:
        if not (row["phone"] or row["email"]):
            continue
        source_bias = {
            "website": 0.16, "walk_in": 0.34, "referral": 0.30, "event": 0.22,
            "google_ads": 0.10, "instagram": 0.07, "marketplace": 0.09, "webhook": 0.12,
        }.get(row["source"], 0.1)  # fmt: skip
        consent = row["consent_whatsapp"] == "true"
        p_test_ride = min(0.95, source_bias + (0.18 if consent else -0.04))
        test_ride = rng.random() < p_test_ride
        converted = test_ride and rng.random() < 0.34
        out.append(
            {
                "external_id": row["external_id"],
                "test_ride_booked": int(test_ride),
                "booking_paid": int(converted),
                "turns": rng.randint(3, 18),
                "objections_raised": rng.randint(0, 4),
                "avg_reply_latency_min": round(rng.uniform(1, 240), 1),
                "sentiment_score": round(rng.uniform(-1, 1), 2),
                "days_to_decision": rng.randint(1, 21),
            }
        )
    return out


def main() -> None:
    rng = random.Random(20261214)
    rows = make_rows(rng)
    with (DATA / "leads_seed.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    outcomes = make_outcomes(rows, rng)
    with (DATA / "synthetic_outcomes.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(outcomes[0].keys()))
        writer.writeheader()
        writer.writerows(outcomes)
    print(f"wrote {len(rows)} leads and {len(outcomes)} outcomes to data/")


if __name__ == "__main__":
    main()
