"""Deterministic offline stand-in for the chat model.

IMPORTANT: this is a **test double**, not the product. With a real API key the
orchestrator uses gpt-4o-mini (see config/models.yaml) and this file is never
reached. It exists so that:
  * CI and `docker compose up` work with zero credentials,
  * the evaluation harness can be exercised deterministically,
  * a reviewer can run the full journey offline and still see tool calls, guardrails
    and a real booking row.

It is deliberately simple: keyword intent -> one tool call -> templated final answer
grounded in the tool result. It never invents a number, which means it also passes
the numeric verifier — that is a property of the design, not luck.
"""

from __future__ import annotations

import json
import re
from typing import Any

from app.settings import business

Message = dict[str, Any]

PRODUCT_ALIASES: list[tuple[str, str]] = [
    ("rizta s", "rizta-s"),
    ("rizta z", "rizta-z"),
    ("rizta", "rizta-s"),
    ("450 apex", "ather-450-apex"),
    ("apex", "ather-450-apex"),
    ("450x", "ather-450x"),
    ("450 x", "ather-450x"),
    ("450s", "ather-450s"),
    ("450 s", "ather-450s"),
]

GREETING_RE = re.compile(
    r"^\s*(hi|hii|hello|hey|namaste|namaskara|good\s+(morning|evening))\b", re.I
)
PRICE_RE = re.compile(
    r"\b(price|cost|costly|expensive|pricey|budget|lakh|kitna|kitne|how much|ex-?showroom|on-?road)\b",
    re.I,
)
EMI_RE = re.compile(r"\b(emi|finance|loan|monthly|instal?lment|down ?payment)\b", re.I)
RANGE_RE = re.compile(r"\b(range|km per|mileage|kitna chalti|charge last)\b", re.I)
# A named product plus any of these words is a catalogue question, not a KB question: the
# catalogue holds the number, so ask it (get_product) instead of retrieving prose about it.
FACT_RE = re.compile(
    r"\b(top ?speed|speed|battery|kwh|storage|boot|acceleration|0-40|warrant|charge|charging)\b",
    re.I,
)
PLAN_RE = re.compile(
    r"\b(extended warrant(y)?|battery protection|service pack|service plan|accessor(y|ies)?|"
    r"fast charger|top box|plan)\b",
    re.I,
)
_PLAN_GUESSES = (
    ("extended warrant", "extended warranty"),
    ("battery protection", "battery protection"),
    ("service pack", "service pack"),
    ("service plan", "service pack"),
    ("fast charger", "fast charger"),
    ("top box", "top box"),
)


def _plan_guess(text: str) -> str | None:
    """The plan the customer is asking about, as a phrase the catalogue can match."""
    lowered = text.lower()
    for needle, canonical in _PLAN_GUESSES:
        if needle in lowered:
            return canonical
    return None


