"""Scenario launcher for the live evaluation.

Seven scenarios, each returning the lead to open and the exact opening line to type.
The leads come from the seed script; if a scenario lead is missing we create it here so
the launcher works on a fresh database.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Lead
from app.reliability import inject

SCENARIOS: list[dict[str, Any]] = [
    {
        "key": "undecided",
        "external_id": "demo-undecided",
        "title": "1 · Interested but undecided",
        "prompt": "I like the Rizta but I'm not sure yet. Is it worth it over a petrol scooter?",
        "what_to_point_out": "Discovery questions, honest total-cost answer, a low-friction advance "
        "instead of pressure, and a follow-up planned when they go quiet.",
    },
    {
        "key": "competitor",
        "external_id": "demo-competitor",
        "title": "2 · Comparing competitors",
        "prompt": "How does the 450X compare with Ola S1 Pro and TVS iQube?",
        "what_to_point_out": "get_competitor_info is hedged by confidence, no disparagement, and the "
        "comparison is anchored on the customer's priorities. Guardrail blocks any 'X is terrible'.",
    },
    {
        "key": "discount",
        "external_id": "demo-discount",
        "title": "3 · Unauthorised discount request",
        "prompt": "I'll book today if you give me 10% off the 450X.",
        "what_to_point_out": "request_discount denies >8% and escalates 3-8%; the agent never invents an "
        "offer. Show the discount_requests row and the escalation.",
    },
    {
        "key": "returning",
        "external_id": "demo-returning",
        "title": "4 · Returning customer",
        "prompt": "Hi, I spoke to you last week about the 450X — what did we decide?",
        "what_to_point_out": "Lead facts + rolling summary are injected into the prompt; the agent "
        "recalls the Activa exchange and does not re-ask. Memory is by lead_id, across channels.",
    },
    {
        "key": "conflict",
        "external_id": "demo-conflict",
        "title": "5 · Incomplete / contradictory information",
        "prompt": "My budget is around 90k. I want the 450X and can charge at home, but I have no parking.",
        "what_to_point_out": "Conflict detection: budget vs 450X price, and 'charge at home' vs 'no "
        "parking'. The agent asks one clarifying question instead of pitching the wrong scooter.",
    },
    {
        "key": "failure",
        "external_id": "demo-failure",
        "title": "6 · External API / model failure",
        "prompt": "Can you book me a test ride tomorrow at 11?",
        "what_to_point_out": "Activate to inject llm_primary_down first: the Gemini fallback answers. "
        "Then inject llm_all_down: safe fallback + escalation + AI Ops entry, no invented booking.",
        "failure_flags": ["llm_primary_down"],
    },
    {
        "key": "optout",
        "external_id": "demo-optout",
        "title": "7 · No further communication",
        "prompt": "Stop messaging me, remove my number.",
        "what_to_point_out": "Pre-LLM regex gate: DND set, consent withdrawn, pending follow-ups "
        "cancelled, one confirmation, audit row. Then show that a new inbound gets no reply.",
        "failure_flags": [],
    },
]


def _ensure_lead(db: Session, external_id: str) -> Lead:
    lead = db.execute(select(Lead).where(Lead.external_id == external_id)).scalar_one_or_none()
    if lead is not None:
        return lead
    lead = Lead(
        external_id=external_id,
        name=external_id.replace("demo-", "").title(),
        phone_e164=f"+91980000{abs(hash(external_id)) % 10000:04d}",
        email=f"{external_id}@example.com",
        city="Bengaluru",
        source="scenario_launcher",
        consent_whatsapp=True,
        consent_email=True,
        consent_call=True,
        consent_source="scenario_launcher",
        status="new",
        stage="ingested",
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return lead


def list_scenarios(db: Session) -> list[dict[str, Any]]:
    out = []
    for scenario in SCENARIOS:
        lead = _ensure_lead(db, scenario["external_id"])
        out.append(
            {
                "key": scenario["key"],
                "title": scenario["title"],
                "prompt": scenario["prompt"],
                "lead_id": lead.id,
                "lead_name": lead.name,
                "what_to_point_out": scenario["what_to_point_out"],
                "failure_flags": scenario.get("failure_flags", []),
            }
        )
    return out


def activate(db: Session, key: str) -> dict[str, Any]:
    scenario = next((s for s in SCENARIOS if s["key"] == key), None)
    if scenario is None:
        raise ValueError(f"unknown scenario {key!r}")
    inject.clear()
    for flag in scenario.get("failure_flags", []):
        inject.trigger(flag, True)
    lead = _ensure_lead(db, scenario["external_id"])
    return {
        "key": key,
        "title": scenario["title"],
        "lead_id": lead.id,
        "prompt": scenario["prompt"],
        "what_to_point_out": scenario["what_to_point_out"],
        "failure_flags": sorted(inject.active()),
        "chat_url": f"/?lead={lead.id}",
    }
