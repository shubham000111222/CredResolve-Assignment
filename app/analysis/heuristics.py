"""Deterministic analyser.

Two reasons this exists rather than "just ask the model":
  * every automated report needs numbers even when the provider is down;
  * it is the reference implementation the LLM output is sanity-checked against in
    the evaluation suite.

It is intentionally simple: keyword + regex signals over the transcript.
"""

from __future__ import annotations

import re

from app.analysis.schema import FactCandidate, TurnAnalysis

_POS = {
    "great",
    "love",
    "nice",
    "good",
    "perfect",
    "thanks",
    "thank",
    "awesome",
    "best",
    "sahi",
    "badhiya",
    "accha",
}
# Price objections are recorded as objections, not as sentiment: conflating them made
# the planner escalate every "that's expensive" question.
_NEG = {
    "bad",
    "worst",
    "hate",
    "angry",
    "furious",
    "disappointed",
    "useless",
    "rubbish",
    "pathetic",
    "cheated",
}
_OBJECTION_PATTERNS: dict[str, list[str]] = {
    "price": [
        r"\bexpensive\b",
        r"\bcostly\b",
        r"\btoo much\b",
        r"\bmehnga\b",
        r"\bbudget\b",
        r"\bdiscount\b",
        r"\bpricey\b",
        r"\bafford",
    ],
    "range": [
        r"\brange\b",
        r"\bkm\b.*\b(city|daily|commute)",
        r"\bcharge khatam\b",
        r"\bstranded\b",
    ],
    "charging": [
        r"\bcharging\b",
        r"\bcharger\b",
        r"\bapartment\b",
        r"\bflat\b",
        r"\bsociety\b",
        r"\bsocket\b",
        r"\b(?:can'?t|cannot|no)\s+charg",
        r"\bcharging (?:point|problem|issue)\b",
    ],
    "resale": [r"\bresale\b", r"\bresell\b", r"\bsecond hand\b", r"\bvalue later\b"],
    "service": [r"\bservice\b", r"\brepair\b", r"\bspare\b", r"\bcentre\b", r"\bcenter\b"],
    "competitor": [r"\bola\b", r"\biqube\b", r"\btvs\b", r"\bchetak\b", r"\bbajaj\b"],
    "timing": [r"\bnext month\b", r"\bafter diwali\b", r"\blater\b", r"\bnot now\b", r"\bwait\b"],
    "trust": [r"\bscam\b", r"\btrust\b", r"\bguarantee\b", r"\brefund\b"],
    "subsidy": [r"\bsubsidy\b", r"\bincentive\b", r"\brebate\b"],
}

INTENT_PATTERNS: list[tuple[str, str]] = [
    ("opt_out", r"\b(stop|unsubscribe|mat bhejo|band karo|remove me|do not contact)\b"),
    ("escalation_request", r"\b(manager|complain|human|senior|lawyer|legal)\b"),
    ("callback_request", r"\b(call me|call back|callback)\b"),
    ("discount_request", r"\b(discount|best price|kam karo|offer)\b"),
    ("competitor_comparison", r"\b(ola|iqube|chetak|tvs|compare)\b"),
    ("payment", r"\b(pay|payment|booking amount|upi|token)\b"),
    ("test_ride_request", r"\b(test ?ride|ride|slot|trial)\b"),
    ("booking_request", r"\b(book|confirm|reserve)\b"),
    ("finance_emi", r"\b(emi|finance|loan|instal)\b"),
    ("pricing", r"\b(price|cost|kitna|how much|ex-?showroom|on-?road)\b"),
    ("range_question", r"\b(range|mileage|km)\b"),
    ("charging_question", r"\b(charg|socket|apartment|society)\b"),
    ("warranty_question", r"\b(warrant|battery life|degrad)\b"),
    ("service_question", r"\b(service|repair|maintenance)\b"),
    ("subsidy_question", r"\b(subsidy|incentive|rebate)\b"),
    ("resale_question", r"\b(resale|resell|exchange value)\b"),
    ("exchange_question", r"\b(exchange|old scooter|purani)\b"),
    ("greeting", r"^\s*(hi|hello|hey|namaste)\b"),
]


def classify_intent(text: str) -> str:
    lowered = (text or "").lower()
    for intent, pattern in INTENT_PATTERNS:
        if re.search(pattern, lowered):
            return intent
    return "other"


def score_sentiment(text: str) -> tuple[str, float]:
    words = re.findall(r"[a-zA-Z]+", (text or "").lower())
    pos = sum(1 for w in words if w in _POS)
    neg = sum(1 for w in words if w in _NEG)
    if any(w in text.lower() for w in ("angry", "worst", "scam", "furious")):
        neg += 2
    total = pos + neg
    if total == 0:
        return "neutral", 0.0
    score = round((pos - neg) / total, 2)
    if pos and neg:
        return "mixed", score
    return ("positive" if score > 0 else "negative"), score


def detect_objections(text: str) -> list[str]:
    lowered = (text or "").lower()
    found = [
        cat
        for cat, patterns in _OBJECTION_PATTERNS.items()
        if any(re.search(p, lowered) for p in patterns)
    ]
    return found