CHARGE_RE = re.compile(r"\b(charg|apartment|flat|society|socket|plug)\b", re.I)
WARRANTY_RE = re.compile(r"\b(warrant(y|ies)?|guarantee|battery life|degrad|replace)\b", re.I)
SERVICE_RE = re.compile(r"\b(service|repair|centre|center|maintenance)\b", re.I)
SUBSIDY_RE = re.compile(r"\b(subsidy|incentive|rebate|fame)\b", re.I)
RESALE_RE = re.compile(r"\b(resale|resell|second hand|exchange value)\b", re.I)
EXCHANGE_RE = re.compile(r"\b(exchange|old scooter|purani)\b", re.I)
TESTRIDE_RE = re.compile(r"\b(test ?ride|test-ride|trial|try it|book.*ride|slot)\b", re.I)
BOOKING_RE = re.compile(r"\b(book|confirm|yes|haan|ha|ok|okay|sure|done|reserve)\b", re.I)
# Asking for a ride, as opposed to merely agreeing with something: "book it", "reserve a slot".
# BOOKING_RE cannot be used for this — it contains "confirm" and "yes", so "confirm the 0% loan,
# no paperwork" read as a booking request and the agent tried to book a test ride.
_BOOK_INTENT_RE = re.compile(r"\b(book|books|booking|reserve|slot|test ride)\b", re.I)
# Only a short, clearly affirmative message counts as accepting an offered slot.
_AFFIRM_RE = re.compile(
    r"^\s*(yes|yeah|yep|ok|okay|sure|haan|ha|confirm|book it|done|that works|works)\b|"
    r"\b(10|11|12|3|4|5|6)\s*(am|pm)\b.*\b(works|ok|fine|good)\b|"
    r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|"
    r"morning|afternoon|evening)\b.*\b(works|ok|fine|good|book|let'?s do)\b|"
    r"\b(first|second|1st|2nd) (one|slot)\b|"
    r"\b(that|this|it) works\b|\bsounds good\b|\bgo ahead\b|\bplease book\b",
    re.I,
)
DISCOUNT_RE = re.compile(
    r"\b(discount|off|kam|reduce|deal|best price|better (price|rate|deal)|bulk|"
    r"five units|negotiat)\b",
    re.I,
)
COMPETITOR_RE = re.compile(r"\b(ola|iqube|tvs|chetak|bajaj|competitor|compare)\b", re.I)
ESCALATE_RE = re.compile(r"\b(complain|manager|human|senior|angry|lawyer|legal|refund)\b", re.I)
CALLBACK_RE = re.compile(r"\b(call me|call back|callback|phone me)\b", re.I)
DEFERRAL_RE = re.compile(
    r"\b(think (about it|it over)|let me think|not now|maybe later|later|get back to you|"
    r"no thanks|not interested|i'?ll decide)\b",
    re.I,
)
RECALL_RE = re.compile(
    r"\b(what did we decide|last week|last time|remember|recall|what were we)\b", re.I
)
PAY_RE = re.compile(r"\b(pay|payment|booking amount|token amount|upi)\b", re.I)
TIME_RE = re.compile(
    r"\b(tomorrow|today|weekend|saturday|sunday|monday|tuesday|wednesday|thursday|friday|"
    r"morning|evening|afternoon|\d{1,2}\s*(am|pm|:))\b",
    re.I,
)


_DAY_NAMES = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _lead_block(messages: list[Any]) -> str:
    """The lead line of the system prompt, which carries the customer's city."""
    for message in messages[:1]:
        content = str(
            message.get("content") if isinstance(message, dict) else getattr(message, "content", "")
        )
        for line in content.splitlines():
            if line.startswith("Name:") and "City:" in line:
                return line
    return ""


def _city_from(text: str) -> str | None:
    """A city we actually run test rides in, if the message names one."""
    lowered = (text or "").lower()
    for city in business()["test_ride"]["cities"]:
        if str(city).lower() in lowered:
            return str(city)
    return None


def _requested_day(text: str) -> str | None:
    """The weekday a message asks for, if it names one ("this Saturday", "Sunday morning")."""
    lowered = (text or "").lower()
    for day in _DAY_NAMES:
        if day in lowered:
            return day
    return None


def _slot_day(iso: str | None) -> str | None:
    if not iso:
        return None
    try:
        from datetime import datetime

        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).strftime("%A").lower()
    except ValueError:
        return None


def _product_from(text: str) -> str | None:
    """The product a message is *about*, not merely the first one it happens to name.

    "I'm comparing the 450X and the Rizta — what does the 450X cost?" is a question about the
    450X. Ranking by how often a product is mentioned, then by where it first appears, keeps
    the answer on the thing being asked about instead of the first alias in the table.
    """
    lowered = text.lower()
    best: tuple[int, int, int, str] | None = None
    for alias, pid in PRODUCT_ALIASES:
        position = lowered.find(alias)
        if position == -1:
            continue
        # Rank: most mentions, then earliest, then the *longest* alias — "Rizta Z" must beat the
        # plain "Rizta" that is a prefix of it, or the answer describes the wrong variant.
        rank = (-lowered.count(alias), position, -len(alias), pid)
        if best is None or rank < best:
            best = rank
    return best[3] if best else None


def _inr(value: Any) -> str:
    try:
        n = int(float(value))
    except (TypeError, ValueError):
        return "₹—"
    s = str(n)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = ",".join([head[max(0, i - 2) : i] for i in range(len(head), 0, -2)][::-1])
        s = f"{head},{tail}"
    return f"₹{s}"


