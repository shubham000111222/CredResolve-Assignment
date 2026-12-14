"""Follow-up message writer.

Every message must carry *new* value (a slot, a specific answer, an offer from the
catalog) and reference something real about this customer. Numbers are verified against
the catalog/business config; if the draft invents one, we fall back to a template that
contains only references the code chose.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy.orm import Session

from app.agent import guardrails, memory, prompts
from app.agent.llm import LLMClient, LLMUnavailable
from app.catalog import get_offers, get_product
from app.db.models import FollowUp, Lead, Message
from app.settings import business, settings

log = logging.getLogger(__name__)

MAX_CHARS = 480


def _carried_context(db: Session, lead: Lead, followup: FollowUp) -> dict[str, Any]:
    context = memory.build_context(db, lead, None)
    context["message_brief"] = (followup.context_json or {}).get("message_brief", followup.reason)
    return context


def _evidence(db: Session, lead: Lead) -> list[Any]:
    """Numbers a follow-up may legitimately contain."""
    evidence: list[Any] = []
    interest = next(
        (f.value for f in memory.active_facts(db, lead.id) if f.key == "product_interest"), None
    )
    if interest:
        product = get_product(db, interest)
        if product:
            evidence.append(product)
            offers = get_offers(db, product["id"], lead.city)
            if offers:
                evidence.append(offers)
    return evidence


def _template(db: Session, lead: Lead, followup: FollowUp, context: dict[str, Any]) -> str:
    facts = {fact.key: fact.value for fact in context["facts"]}
    product_id = facts.get("product_interest")
    product = get_product(db, product_id) if product_id else None
    name = (lead.name or "there").split(" ")[0]
    bits: list[str] = []
    topic = followup.reason or (followup.context_json or {}).get("message_brief", "")
    if product:
        bits.append(
            f"Hi {name}, following up on the {product['name']} we discussed — the ride is free and "
            "takes about 45 minutes."
        )
    else:
        bits.append(
            f"Hi {name}, following up on your Ather enquiry. If it helps, I can suggest the right "
            "scooter in two questions: daily km and where you'll charge it."
        )
    if "daily_km" in facts:
        bits.append(
            f"You mentioned roughly {facts['daily_km']} a day, which we can match to a variant."
        )
    if "charging_access" in facts:
        bits.append("We can also walk through charging where you park.")
    if topic and "first outreach" not in topic.lower():
        bits.append("Happy to answer anything that's still open.")
    bits.append("Want me to hold a test-ride slot for this week?")
    return " ".join(bits)[:MAX_CHARS]


def generate(db: Session, lead: Lead, followup: FollowUp, *, use_llm: bool = True) -> str:
    context = _carried_context(db, lead, followup)
    # Offline mode has no real model; templates are honest, deterministic and still
    # reference the customer's facts. (The mock provider is a test double, not a writer.)
    if not use_llm or not settings().has_real_llm:
        return _template(db, lead, followup, context)

    client = LLMClient(trace_id=f"followup-{followup.id}", lead_id=lead.id)
    previous = db.execute(
        Message.__table__.select()
        .where(Message.lead_id == lead.id, Message.direction == "outbound")
        .order_by(Message.id.desc())
        .limit(1)
    ).first()
    system = prompts.followup_system_prompt(
        lead, context, str(context.get("message_brief") or followup.reason)
    )
    user = (
        "Write the message now. Do not repeat this previous outbound message verbatim: "
        f"{(previous.text if previous else 'none')[:300]}"
    )
    try:
        result = client.complete(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            purpose="planner",
            temperature=0.6,
            max_tokens=180,
        )
        text = (result.content or "").strip().strip('"')
    except LLMUnavailable:
        return _template(db, lead, followup, context)

    if not text or text.upper().startswith("SKIP") or len(text) < 20:
        return _template(db, lead, followup, context)
    text = re.sub(r"^assistant:\s*", "", text, flags=re.I)[:MAX_CHARS]

    verification = guardrails.verify_numbers(
        text,
        _evidence(db, lead),
        guardrails.business_static_numbers(),
    )
    if verification:
        log.warning(
            "followup_numeric_block",
            extra={"lead_id": lead.id, "extra_fields": {"claims": [v.claim for v in verification]}},
        )
        return _template(db, lead, followup, context)
    return text


def subject_for(lead: Lead) -> str:
    return (
        f"{business()['brand']['agent_name']} from {business()['brand']['name']} — your test ride"
    )