_KMR = re.compile(
    r"(\d{1,3})\s*(?:km|kilometres?|kms)\b(?:\s*(?:a|per|every)\s*day|\s*daily)?", re.I
)
_BUDGET = re.compile(r"(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)\s*(lakh|lac|l|k)?\b", re.I)


def extract_facts(text: str) -> list[FactCandidate]:
    lowered = (text or "").lower()
    facts: list[FactCandidate] = []
    km = _KMR.search(lowered)
    if km and 1 <= int(km.group(1)) <= 500:
        facts.append(FactCandidate(key="daily_km", value=f"{km.group(1)} km", confidence=0.85))
    if any(word in lowered for word in ("budget", "afford", "under", "max", "upto", "up to")):
        for match in _BUDGET.finditer(lowered):
            raw, unit = match.group(1), (match.group(2) or "").lower()
            try:
                value = float(raw)
            except ValueError:
                continue
            if unit in {"lakh", "lac", "l"}:
                value *= 100_000
            elif unit == "k":
                value *= 1_000
            if 30_000 <= value <= 400_000:
                facts.append(
                    FactCandidate(key="budget_inr", value=f"₹{int(value):,}", confidence=0.75)
                )
                break
    if "apartment" in lowered or "flat" in lowered or "society" in lowered:
        facts.append(FactCandidate(key="charging_access", value="apartment", confidence=0.8))
    elif "home" in lowered and "charg" in lowered:
        facts.append(FactCandidate(key="charging_access", value="at home", confidence=0.8))
    if "no parking" in lowered or "park on the road" in lowered:
        facts.append(FactCandidate(key="parking", value="no parking available", confidence=0.8))
    if "family" in lowered or "wife" in lowered or "husband" in lowered or "kids" in lowered:
        facts.append(FactCandidate(key="family_use", value="yes", confidence=0.7))
    for product in ("rizta", "450x", "450s", "apex"):
        if product in lowered:
            mapping = {
                "rizta": "rizta-s",
                "450x": "ather-450x",
                "450s": "ather-450s",
                "apex": "ather-450-apex",
            }
            facts.append(
                FactCandidate(key="product_interest", value=mapping[product], confidence=0.85)
            )
            break
    return facts


def summarise(messages: list[dict[str, str]], lead_name: str | None = None) -> str:
    """Three factual sentences — no speculation, no adjectives."""
    inbound = [m["text"] for m in messages if m.get("direction") == "inbound"]
    outbound = [m["text"] for m in messages if m.get("direction") == "outbound"]
    topics = sorted({classify_intent(t) for t in inbound if classify_intent(t) != "other"})
    if not inbound:
        return "No customer messages yet."
    who = lead_name or "The customer"
    first = f"{who} has sent {len(inbound)} message(s); main topics: {', '.join(topics[:4]) or 'general enquiry'}."
    second = (
        f"The agent replied {len(outbound)} time(s)."
        if outbound
        else "The agent has not replied yet."
    )
    return f"{first} {second} Latest customer message: {inbound[-1][:180]}"


def analyse_heuristically(
    messages: list[dict[str, str]],
    *,
    lead_name: str | None = None,
    has_booking: bool = False,
    has_payment: bool = False,
    opted_out: bool = False,
    escalated: bool = False,
) -> TurnAnalysis:
    inbound = [m["text"] for m in messages if m.get("direction") == "inbound"]
    last = inbound[-1] if inbound else ""
    combined = " ".join(inbound)
    sentiment, sentiment_score = score_sentiment(combined)
    objections = detect_objections(combined)
    facts = extract_facts(combined)
    intent = classify_intent(last)

    if opted_out:
        disposition, loss = "Opted Out", "opted_out"
    elif has_payment:
        disposition, loss = "Booking Paid", None
    elif has_booking:
        disposition, loss = "Test Ride Booked", None
    elif escalated:
        disposition, loss = "Needs Human", None
    elif "competitor" in objections or intent == "test_ride_request":
        disposition, loss = "Interested-Follow-up", None
    elif not inbound:
        disposition, loss = "No Response", "no_response"
    elif "price" in objections and any(
        w in combined.lower() for w in ("not interested", "too expensive", "won't buy")
    ):
        disposition, loss = "Not Interested-Price", "price"
    else:
        disposition, loss = "Interested-Follow-up", None

    return TurnAnalysis(
        intent=intent,
        sentiment=sentiment,
        sentiment_score=sentiment_score,
        objection_categories=objections,
        objections=[f"Customer raised {c} concerns" for c in objections],
        facts=facts,
        qualification={
            "need": "stated" if facts else "unknown",
            "budget": next((f.value for f in facts if f.key == "budget_inr"), "unknown"),
            "authority": "unknown",
            "timeline": "unknown",
        },
        disposition=disposition,
        loss_reason=loss,
        next_best_action="book_test_ride" if disposition == "Interested-Follow-up" else "none",
        summary=summarise(messages, lead_name),
        source="heuristic",
    )