def _plain(text: str, limit: int = 420) -> str:
    """Turn a KB chunk into prose: drop tables/heading noise, keep the first points."""
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("|") or stripped.startswith("#"):
            continue
        stripped = re.sub(r"^[-*]\s+", "", stripped)
        stripped = stripped.replace("**", "").replace("__", "")
        lines.append(stripped)
        if sum(len(x) for x in lines) > limit:
            break
    out = " ".join(lines)
    if len(out) > limit:
        out = out[:limit].rsplit(" ", 1)[0] + "…"
    return out


class MockPolicy:
    """Rule-based responder used only when no real provider key is configured."""

    def respond(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]],
        response_format: dict[str, Any] | None = None,
    ) -> tuple[str, list[Any]]:
        from app.agent.llm import ToolCallRequest

        if response_format:  # structured purposes are handled by module-level fallbacks
            return json.dumps({"mock": True}), []

        tool_names = {t.get("name") for t in tools}
        user_text = self._last_user_text(messages)
        results = self._tool_results_since_user(messages)
        product = _product_from(user_text)

        if results:
            last = results[-1]
            # A slot list was just produced and the customer accepted it: book now.
            if (
                last.get("tool") == "check_test_ride_slots"
                and last.get("ok")
                and _AFFIRM_RE.search(user_text)
            ):
                offered = (last.get("data") or {}).get("slots") or []
                if offered:
                    slot = self._choose_slot(offered, user_text)
                    return "", [
                        ToolCallRequest(
                            id=f"mock-{len(messages)}-book",
                            name="book_test_ride",
                            arguments={
                                "product_id": product
                                or self._product_from_history(messages)
                                or "ather-450x",
                                "slot": slot["start"],
                                "location": slot["location"],
                            },
                        )
                    ]
            return self._finalise(messages, results), []

        available = len(messages)

        # A slot list was already offered and the customer is now accepting it.
        offered = self._slots_from_history(messages)
        if offered and _AFFIRM_RE.search(user_text) and not COMPETITOR_RE.search(user_text):
            slot = self._choose_slot(offered, user_text)
            return (
                "",
                [
                    ToolCallRequest(
                        id=f"mock-{available}-book",
                        name="book_test_ride",
                        arguments={
                            "product_id": product
                            or self._product_from_history(messages)
                            or "ather-450x",
                            "slot": slot["start"],
                            "location": slot["location"],
                        },
                    )
                ],
            )

        def call(name: str, args: dict[str, Any]) -> tuple[str, list[Any]]:
            if name not in tool_names:
                return self._plain_reply(user_text), []
            return "", [ToolCallRequest(id=f"mock-{available}-{name}", name=name, arguments=args)]

        # The customer's city beats the default, and so does the city on their lead: "a test ride
        # this Saturday in Kochi" asked about Kochi, and answering with Bengaluru slots is a wrong
        # answer, not a helpful default. The lead's city is the second-best guess when the message
        # itself is just "the first one works".
        default_city = (
            _city_from(user_text)
            or _city_from(_lead_block(messages))
            or business()["brand"]["default_city"]
        )

        if RECALL_RE.search(user_text):
            return self._recall_reply(messages), []
        if DISCOUNT_RE.search(user_text) and not COMPETITOR_RE.search(user_text):
            return call(
                "request_discount",
                {
                    "product_id": product or "ather-450x",
                    "percent": 10.0,
                    "justification": "Customer asked for a better price in chat.",
                },
            )
        if ESCALATE_RE.search(user_text):
            return call(
                "escalate_to_human",
                {
                    "reason": "explicit_request",
                    "severity": "high" if "angry" in user_text.lower() else "medium",
                    "summary": user_text[:200],
                },
            )
        if CALLBACK_RE.search(user_text):
            return call(
                "schedule_callback",
                {"when": "tomorrow 11:00", "channel": "call", "reason": user_text[:120]},
            )
        if COMPETITOR_RE.search(user_text):
            name = next((n for n in ("ola", "iqube", "chetak") if n in user_text.lower()), "ola")
            return call("get_competitor_info", {"name": name})
        # "how much is the booking amount, and is it refundable?" is a policy question,
        # not a request to pay.
        if "booking" in user_text.lower() and (
            PRICE_RE.search(user_text) or "refund" in user_text.lower()
        ):
            return call(
                "search_kb",
                {"query": "booking amount refund", "doc": "finance-emi"},
            )
        if "guarantee" in user_text.lower():
            return call(
                "search_kb",
                {"query": "never promise resale buyback value", "doc": "what-we-never-promise"},
            )
        if PAY_RE.search(user_text) and "booking" in user_text.lower():
            booking_id = self._last_booking_id(messages) or self._booking_id_from_text(messages)
            if booking_id:
                return call("create_payment_link", {"booking_id": booking_id})
            return (
                "I don't have a confirmed booking on this chat yet — shall I book a test ride "
                "first? The booking amount only applies once a booking exists.",
                [],
            )
        # Accepting an offered time ("yes, 10 am works", "the first one works, book it please")
        # means: fetch slots, then the next step books the chosen one. The slots have to be
        # re-fetched because the offer was text in the reply, not a replayed tool result.
        if _AFFIRM_RE.search(user_text) and (
            TIME_RE.search(user_text)
            or _BOOK_INTENT_RE.search(user_text)
            or len(user_text.split()) <= 4
        ):
            return call(
                "check_test_ride_slots", {"city": default_city, "date_range": "next_3_days"}
            )
        if TESTRIDE_RE.search(user_text) and (
            TIME_RE.search(user_text) or BOOKING_RE.search(user_text)
        ):
            if results_slots := self._slots_from_history(messages):
                slot = results_slots[0]
                return call(
                    "book_test_ride",
                    {
                        "product_id": product
                        or self._product_from_history(messages)
                        or "ather-450x",
                        "slot": slot["start"],
                        "location": slot["location"],
                    },
                )
            return call(
                "check_test_ride_slots",
                {"city": default_city, "date_range": "next_3_days"},
            )
        # "does the test ride cost anything?" is a process question, not a price question.
        if TESTRIDE_RE.search(user_text) and PRICE_RE.search(user_text):
            return call("search_kb", {"query": "test ride process duration what to expect"})
        if PLAN_RE.search(user_text):
            guess = _plan_guess(user_text)
            return call("get_plan", {"plan_id": guess} if guess else {"kind": "plan"})
        if EMI_RE.search(user_text):
            return call(
                "estimate_emi",
                {"product_id": product or "ather-450x", "down_payment": None, "tenure_months": 36},
            )
        if PRICE_RE.search(user_text):
            return call("get_product", {"product_id": product or "ather-450x"})
        if RANGE_RE.search(user_text) and product:
            # "range of the Rizta" is a product question, not a policy question.
            return call("get_product", {"product_id": product})
        if RANGE_RE.search(user_text):
            return call("search_kb", {"query": "real world range what to expect"})
        if FACT_RE.search(user_text) and product:
            return call("get_product", {"product_id": product})
        if CHARGE_RE.search(user_text):
            return call("search_kb", {"query": "charging at home and in apartments"})
        if WARRANTY_RE.search(user_text):
            return call("search_kb", {"query": "warranty and battery life"})
        if SERVICE_RE.search(user_text):
            return call("search_kb", {"query": "service network and ownership"})
        if SUBSIDY_RE.search(user_text):
            return call("search_kb", {"query": "EV subsidies incentives FAQ"})
        if EXCHANGE_RE.search(user_text):
            return call("search_kb", {"query": "exchange and old vehicle buyback"})
        if RESALE_RE.search(user_text):
            return call("search_kb", {"query": "resale value"})
        if TESTRIDE_RE.search(user_text):
            return call(
                "check_test_ride_slots",
                {"city": default_city, "date_range": "next_3_days"},
            )
        if DEFERRAL_RE.search(user_text):
            return self._plain_reply(user_text), []
        if GREETING_RE.search(user_text) or len(user_text.split()) <= 3:
            return self._plain_reply(user_text), []
        # Unrecognised: qualify rather than guess.
        return (
            "Happy to help. So I point you at the right scooter: roughly how many km do you "
            "ride in a day, and where will you park and charge it?",
            [],
        )

    # -- helpers ------------------------------------------------------------
    @staticmethod
    def _last_user_text(messages: list[Message]) -> str:
        for message in reversed(messages):
            if message.get("role") == "user":
                return str(message.get("content") or "")
        return ""

    @staticmethod
    def _tool_results_since_user(messages: list[Message]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for message in reversed(messages):
            if message.get("role") == "user":
                break
            if message.get("role") == "tool":
                try:
                    out.append(json.loads(message.get("content") or "{}"))
                except json.JSONDecodeError:
                    out.append({"ok": False, "error": {"message": "unreadable tool output"}})
        return list(reversed(out))

    @staticmethod
    def _all_tool_results(messages: list[Message]) -> list[dict[str, Any]]:
        parsed = []
        for message in messages:
            if message.get("role") == "tool":
                try:
                    parsed.append(json.loads(message.get("content") or "{}"))
                except json.JSONDecodeError:
                    continue
        return parsed

    def _slots_from_history(self, messages: list[Message]) -> list[dict[str, Any]]:
        for result in reversed(self._all_tool_results(messages)):
            data = result.get("data") or {}
            if isinstance(data, dict) and data.get("slots"):
                return data["slots"]
        return []

    def _last_booking_id(self, messages: list[Message]) -> int | None:
        for result in reversed(self._all_tool_results(messages)):
            data = result.get("data") or {}
            if isinstance(data, dict) and data.get("booking_id"):
                return int(data["booking_id"])
        return None

    @staticmethod
    def _choose_slot(slots: list[dict[str, Any]], text: str) -> dict[str, Any]:
        lowered = text.lower()
        day_names = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
        wanted_day = next((name for name in day_names if name in lowered), None)
        if wanted_day:
            for slot in slots:
                try:
                    from datetime import datetime

                    if datetime.fromisoformat(slot["start"]).strftime("%A").lower() == wanted_day:
                        return slot
                except (KeyError, ValueError):
                    continue
        match = re.search(r"\b(\d{1,2})\s*(am|pm)\b", text.lower())
        if match:
            hour = int(match.group(1)) % 12 + (12 if match.group(2) == "pm" else 0)
            for slot in slots:
                try:
                    from datetime import datetime

                    if datetime.fromisoformat(slot["start"]).hour == hour:
                        return slot
                except (KeyError, ValueError):
                    continue
        return slots[0]

    @staticmethod
    def _booking_id_from_text(messages: list[Message]) -> int | None:
        for message in reversed(messages):
            match = re.search(r"booking #(\d+)", str(message.get("content") or ""), re.I)
            if match:
                return int(match.group(1))
        return None

    def _product_from_history(self, messages: list[Message]) -> str | None:
        for message in reversed(messages):
            content = str(message.get("content") or "")
            pid = _product_from(content)
            if pid:
                return pid
        return None

    def _recall_reply(self, messages: list[Any]) -> str:
        """Returning-customer double: use the facts the prompt actually carried."""
        joined = " ".join(
            str(
                getattr(message, "content", message.get("content", ""))
                if isinstance(message, dict)
                else getattr(message, "content", message)
            )
            for message in messages
        ).lower()
        product = "450X" if "450x" in joined else ("Rizta" if "rizta" in joined else None)
        bits = []
        if product:
            bits.append(f"the Ather {product}")
        if "activa" in joined or "exchange" in joined:
            bits.append("the exchange for your old Activa")
        km = re.search(r"(\d{1,3})\s*km", joined)
        if km:
            bits.append(f"about {km.group(1)} km a day")
        detail = ", ".join(bits) or "your earlier questions"
        return (
            f"Last time we spoke we were on {detail} — nothing was finalised yet. "
            f"Shall I check test-ride slots for the {product or 'scooter'}?"
        )

    def _plain_reply(self, user_text: str) -> str:
        if DEFERRAL_RE.search(user_text):
            return (
                "No pressure at all — I won't keep pushing. If it helps, I can send one short "
                "follow-up with the EMI for the variant you're considering, and a free test ride "
                "is there whenever you want it (45 minutes, nothing to sign). Say the word either "
                "way and I'll do exactly that."
            )
        if GREETING_RE.search(user_text):
            return (
                "Hi! I'm Aria, Ather's AI sales assistant. I can explain the range, "
                "charging, pricing and finance, and book you a free test ride. "
                "How many km do you ride in a typical day?"
            )
        return (
            "Got it. To recommend the right scooter, roughly how many km do you ride a day, "
            "and will you be able to charge where you park?"
        )

    # -- final answer grounded in tool output --------------------------------
    # When several tools ran, answer from the one that decides the turn.
    _TOOL_PRIORITY = [
        "book_test_ride",
        "create_payment_link",
        "escalate_to_human",
        "request_discount",
        "check_test_ride_slots",
        "estimate_emi",
        "get_product",
        "get_competitor_info",
        "schedule_callback",
        "search_kb",
    ]

    @staticmethod
    def _best_chunk(chunks: list[dict[str, Any]], question: str) -> dict[str, Any] | None:
        """Quote the chunk that answers the question, not the one the vector liked most.

        Reranking the handful of retrieved chunks on word overlap is cheap and fixes the
        common failure where the top chunk is on-topic for the *document* but not for the
        *question* (e.g. the EMI formula instead of the booking amount).
        """
        if not chunks:
            return None
        words = set(re.findall(r"[a-z]{4,}", (question or "").lower()))
        if not words:
            return chunks[0]
        scored = [
            (len(words & set(re.findall(r"[a-z]{4,}", str(chunk.get("text", "")).lower()))), chunk)
            for chunk in chunks
        ]
        best_score, best = max(scored, key=lambda pair: pair[0])
        return best if best_score else chunks[0]

    def _finalise(self, messages: list[Message], results: list[dict[str, Any]]) -> str:
        ranked = sorted(
            results,
            key=lambda r: (
                self._TOOL_PRIORITY.index(r.get("tool"))
                if r.get("tool") in self._TOOL_PRIORITY
                else len(self._TOOL_PRIORITY)
            ),
        )
        primary = ranked[0].get("tool")
        results = [r for r in results if r.get("tool") == primary] or results
        parts: list[str] = []
        for result in results:
            tool = result.get("tool")
            data = result.get("data") or {}
            if not result.get("ok", False):
                err = (result.get("error") or {}).get("message", "something went wrong")
                parts.append(
                    f"I couldn't complete that just now ({err}). I can try again or have a "
                    "human advisor take over — which would you prefer?"
                )
                continue
            if tool == "get_product":
                parts.append(self._say_product(data))
            elif tool == "estimate_emi":
                parts.append(
                    f"On the {data.get('product_name', 'scooter')}, "
                    f"at {data.get('interest_rate_pa')}% "
                    f"for {data.get('tenure_months')} months with "
                    f"{_inr(data.get('down_payment_inr'))} "
                    f"down, the EMI is about {_inr(data.get('emi_inr'))} a month "
                    f"(principal {_inr(data.get('principal_inr'))}, illustrative only). "
                    "Want me to hold a test ride slot so you can try it first?"
                )
            elif tool == "search_kb":
                chunks = data.get("results") or []
                if chunks:
                    chosen = self._best_chunk(chunks, self._last_user_text(messages)) or {}
                    body = _plain(str(chosen.get("text", "")))
                    parts.append(f"{body}\n\nDoes that cover it? I can go deeper on any part.")
                else:
                    parts.append(
                        "I don't have a verified answer for that in our knowledge base, so I "
                        "won't guess. I can have a human advisor confirm it for you."
                    )
            elif tool == "check_test_ride_slots":
                slots = data.get("slots") or []
                asked = _requested_day(self._last_user_text(messages))
                matching = [s for s in slots if _slot_day(s.get("start")) == asked] if asked else []
                if asked and not matching and slots:
                    # The customer named a day and nothing on that day is free. Saying "I have
                    # these free" and moving on quietly implies the day was honoured.
                    options = ", ".join(
                        f"{self._pretty(s['start'])} at {s['location']}" for s in slots[:2]
                    )
                    parts.append(
                        f"I don't have this {asked} free, sorry — the nearest slots are "
                        f"{options}. Shall I take one of those, or ask the experience centre to "
                        "call you when a weekend slot opens? The ride takes about 45 minutes and "
                        "you'll need a valid two-wheeler licence."
                    )
                elif slots:
                    options = ", ".join(
                        f"{self._pretty(s['start'])} at {s['location']}" for s in slots[:2]
                    )
                    parts.append(
                        f"I have these free: {options}. Which one works? The ride takes about "
                        "45 minutes and you'll need a valid two-wheeler licence."
                    )
                else:
                    parts.append(
                        "I couldn't find an open slot in the next few days. Shall I check next "
                        "week or have the experience centre call you?"
                    )
            elif tool == "book_test_ride":
                parts.append(
                    f"Booked: {data.get('product_name') or data.get('product_id')} test ride on "
                    f"{self._pretty(data.get('slot_start'))} "
                    f"at {data.get('location')}, booking #{data.get('booking_id')}. You'll get a "
                    "confirmation and a reminder the day before. Carry your licence."
                )
            elif tool == "request_discount":
                decision = data.get("decision")
                if decision == "approved":
                    parts.append(
                        f"I can apply {data.get('approved_pct')}% on this one — that's within what "
                        "I'm allowed to approve. Want me to lock the test ride first?"
                    )
                else:
                    parts.append(
                        "I'm not able to approve a discount of that size myself, and I won't "
                        "invent one. I've flagged it to a human advisor who can look at what's "
                        "possible; meanwhile a test ride costs nothing and tells you more about the "
                        "scooter than a discussion about the price will."
                    )
            elif tool == "get_plan":
                items = data.get("plans") or ([data] if data.get("name") else [])
                if items:
                    first = items[0]
                    cover = first.get("covers") or first.get("note") or ""
                    parts.append(
                        f"{first.get('name')} is {_inr(first.get('price_inr'))}"
                        f"{' — ' + cover if cover else ''}. Want me to add it to a booking?"
                    )
                else:
                    parts.append(
                        "I can't find that plan in the catalogue, so I won't quote a price. "
                        "I can have a human advisor confirm it."
                    )
            elif tool == "get_competitor_info":
                facts = data.get("public_facts") or []
                trade = data.get("typical_tradeoffs_vs_ather") or []
                parts.append(
                    f"Based on public information ({data.get('name')}, confidence: "
                    f"{data.get('confidence')}): {'; '.join(facts[:2])}. Where Ather usually "
                    f"differs: {'; '.join(trade[:1])}. I'd rather you ride both than take my "
                    "word for it — shall I book an Ather test ride?"
                )
            elif tool == "escalate_to_human":
                parts.append(
                    "I've flagged this to a human advisor with the full context and they'll "
                    f"pick it up shortly (escalation #{data.get('escalation_id')}). Anything I "
                    "can answer while you wait?"
                )
            elif tool == "schedule_callback":
                when = data.get("when") or data.get("slot_start") or "the next available slot"
                if isinstance(when, str) and "T" in when:
                    when = self._pretty(when)
                parts.append(
                    f"Done — I've put in a callback request for {when} and noted the reason. "
                    "The team calls between 9 AM and 8 PM IST, and you'll get a confirmation."
                )
            elif tool == "create_payment_link":
                parts.append(
                    f"Here's the secure payment link for {_inr(data.get('amount'))}: "
                    f"{data.get('link')} (simulated in this demo, valid "
                    f"{data.get('ttl_hours')} hours)."
                )
            elif tool == "compare_products":
                names = [p.get("name") for p in data.get("products", [])]
                parts.append(
                    f"Here's the comparison on {', '.join(n for n in names if n)}. "
                    "Which one do you want to ride?"
                )
        return "\n\n".join(p for p in parts if p) or (
            "Let me get a human advisor to help with that so you get an accurate answer."
        )

    @staticmethod
    def _say_product(product: dict[str, Any]) -> str:
        real = product.get("real_world_range_km") or {}
        cover = (product.get("warranty") or {}).get("vehicle")
        warranty = f"The vehicle warranty is {cover}. " if cover else ""
        fast_charge = (product.get("charging") or {}).get("fast_charge")
        fast = f"{fast_charge}. " if fast_charge else ""
        return (
            f"The {product.get('name')} is {_inr(product.get('ex_showroom_inr'))} ex-showroom. "
            f"{product.get('battery_kwh')} kWh battery, {product.get('claimed_range_km_idc')} km "
            f"claimed range — realistically about {real.get('city')} km in the city, top speed "
            f"{product.get('top_speed_kmh')} km/h. Home charging to 80% takes about "
            f"{(product.get('charging') or {}).get('home_0_80_pct_hours')} hours. "
            f"{warranty}"
            f"{fast}"
            "What's your daily riding like? I can tell you if this is the right variant."
        )

    @staticmethod
    def _pretty(iso: str | None) -> str:
        if not iso:
            return "the selected slot"
        try:
            from datetime import datetime

            dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
            return dt.strftime("%a %d %b, %I:%M %p").replace(" 0", " ")
        except ValueError:
            return iso
