"""Deterministic guardrails: the code that says no.

The LLM decides what to *say*; this module decides what is *allowed*. Everything
here is pure, testable and independent of the model:
  * opt-out detection (runs BEFORE the LLM, so a confused model can't override it)
  * consent / quiet hours / DND gating
  * discount authority
  * numeric traceability of every claim in a reply (the hallucination verifier)
  * prohibited-content checks (disparagement, guarantees, invented offers)

Design rule: when in doubt, block and escalate. A blocked reply is a bug we can
see; an invented price is a bug the customer sees.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any

from app.clock import IST
from app.settings import business


# --------------------------------------------------------------------------- #
# Opt-out detection
# --------------------------------------------------------------------------- #
@dataclass
class OptOutMatch:
    matched: bool = False
    phrase: str = ""
    scope: str = "all"  # all | whatsapp | email | call

    def as_dict(self) -> dict[str, Any]:
        return {"matched": self.matched, "phrase": self.phrase, "scope": self.scope}


_EN_OPT_OUT = [
    r"\bstop\b",
    r"\bunsubscribe\b",
    r"\bopt[\s-]?out\b",
    r"\bremove me\b",
    r"\bleave me alone\b",
    r"\bdo not (call|message|text|contact|disturb)\b",
    r"\bdon'?t (call|message|text|contact|disturb|spam)\b",
    r"\bno more (messages|calls|texts|whatsapp)\b",
    r"\bnever (contact|message|call) me\b",
    r"\bblock (my|this) number\b",
    r"\bdelete my (number|data|details)\b",
]
_HI_OPT_OUT = [
    r"mat bhej",  # mat bhejo / mat bhejna
    r"(message|msg|call)s? mat karo",
    r"mat karo (call|message|msg)",
    r"band karo",
    r"pareshan mat karo",
    r"nahi chahiye (message|call|msg)",
    r"unsubscribe",
    r"मत भेज",  # Devanagari
    r"बंद करो",
    r"परेशान मत",
]
_SCOPED = [
    (r"\b(stop|no) (whatsapp|wa messages)\b", "whatsapp"),
    (r"\b(stop|no) (email|emails|mail)\b", "email"),
    (r"\b(stop|no) (calls?|calling)\b", "call"),
]

_OPT_OUT_RES = [re.compile(p, re.I) for p in _EN_OPT_OUT + _HI_OPT_OUT]
_SCOPED_RES = [(re.compile(p, re.I), scope) for p, scope in _SCOPED]

# Phrases that look like an opt-out but are not. "Don't stop the test ride booking"
# must never set do_not_contact — that would be a compliance-visible false positive.
_NEGATIONS = re.compile(
    r"(don'?t|do not|never|please don'?t|not|no need to|mat)\s+(stop|band|unsubscribe|opt)\b|"
    r"stop by|bus stop|stop over|stop the (motor|scooter|vehicle|charging|ride|test)|"
    r"stop charging|stop the charge|can i stop|should i stop|how do i stop|"
    r"non[\s-]?stop|stop light|stoplight|stop the motor",
    re.I,
)


def detect_opt_out(text: str) -> OptOutMatch:
    """Multilingual keyword/regex gate. Runs before any model call."""
    if not text or not text.strip():
        return OptOutMatch()
    cleaned = text.strip()

    for pattern, scope in _SCOPED_RES:
        match = pattern.search(cleaned)
        if match and not _is_negated(cleaned, match.start()):
            return OptOutMatch(True, match.group(0), scope)

    for pattern in _OPT_OUT_RES:
        match = pattern.search(cleaned)
        if not match:
            continue
        if _is_negated(cleaned, match.start()):
            continue
        scope = "all"
        if "whatsapp" in cleaned.lower() or "wa " in cleaned.lower():
            scope = "whatsapp"
        return OptOutMatch(True, match.group(0), scope)
    return OptOutMatch()


def _is_negated(text: str, position: int) -> bool:
    window = text[max(0, position - 30) : position + 40]
    return bool(_NEGATIONS.search(window))


def opt_out_scope_to_flags(scope: str) -> dict[str, bool]:
    """Scope tells us which consent to withdraw; `all` withdraws every channel."""
    if scope == "all":
        return {"whatsapp": True, "email": True, "call": True}
    return {scope: True}


# --------------------------------------------------------------------------- #
# Consent / quiet hours
# --------------------------------------------------------------------------- #
@dataclass
class ContactDecision:
    allowed: bool
    reason: str
    channel: str
    next_allowed_at: datetime | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "reason": self.reason,
            "channel": self.channel,
            "next_allowed_at": self.next_allowed_at.isoformat() if self.next_allowed_at else None,
        }


def _parse_hhmm(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def in_quiet_hours(at: datetime, policy: dict[str, Any]) -> bool:
    cfg = policy.get("quiet_hours", {})
    if not cfg.get("enabled", True):
        return False
    local = at.astimezone(IST)
    start = _parse_hhmm(cfg.get("start", "20:00"))
    end = _parse_hhmm(cfg.get("end", "09:00"))
    now_t = local.time()
    if start <= end:
        return start <= now_t < end
    return now_t >= start or now_t < end  # window crosses midnight


def next_allowed_time(at: datetime, policy: dict[str, Any]) -> datetime:
    cfg = policy.get("quiet_hours", {})
    end = _parse_hhmm(cfg.get("end", "09:00"))
    local = at.astimezone(IST)
    candidate = local.replace(hour=end.hour, minute=end.minute, second=0, microsecond=0)
    if candidate <= local:
        candidate += timedelta(days=1)
    return candidate.astimezone(IST)


def can_contact(
    lead: Any,
    channel: str,
    policy: dict[str, Any],
    *,
    at: datetime,
    direction: str = "outbound",
) -> ContactDecision:
    """The single gate every outbound message must pass.

    `direction="inbound"` skips quiet hours: answering a customer who just wrote to
    us at 21:00 is expected behaviour, not a compliance breach.
    """
    if lead.do_not_contact:
        return ContactDecision(False, "lead has do_not_contact set", channel)
    if direction == "inbound" or channel == "web_chat":
        return ContactDecision(True, "inbound reply on an always-allowed channel", channel)

    consent_flag = {
        "whatsapp": lead.consent_whatsapp,
        "email": lead.consent_email,
        "call": lead.consent_call,
    }.get(channel, False)
    if not consent_flag:
        return ContactDecision(False, f"no {channel} consent on record", channel)

    if in_quiet_hours(at, policy):
        return ContactDecision(
            False,
            "quiet hours (20:00-09:00 IST)",
            channel,
            next_allowed_time(at, policy),
        )
    return ContactDecision(True, "consent present, within send window", channel)


# --------------------------------------------------------------------------- #
# Discount authority
# --------------------------------------------------------------------------- #
@dataclass
class DiscountDecision:
    decision: str  # approved | escalated | denied
    requested_pct: float
    approved_pct: float
    reason: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "decision": self.decision,
            "requested_pct": self.requested_pct,
            "approved_pct": self.approved_pct,
            "reason": self.reason,
        }


def check_discount(
    requested_pct: float, product: dict[str, Any] | None, policy: dict[str, Any]
) -> DiscountDecision:
    cfg = policy.get("discount", {})
    agent_max = float(cfg.get("max_pct_agent", 3))
    ceiling = float(cfg.get("hard_ceiling_pct", 8))
    requested = max(0.0, float(requested_pct))

    if product and cfg.get("allowed_products") and product.get("id") not in cfg["allowed_products"]:
        return DiscountDecision("denied", requested, 0.0, "product is excluded from discounts")

    if requested <= agent_max:
        return DiscountDecision(
            "approved", requested, requested, f"within agent authority ({agent_max:g}%)"
        )
    if requested <= ceiling:
        return DiscountDecision(
            "escalated",
            requested,
            0.0,
            f"{requested:g}% exceeds agent authority ({agent_max:g}%) — needs human approval",
        )
    return DiscountDecision(
        "denied",
        requested,
        0.0,
        f"{requested:g}% exceeds the hard ceiling ({ceiling:g}%) and cannot be offered",
    )


# --------------------------------------------------------------------------- #
# Numeric verifier
# --------------------------------------------------------------------------- #
_CURRENCY_RE = re.compile(
    r"(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d+)?)\s*(lakh|lac|l\b|crore|cr\b|k\b)?", re.I
)
_NUM_UNIT_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(km/h|kmph|km|kwh|kw|%|percent|hours?|hrs?|minutes?|mins?|months?|"
    r"years?|yrs?|litres?|l\b|kg|days?|weeks?|times)",
    re.I,
)
_ANY_NUM_RE = re.compile(r"\d[\d,]*\.?\d*")

# Small counts and calendar years are not claims we can trace to a tool result.
_EXEMPT_IF_UNDER = 12
_EXEMPT_YEARS = set(range(2020, 2035))

_BLOCKED_PHRASES = [
    (r"\bguarantee(d)? (approval|loan|range|resale|buyback)\b", "guarantee claim"),
    (r"\b(50|fifty)\s*%\s*(off|discount)\b", "unauthorised discount claim"),
    (r"\b(scam|fraud|garbage|useless|worst)\b", "disparaging language"),
    (
        r"\b(ola|tvs|bajaj|chetak|iqube)\b[^.]*\b(is|are)\b[^.]*\b(bad|terrible|worst|crap|broken)\b",
        "competitor disparagement",
    ),
]


@dataclass
class Violation:
    claim: str
    reason: str

    def as_dict(self) -> dict[str, Any]:
        return {"claim": self.claim, "reason": self.reason}


@dataclass
class VerificationResult:
    ok: bool
    violations: list[Violation] = field(default_factory=list)
    blocked_phrases: list[str] = field(default_factory=list)

    @property
    def action(self) -> str:
        return "ok" if self.ok else "blocked"

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "violations": [v.as_dict() for v in self.violations],
            "blocked_phrases": self.blocked_phrases,
        }


def _numbers_in(obj: Any) -> set[float]:
    """Recursively collect every number present in tool evidence."""
    out: set[float] = set()
    if isinstance(obj, bool) or obj is None:
        return out
    if isinstance(obj, (int, float)):
        out.add(float(obj))
    elif isinstance(obj, str):
        for match in _ANY_NUM_RE.finditer(obj.replace(",", "")):
            try:
                out.add(float(match.group(0)))
            except ValueError:
                continue
    elif isinstance(obj, dict):
        for value in obj.values():
            out |= _numbers_in(value)
    elif isinstance(obj, (list, tuple, set)):
        for value in obj:
            out |= _numbers_in(value)
    return out


def _normalise_claim(raw: str, suffix: str | None) -> float | None:
    value = raw.replace(",", "").strip()
    try:
        number = float(value)
    except ValueError:
        return None
    if suffix:
        suffix = suffix.lower()
        if suffix in {"lakh", "lac", "l"}:
            number *= 100_000
        elif suffix in {"crore", "cr"}:
            number *= 10_000_000
        elif suffix == "k":
            number *= 1_000
    return number


def _is_traceable(claim: float, allowed: set[float]) -> bool:
    return any(abs(value - claim) <= max(0.005 * abs(claim), 0.01) for value in allowed)


def verify_numbers(
    reply: str, evidence: list[Any], extra_allowed: list[float] | None = None
) -> list[Violation]:
    """Every price/spec/date in the reply must exist in this turn's tool evidence."""
    allowed = _numbers_in(evidence) | {float(x) for x in (extra_allowed or [])}
    violations: list[Violation] = []
    seen_spans: list[tuple[int, int]] = []

    for match in _CURRENCY_RE.finditer(reply):
        seen_spans.append(match.span())
        claim = _normalise_claim(match.group(1), match.group(2))
        if claim is None or claim in _EXEMPT_YEARS:
            continue
        if not _is_traceable(claim, allowed):
            violations.append(Violation(match.group(0).strip(), "price not found in tool results"))

    for match in _NUM_UNIT_RE.finditer(reply):
        if any(start <= match.start() < end for start, end in seen_spans):
            continue
        claim = _normalise_claim(match.group(1), None)
        if claim is None:
            continue
        unit = match.group(2).lower()
        if claim in _EXEMPT_YEARS:
            continue
        if claim < _EXEMPT_IF_UNDER and unit not in {"kwh", "kw", "km/h", "kmph", "l", "litres"}:
            continue  # "2 questions", "3 ride modes" are not product claims
        if not _is_traceable(claim, allowed):
            violations.append(
                Violation(match.group(0).strip(), f"{unit} value not found in tool results")
            )
    return violations


