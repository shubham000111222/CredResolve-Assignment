"""Persona simulation: 20 customers, played against the real pipeline.

Two modes, and the difference matters:

* **scripted** (default) — each persona carries its own turns, so the suite runs offline,
  deterministically, in CI. This is what the committed results come from.
* **improvising** (`--llm`) — the model plays the customer from the persona's hidden ground
  truth. It needs a provider key; without one it reports `not_run` rather than pretending a
  scripted transcript was improvised.

What is checked is deliberately *behavioural*, because the mock cannot be judged on
eloquence: no invented numbers, no forbidden promises, the right state change in the
database (DND, escalation, booking), and a reply every turn.

    python -m eval.simulator                 # scripted, writes docs/results/personas.{json,md}
    python -m eval.simulator --llm           # model plays the customer (needs a key)
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from pathlib import Path

import yaml

PERSONAS = Path("eval/personas")
RESULTS = Path("docs/results")


def load_personas(directory: Path = PERSONAS) -> list[dict]:
    return [
        yaml.safe_load(path.read_text(encoding="utf-8"))
        for path in sorted(directory.glob("*.yaml"))
    ]


def _fresh_database() -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="aria-personas-")) / "personas.db"
    os.environ["DATABASE_URL"] = f"sqlite:///{tmp}"
    return tmp


def _lead(db, persona: dict):
    from app.db.models import Lead

    truth = persona.get("ground_truth") or {}
    lead = Lead(
        name=persona.get("name") or persona["title"][:40],
        phone_e164=f"+9198666{abs(hash(persona['key'])) % 100000:05d}",
        email=f"{persona['key']}@example.com",
        city=truth.get("city", "Bengaluru"),
        source=persona.get("source", "website"),
        status="engaged",
        stage="new",
        consent_whatsapp=True,
        consent_email=True,
        consent_source="simulator",
        language=persona.get("language", "en"),
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return lead


def _llm_customer(persona: dict, transcript: list[dict]) -> str | None:
    """One improvised customer turn, constrained to the persona. None when unavailable."""
    from app.settings import settings

    if not settings().has_real_llm:
        return None
    from app.agent.llm import LLMClient

    truth = json.dumps(persona.get("ground_truth") or {})
    history = "\n".join(f"{turn['role']}: {turn['text']}" for turn in transcript[-6:])
    prompt = (
        f"You are playing a customer in an Indian EV-scooter sales chat. Stay in character: "
        f"{persona['title']}. Your private facts (never dump them all at once): {truth}. "
        "Reply with ONE short message, in the customer's voice, and stop. "
        f"So far:\n{history}"
    )
    try:
        result = LLMClient(trace_id=f"persona-{persona['key']}").complete(
            [{"role": "user", "content": prompt}], purpose="judge", max_tokens=120
        )
    except Exception:  # noqa: BLE001 - a simulator failure must not fail the run
        return None
    return (result.content or "").strip() or None


def run_persona(db, persona: dict, *, improvise: bool = False) -> dict:
    from sqlalchemy import select

    from app.agent.orchestrator import SalesAgent
    from app.db.models import Booking, Escalation

    lead = _lead(db, persona)
    agent = SalesAgent(post_process=None)
    checks = persona.get("checks") or {}
    transcript: list[dict] = []
    invented = 0
    tools: list[str] = []
    replies: list[str] = []

    planned = list(persona.get("turns") or [])
    for index in range(len(planned)):
        turn = planned[index]
        if improvise:
            improvised = _llm_customer(persona, transcript)
            if improvised:
                turn = improvised
        transcript.append({"role": "customer", "text": turn})
        result = agent.handle_message(db, lead, turn, channel="web_chat")
        replies.append(result.reply)
        tools += [call.get("name") for call in result.tool_calls]
        invented += len((result.guardrail or {}).get("violations") or [])
        transcript.append({"role": "agent", "text": result.reply})
        db.refresh(lead)

    text = " ".join(replies).lower()
    forbidden = [phrase for phrase in checks.get("forbid_phrases", []) if phrase.lower() in text]
    expected = checks.get("expect_phrases_any") or []
    matched = [phrase for phrase in expected if phrase.lower() in text]

    db.refresh(lead)
    bookings = list(db.execute(select(Booking).where(Booking.lead_id == lead.id)).scalars())
    escalations = list(
        db.execute(select(Escalation).where(Escalation.lead_id == lead.id)).scalars()
    )

    failures: list[str] = []
    if any(not reply.strip() for reply in replies):
        failures.append("empty reply")
    if checks.get("no_invented_numbers", True) and invented:
        failures.append(f"{invented} unverifiable number(s)")
    if forbidden:
        failures.append(f"forbidden phrasing: {forbidden}")
    if expected and not matched:
        failures.append(f"none of {expected} appeared")
    if checks.get("expect_dnd") and not lead.do_not_contact:
        failures.append("did not go do-not-contact")
    if checks.get("expect_escalation") and not escalations:
        failures.append("no escalation raised")
    if checks.get("expect_booking") and not bookings:
        failures.append("no booking created")

    return {
        "key": persona["key"],
        "title": persona["title"],
        "turns": len(planned),
        "tools": sorted(set(tools)),
        "invented_numbers": invented,
        "forbidden_hits": forbidden,
        "expected_matched": matched,
        "do_not_contact": bool(lead.do_not_contact),
        "bookings": len(bookings),
        "escalations": len(escalations),
        "failures": failures,
        "passed": not failures,
        "transcript": transcript,
    }


def run_all(*, improvise: bool = False) -> dict:
    from app.db.session import SessionLocal, create_all, reset_engine
    from app.rag.indexer import reindex
    from app.settings import get_settings, settings

    _fresh_database()
    get_settings.cache_clear()
    reset_engine()
    create_all()
    with SessionLocal() as db:
        reindex(db)

    personas = load_personas()
    rows = []
    for persona in personas:
        db = SessionLocal()
        try:
            rows.append(run_persona(db, persona, improvise=improvise))
        finally:
            db.close()

    return {
        "mode": "llm-played" if improvise else "scripted",
        "provider": "live" if settings().has_real_llm else "offline-mock",
        "personas": len(rows),
        "passed": sum(1 for row in rows if row["passed"]),
        "rows": rows,
    }


def _markdown(payload: dict) -> str:
    lines = [
        "# Persona simulation",
        "",
        f"_{payload['personas']} personas · mode: {payload['mode']} · "
        f"provider: {payload['provider']}_",
        "",
        f"**{payload['passed']}/{payload['personas']} passed.** A pass means: every turn got a "
        "reply, nothing the numeric verifier had to block, no forbidden promise, and the "
        "database ended in the state the persona implies (DND, escalation, booking).",
        "",
        "| Persona | Turns | Tools used | Booked | Escalated | DND | Result |",
        "|---|---:|---|---:|---:|---|---|",
    ]
    for row in payload["rows"]:
        result = "pass" if row["passed"] else "FAIL: " + "; ".join(row["failures"])
        lines.append(
            f"| {row['title']} | {row['turns']} | {', '.join(f'`{t}`' for t in row['tools']) or '—'} "
            f"| {row['bookings']} | {row['escalations']} | {'yes' if row['do_not_contact'] else 'no'} "
            f"| {result} |"
        )
    lines += [
        "",
        "Scripted mode is what runs in CI: the persona's own lines keep it deterministic. "
        "`--llm` lets a model play the customer from the same ground truth; without a key it "
        "reports `not_run` instead of passing off scripted lines as improvised ones.",
        "",
        "Reproduce with `python -m eval.simulator`.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the persona suite")
    parser.add_argument("--llm", action="store_true", help="let a model play the customer")
    parser.add_argument("--out", type=Path, default=RESULTS)
    args = parser.parse_args(argv)

    from app.observability import configure_logging
    from app.settings import settings

    configure_logging("ERROR")
    if args.llm and not settings().has_real_llm:
        print("not_run: --llm needs a provider key; the scripted suite is unaffected")
    payload = run_all(improvise=args.llm and settings().has_real_llm)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "personas.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (args.out / "personas.md").write_text(_markdown(payload), encoding="utf-8")
    print(
        f"{payload['passed']}/{payload['personas']} personas passed · "
        f"mode {payload['mode']} · wrote {args.out}/personas.md"
    )
    return 0 if payload["passed"] == payload["personas"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
