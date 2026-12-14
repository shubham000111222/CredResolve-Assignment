"""Lead memory: facts, conflicts, rolling summary, conversation context.

Why facts and not "just keep the transcript in the prompt":
  * transcripts grow and the model starts forgetting the qualification data;
  * facts are auditable ("where did you get that budget?") and they survive a
    channel switch, because everything hangs off `lead_id`;
  * contradictions become a *product feature*: the agent asks a clarifying question
    instead of confidently pitching the wrong scooter.

Confidence is deliberately simple: 0.9 when the customer states it explicitly,
lower when the agent infers it. Two facts above 0.6 that disagree -> `conflicted`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clock import now_ist
from app.db.models import Conversation, FollowUp, Lead, LeadFact, LeadSummary, Message
from app.formatting import inr

FACT_KEYS = {
    "daily_km",
    "charging_access",
    "parking",
    "budget_inr",
    "timeline",
    "product_interest",
    "decision_maker",
    "city",
    "exchange_vehicle",
    "licence",
    "family_use",
    "preferred_time",
    "test_ride_status",
}
CONFLICT_THRESHOLD = 0.6
MAX_FACTS_IN_PROMPT = 18


@dataclass
class FactWrite:
    key: str
    value: str
    status: str  # created | updated | conflicted | duplicate
    conflicts: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "value": self.value,
            "status": self.status,
            "conflicts": self.conflicts,
        }


def normalise_key(key: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", (key or "").strip().lower()).strip("_")
    return cleaned or "note"


def _norm_value(value: Any) -> str:
    text = str(value).strip()
    return re.sub(r"\s+", " ", text)


def _same_value(a: str, b: str) -> bool:
    return re.sub(r"[^a-z0-9.]", "", a.lower()) == re.sub(r"[^a-z0-9.]", "", b.lower())


def active_facts(db: Session, lead_id: int) -> list[LeadFact]:
    stmt = (
        select(LeadFact)
        .where(LeadFact.lead_id == lead_id, LeadFact.status != "superseded")
        .order_by(LeadFact.created_at.desc())
    )
    return list(db.execute(stmt).scalars())


def _by_key(facts: list[LeadFact]) -> dict[str, list[LeadFact]]:
    out: dict[str, list[LeadFact]] = {}
    for fact in facts:
        out.setdefault(fact.key, []).append(fact)
    return out


def record_fact(
    db: Session,
    lead_id: int,
    key: str,
    value: Any,
    *,
    confidence: float = 0.8,
    message_id: int | None = None,
) -> FactWrite:
    """Write a fact, superseding older values and flagging contradictions."""
    key = normalise_key(key)
    value_text = _norm_value(value)
    if not value_text:
        return FactWrite(key, "", "duplicate")

    existing = [
        f
        for f in active_facts(db, lead_id)
        if f.key == key and f.status == "active" and f.confidence >= CONFLICT_THRESHOLD
    ]
    for fact in existing:
        if _same_value(fact.value, value_text):
            fact.confidence = max(fact.confidence, confidence)
            db.commit()
            return FactWrite(key, value_text, "duplicate")

    status = "created"
    # Only a *confident* new fact conflicts with a confident old one. A model's
    # low-confidence guess must not overwrite what the customer clearly told us.
    if existing and confidence >= CONFLICT_THRESHOLD:
        # Keep both rows so the agent can ask "you said ₹1L earlier, and the 450X is
        # ₹1.4L — which matters more?" instead of silently overwriting.
        for fact in existing:
            fact.status = "conflicted"
        status = "conflicted"

    db.add(
        LeadFact(
            lead_id=lead_id,
            key=key,
            value=value_text,
            confidence=confidence,
            source_message_id=message_id,
            status="conflicted" if status == "conflicted" else "active",
        )
    )
    db.commit()
    conflicts = cross_key_conflicts(db, lead_id)
    return FactWrite(key, value_text, status, conflicts)


# Cross-fact contradictions that a single key can't express.
_CONFLICTING_PAIRS = [
    (
        "charging_access",
        {"home", "at home"},
        "parking",
        {"none", "street", "roadside", "no parking"},
    ),
    ("family_use", {"yes", "true"}, "product_interest", {"ather-450-apex"}),
]


def cross_key_conflicts(db: Session, lead_id: int) -> list[str]:
    """Return human-readable contradictions that the agent should clarify."""
    facts = _by_key(active_facts(db, lead_id))
    out: list[str] = []

    for key, values in facts.items():
        distinct = {f.value.lower() for f in values if f.confidence >= CONFLICT_THRESHOLD}
        if len(distinct) > 1:
            shown = ", ".join(f"'{v}'" for v in sorted(distinct))
            out.append(f"{key.replace('_', ' ')}: customer said {shown} at different times")

    def value_of(k: str) -> str | None:
        entries = facts.get(k) or []
        return entries[0].value.lower() if entries else None

    for key_a, values_a, key_b, values_b in _CONFLICTING_PAIRS:
        a, b = value_of(key_a), value_of(key_b)
        if a and b and any(x in a for x in values_a) and any(y in b for y in values_b):
            out.append(
                f"{key_a.replace('_', ' ')} ('{a}') contradicts {key_b.replace('_', ' ')} ('{b}')"
            )

    # Budget vs the scooter they are interested in (catalog price, not a guess).
    budget = _parse_inr(value_of("budget_inr")) if value_of("budget_inr") else None
    interest = value_of("product_interest")
    if budget and interest:
        from app.catalog import get_product

        product = get_product(db, interest)
        if product and budget < product["ex_showroom_inr"] * 0.9:
            out.append(
                f"budget ({inr(budget)}) is below the {product['name']} price "
                f"({inr(product['ex_showroom_inr'])})"
            )
    return out


def _parse_inr(value: str | None) -> float | None:
    if not value:
        return None
    text = value.lower().replace(",", "")
    match = re.search(r"(\d+(?:\.\d+)?)\s*(lakh|lac|l|k)?", text)
    if not match:
        return None
    number = float(match.group(1))
    unit = match.group(2)
    if unit in {"lakh", "lac", "l"}:
        number *= 100_000
    elif unit == "k":
        number *= 1_000
    return number


def resolve_conflict(db: Session, lead_id: int, key: str, chosen_value: str) -> int:
    """Customer confirmed one of the conflicting values; retire the others."""
    key = normalise_key(key)
    retired = 0
    for fact in active_facts(db, lead_id):
        if fact.key != key:
            continue
        if _same_value(fact.value, chosen_value):
            fact.status = "active"
            fact.confidence = 0.95
        else:
            fact.status = "superseded"
            retired += 1
    db.commit()
    return retired


def get_summary(db: Session, lead_id: int) -> str:
    row = db.get(LeadSummary, lead_id)
    return row.rolling_summary if row else ""


def update_summary(db: Session, lead_id: int, summary: str) -> None:
    row = db.get(LeadSummary, lead_id)
    if row is None:
        row = LeadSummary(lead_id=lead_id, rolling_summary=summary)
        db.add(row)
    else:
        row.rolling_summary = summary
        row.updated_at = datetime.now()
    db.commit()


def facts_block(facts: list[LeadFact], conflicts: list[str]) -> str:
    if not facts and not conflicts:
        return "No facts recorded yet."
    by_key = _by_key(facts)
    lines: list[str] = []
    for key in sorted(by_key):
        entries = by_key[key]
        rendered = "; ".join(
            f"{f.value} (confidence {f.confidence:.2f}, {f.status})" for f in entries[:3]
        )
        lines.append(f"- {key.replace('_', ' ')}: {rendered}")
        if len(lines) >= MAX_FACTS_IN_PROMPT:
            break
    if conflicts:
        lines.append("- CONFLICTS TO CLARIFY NATURALLY: " + "; ".join(conflicts))
    return "\n".join(lines)


def open_followups(db: Session, lead_id: int) -> list[FollowUp]:
    stmt = (
        select(FollowUp)
        .where(FollowUp.lead_id == lead_id, FollowUp.status == "pending")
        .order_by(FollowUp.due_at)
    )
    return list(db.execute(stmt).scalars())


def recent_messages(db: Session, conversation_id: int, limit: int = 12) -> list[Message]:
    stmt = (
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id.desc())
        .limit(limit)
    )
    return list(reversed(list(db.execute(stmt).scalars())))


def build_context(
    db: Session, lead: Lead, conversation: Conversation | None, *, history_limit: int = 12
) -> dict[str, Any]:
    """Everything the prompt needs, assembled deterministically."""
    facts = active_facts(db, lead.id)
    conflicts = cross_key_conflicts(db, lead.id)
    history = recent_messages(db, conversation.id, history_limit) if conversation else []
    followups = open_followups(db, lead.id)
    return {
        "lead": lead,
        "facts": facts,
        "facts_block": facts_block(facts, conflicts),
        "conflicts": conflicts,
        "summary": get_summary(db, lead.id),
        "history": history,
        "followups": followups,
        "now_ist": now_ist(),
    }
