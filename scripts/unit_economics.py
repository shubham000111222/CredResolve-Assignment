"""Unit economics, measured from the pipeline and priced from config/models.yaml.

Method (and why):

1. Run one representative six-turn conversation through the real agent with analysis
   enabled, against a throwaway database, and read the `llm_calls` rows it produced.
   That gives real prompt/completion token counts per purpose — not guesses.
2. Price those tokens at the configured per-1M rates for the model the router uses.
   The offline mock is priced at zero, so a separate "modelled live" figure is produced
   with the same token counts at gpt-4o-mini rates, and an alternative at gpt-4o.
3. Divide by the conversion rates measured in the current database (or documented
   defaults if it is empty) to get cost per qualified lead, test ride and paid booking.
4. Add infrastructure: one small API container plus a managed Postgres.

Everything unmeasured is labelled an assumption in the artefact.

    python -m scripts.unit_economics
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import yaml

RESULTS = Path("docs/results")
USD_INR = 84.0  # config default; overridden by settings if present

ASSUMPTIONS = {
    "turns_per_conversation": 6,
    "infra_monthly_usd": 14.0,  # one small container + one managed Postgres
    "conversations_per_month": [1_000, 3_000, 10_000],
    "scooter_gross_margin_inr": 15_000,  # illustrative dealer margin, stated as an assumption
    "booking_amount_inr": 2_500,
    "token_estimate": "characters/4 (the client's estimate_tokens helper)",
    "whatsapp_per_message_usd": 0.005,  # Twilio-style outbound template message
    "conversations_with_followup": 0.4,
    "followups_per_conversation": 2.0,
}


def _pricing() -> dict[str, dict[str, float]]:
    config = yaml.safe_load(Path("config/models.yaml").read_text())
    return config.get("pricing_usd_per_1m_tokens", {})


def _run_conversation() -> dict:
    from app.agent.orchestrator import SalesAgent
    from app.db.models import Lead, LLMCall
    from app.db.session import SessionLocal, create_all, reset_engine
    from app.postprocess import process_turn
    from app.rag.indexer import reindex
    from app.settings import get_settings

    tmp = Path(tempfile.mkdtemp(prefix="aria-econ-")) / "econ.db"
    os.environ["DATABASE_URL"] = f"sqlite:///{tmp}"
    get_settings.cache_clear()
    reset_engine()
    create_all()
    db = SessionLocal()
    reindex(db)

    lead = Lead(
        name="Economics Customer",
        phone_e164="+919800000777",
        email="econ@example.com",
        city="Bengaluru",
        source="website",
        consent_whatsapp=True,
        consent_email=True,
        consent_call=True,
        consent_source="economics",
        status="engaged",
        stage="qualified",
    )
    db.add(lead)
    db.commit()

    agent = SalesAgent(post_process=process_turn)
    turns = [
        "Hi, I saw the 450X online. What's the on-road price?",
        "I ride about 30 km a day. Is the range enough?",
        "Can I charge it at home? I stay in an apartment.",
        "What EMI would I pay for 36 months?",
        "How does it compare with the Ola S1 Pro?",
        "Okay, can I book a test ride tomorrow at 11?",
    ]
    for message in turns:
        agent.handle_message(db, lead, message, channel="web_chat")
        db.refresh(lead)

    rows = db.query(LLMCall).all()
    by_purpose: dict[str, dict[str, float]] = {}
    for row in rows:
        bucket = by_purpose.setdefault(row.purpose, {"calls": 0, "in_tokens": 0, "out_tokens": 0})
        bucket["calls"] += 1
        bucket["in_tokens"] += row.in_tokens
        bucket["out_tokens"] += row.out_tokens

    totals = {
        "calls": len(rows),
        "in_tokens": sum(row.in_tokens for row in rows),
        "out_tokens": sum(row.out_tokens for row in rows),
    }
    db.close()
    return {"by_purpose": by_purpose, "totals": totals, "turns": len(turns)}


def _cost_usd(in_tokens: float, out_tokens: float, price: dict[str, float]) -> float:
    return (in_tokens / 1_000_000) * float(price.get("input", 0)) + (
        out_tokens / 1_000_000
    ) * float(price.get("output", 0))


def _measured_funnel() -> dict[str, float]:
    """Conversion rates from the seeded/simulated database if it exists."""
    defaults = {
        "lead_to_test_ride": 0.147,
        "test_ride_to_paid": 0.414,
        "lead_to_paid": 0.061,
    }
    db_path = Path("data/runtime/dev.db")
    if not db_path.exists():
        return {**defaults, "source": "documented defaults (database not seeded)"}

    import sqlite3

    # A dedicated read-only connection: this must not depend on whatever DATABASE_URL the
    # current process is using (the measurement run points the app at a temp database).
    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        leads = connection.execute("select count(*) from leads").fetchone()[0]
        rides = connection.execute("select count(*) from bookings").fetchone()[0]
        paid = connection.execute(
            "select count(*) from leads where stage = 'booking_paid'"
        ).fetchone()[0]
    finally:
        connection.close()

    if not leads:
        return {**defaults, "source": "documented defaults (database empty)"}
    return {
        "lead_to_test_ride": round(rides / leads, 4),
        "test_ride_to_paid": round(paid / rides, 4) if rides else 0.0,
        "lead_to_paid": round(paid / leads, 4),
        "source": f"measured from data/runtime/dev.db ({leads} leads, {rides} rides, {paid} paid)",
    }


def main() -> int:
    from app.observability import configure_logging
    from app.settings import settings

    configure_logging("ERROR")
    # Measure the DB *before* pointing the app at a throwaway database.
    funnel = _measured_funnel()
    usage = _run_conversation()
    pricing = _pricing()
    usd_inr = float(getattr(settings(), "usd_inr", USD_INR) or USD_INR)

    totals = usage["totals"]
    primary = "gpt-4o-mini"
    premium = "gpt-4o"
    fallback = "gemini-2.0-flash"

    def package(model: str) -> dict:
        price = pricing.get(model, {})
        cost_usd = _cost_usd(totals["in_tokens"], totals["out_tokens"], price)
        return {
            "model": model,
            "cost_usd_per_conversation": round(cost_usd, 6),
            "cost_inr_per_conversation": round(cost_usd * usd_inr, 4),
            "cost_inr_per_test_ride": (
                round(cost_usd * usd_inr / funnel["lead_to_test_ride"], 2)
                if funnel["lead_to_test_ride"]
                else None
            ),
            "cost_inr_per_paid_booking": (
                round(cost_usd * usd_inr / funnel["lead_to_paid"], 2)
                if funnel["lead_to_paid"]
                else None
            ),
        }

    # WhatsApp template messages are a real per-message cost in production.
    whatsapp_cost_usd = (
        ASSUMPTIONS["conversations_with_followup"]
        * ASSUMPTIONS["followups_per_conversation"]
        * ASSUMPTIONS["whatsapp_per_message_usd"]
    )
    primary_cost = package(primary)
    per_conversation_inr = primary_cost["cost_inr_per_conversation"] + whatsapp_cost_usd * usd_inr

    infra = []
    for volume in ASSUMPTIONS["conversations_per_month"]:
        infra.append(
            {
                "conversations_per_month": volume,
                "infra_cost_per_conversation_inr": round(
                    ASSUMPTIONS["infra_monthly_usd"] * usd_inr / volume, 2
                ),
            }
        )

    total_per_conversation = per_conversation_inr + infra[0]["infra_cost_per_conversation_inr"]
    booking_value = ASSUMPTIONS["booking_amount_inr"]
    payload = {
        "generated_from": "live pipeline run (offline mock provider) with configured pricing",
        "usd_inr": usd_inr,
        "measured_usage": usage,
        "funnel": funnel,
        "assumptions": ASSUMPTIONS,
        "packages": {
            primary: primary_cost,
            premium: package(premium),
            fallback: package(fallback),
        },
        "whatsapp_cost_inr_per_conversation": round(whatsapp_cost_usd * usd_inr, 3),
        "infra": infra,
        "totals": {
            "ai_cost_inr_per_conversation": round(per_conversation_inr, 2),
            "all_in_cost_inr_per_conversation_at_1k": round(total_per_conversation, 2),
            "ai_cost_as_pct_of_booking_value": round(100 * per_conversation_inr / booking_value, 2),
            "ai_cost_as_pct_of_gross_margin": (
                round(
                    100
                    * primary_cost["cost_inr_per_paid_booking"]
                    / ASSUMPTIONS["scooter_gross_margin_inr"],
                    2,
                )
                if primary_cost["cost_inr_per_paid_booking"]
                else None
            ),
        },
        "caveats": [
            "Token counts are measured; prices are list prices from config/models.yaml, not an invoice.",
            "Offline mock runs cost ₹0, so the live figures are modelled from measured token counts.",
            "Conversion rates come from synthetic leads and should be replaced with production data.",
            "Email/SMS transport fees, GST and human-agent time are excluded.",
        ],
    }

    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "unit_economics.json").write_text(json.dumps(payload, indent=2))
    (RESULTS / "unit_economics.md").write_text(_markdown(payload))
    print(json.dumps(payload["totals"], indent=2))
    print(json.dumps(payload["packages"], indent=2))
    print("wrote docs/results/unit_economics.json and .md")
    return 0


def _markdown(payload: dict) -> str:
    usage = payload["measured_usage"]["totals"]
    assumptions = payload["assumptions"]
    lines = [
        "# Unit economics",
        "",
        "_Measured token usage from a six-turn conversation; priced at config/models.yaml list rates._",
        "",
        f"Conversation: {assumptions['turns_per_conversation']} turns · "
        f"{usage['calls']} model calls · {usage['in_tokens']} input tokens · "
        f"{usage['out_tokens']} output tokens (estimated characters/4).",
        "",
        "| Model | ₹ / conversation | ₹ / test ride | ₹ / paid booking |",
        "|---|---:|---:|---:|",
    ]
    for name, package in payload["packages"].items():
        lines.append(
            f"| {name} | {package['cost_inr_per_conversation']} | "
            f"{package['cost_inr_per_test_ride']} | {package['cost_inr_per_paid_booking']} |"
        )
    lines += [
        "",
        f"WhatsApp template messages add ₹{payload['whatsapp_cost_inr_per_conversation']} per conversation "
        f"at the stated assumption ({assumptions['conversations_with_followup']:.0%} of conversations, "
        f"{assumptions['followups_per_conversation']:g} messages each).",
        "",
        "## Infrastructure",
        "",
        "| Conversations / month | ₹ infra / conversation |",
        "|---|---:|",
    ]
    for row in payload["infra"]:
        lines.append(
            f"| {row['conversations_per_month']:,} | {row['infra_cost_per_conversation_inr']} |"
        )
    totals = payload["totals"]
    lines += [
        "",
        "## Totals",
        "",
        f"- AI cost per conversation: **₹{totals['ai_cost_inr_per_conversation']}**",
        f"- All-in at 1,000 conversations/month: **₹{totals['all_in_cost_inr_per_conversation_at_1k']}**",
        f"- AI cost as % of the ₹{assumptions['booking_amount_inr']:,} booking amount: "
        f"**{totals['ai_cost_as_pct_of_booking_value']}%**",
        f"- AI cost as % of an assumed ₹{assumptions['scooter_gross_margin_inr']:,} scooter margin: "
        f"**{totals['ai_cost_as_pct_of_gross_margin']}%**",
        "",
        "## Caveats",
        "",
    ]
    lines += [f"- {caveat}" for caveat in payload["caveats"]]
    lines += ["", "Reproduce with `python -m scripts.unit_economics`.", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