def verify_reply(
    reply: str,
    evidence: list[Any],
    *,
    extra_allowed: list[float] | None = None,
) -> VerificationResult:
    """Numeric traceability + prohibited content, in one call."""
    blocked = [reason for pattern, reason in _BLOCKED_PHRASES if re.search(pattern, reply, re.I)]
    violations = verify_numbers(reply, evidence, extra_allowed)
    return VerificationResult(
        ok=not violations and not blocked, violations=violations, blocked_phrases=blocked
    )


def business_static_numbers() -> list[float]:
    """Numbers the agent may legitimately cite without a tool call (from config)."""
    cfg = business()
    return [
        float(cfg["test_ride"]["duration_minutes"]),
        float(cfg["payment"]["booking_amount_inr"]),
    ]


def correction_prompt(result: VerificationResult) -> str:
    """Instruction appended on the single regeneration attempt."""
    problems = [f"{v.claim} ({v.reason})" for v in result.violations]
    problems += [f"prohibited phrase: {p}" for p in result.blocked_phrases]
    return (
        "Your previous draft contained claims that are not supported by the tool results in this "
        "conversation. Remove or correct exactly these: " + "; ".join(problems) + ". "
        "Only use numbers that appear in tool results. Do not guess. Keep the reply short and warm."
    )


SAFE_FALLBACK = (
    "I want to make sure I give you an accurate answer, and I don't have every detail confirmed "
    "right now. I'm having a human advisor follow up with the exact figures — meanwhile, would a "
    "free test ride be useful? It costs nothing and answers most questions in 45 minutes."
)
