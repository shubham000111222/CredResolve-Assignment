"""The follow-up writer: the only code that messages a customer without a human in the loop.

Two things have to hold for every send:

* the message carries something real about *this* customer (their name, their facts, a product
  they actually asked about) rather than a generic nudge;
* any number in it is traceable to the catalogue or the business config — because a follow-up
  is exactly where a model would invent "0% finance" or "₹5,000 off" with nobody watching.

Offline mode never calls a model at all: the template is the writer. The model path is tested
here with a stub client, which is the only way to prove the numeric gate actually fires.
"""

from __future__ import annotations

import pytest

from app.agent.memory import record_fact
from app.db.models import FollowUp
from app.followups import message_gen
from app.followups.message_gen import MAX_CHARS, generate, subject_for


@pytest.fixture()
def followup(db, make_lead):
    def _make(lead, **kwargs) -> FollowUp:
        row = FollowUp(
            lead_id=lead.id,
            channel="whatsapp",
            status="pending",
            due_at=kwargs.pop("due_at", None) or __import__("app.clock", fromlist=["now"]).now(),
            attempt_no=1,
            reason=kwargs.pop("reason", "no_reply_after_qualification"),
            context_json=kwargs.pop("context_json", {"message_brief": "test ride follow-up"}),
        )
        for key, value in kwargs.items():
            setattr(row, key, value)
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    return _make


def _live_mode(monkeypatch) -> None:
    from app.settings import get_settings

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-real-key")
    get_settings.cache_clear()


class _StubClient:
    """Stands in for LLMClient; records the prompt and returns whatever the test dictates."""

    def __init__(self, content: str | None = None, raises: Exception | None = None) -> None:
        self.content = content
        self.raises = raises
        self.calls: list[list[dict]] = []

    def __call__(self, **kwargs):  # noqa: ANN003 - mirrors LLMClient(**kwargs)
        stub = self

        class _Instance:
            def complete(self, messages, **opts):  # noqa: ANN001, ANN003
                stub.calls.append(messages)
                if stub.raises:
                    raise stub.raises
                from app.agent.llm import LLMResult

                return LLMResult(
                    content=stub.content or "",
                    tool_calls=[],
                    provider="stub",
                    model="stub",
                    in_tokens=1,
                    out_tokens=1,
                    latency_ms=1,
                    raw={},
                )

        return _Instance()


# --- the template writer ----------------------------------------------------


def test_template_uses_the_customers_own_facts(db, make_lead, followup):
    lead = make_lead(name="Ravi Kumar", city="Bengaluru")
    record_fact(db, lead.id, "product_interest", "ather-450x", confidence=0.9)
    record_fact(db, lead.id, "daily_km", "25 km", confidence=0.8)

    body = generate(db, lead, followup(lead), use_llm=False)

    assert body.startswith("Hi Ravi,"), "first name only, as a salesperson would write it"
    assert "450X" in body
    assert "25 km" in body
    assert "test-ride slot" in body
    assert len(body) <= MAX_CHARS


def test_template_without_any_facts_is_still_specific_about_the_next_step(db, make_lead, followup):
    lead = make_lead(name="Priya")

    body = generate(db, lead, followup(lead), use_llm=False)

    assert "Priya" in body
    assert "daily km" in body and "charge" in body
    assert "₹" not in body, "a message with no product facts must not invent a price"


def test_template_mentions_charging_when_the_customer_told_us_about_it(db, make_lead, followup):
    lead = make_lead()
    record_fact(db, lead.id, "charging_access", "society parking with a socket", confidence=0.8)

    body = generate(db, lead, followup(lead), use_llm=False)

    assert "charging where you park" in body


def test_template_is_deterministic(db, make_lead, followup):
    lead = make_lead()
    row = followup(lead)

    assert generate(db, lead, row, use_llm=False) == generate(db, lead, row, use_llm=False)


def test_offline_mode_never_reaches_a_model(db, make_lead, followup, monkeypatch):
    lead = make_lead()
    row = followup(lead)
    stub = _StubClient(content="should never be used")
    monkeypatch.setattr(message_gen, "LLMClient", stub)

    body = generate(db, lead, row, use_llm=True)  # use_llm=True, but no key configured

    assert stub.calls == []
    assert body


# --- the model path, wired to the numeric gate ------------------------------


def test_a_grounded_model_message_is_used(db, make_lead, followup, monkeypatch):
    _live_mode(monkeypatch)
    lead = make_lead(name="Arun")
    record_fact(db, lead.id, "product_interest", "ather-450x", confidence=0.9)
    stub = _StubClient(
        content="Hi Arun, the 450X you liked is ₹1,48,998 ex-showroom right now — want me to "
        "hold a test ride this weekend?"
    )
    monkeypatch.setattr(message_gen, "LLMClient", stub)

    body = generate(db, lead, followup(lead))

    assert body.startswith("Hi Arun"), "the model text is used when its numbers check out"
    assert "1,48,998" in body
    assert stub.calls, "the model was actually asked"


def test_a_model_message_with_an_invented_number_is_discarded(db, make_lead, followup, monkeypatch):
    _live_mode(monkeypatch)
    lead = make_lead(name="Arun")
    record_fact(db, lead.id, "product_interest", "ather-450x", confidence=0.9)
    stub = _StubClient(
        content="Hi Arun, book this week and I'll get you ₹9,999 off the 450X plus free insurance."
    )
    monkeypatch.setattr(message_gen, "LLMClient", stub)

    body = generate(db, lead, followup(lead))

    assert "9,999" not in body, "an unsupported discount must never reach a customer"
    assert "free insurance" not in body.lower()
    assert "450X" in body, "the template still refers to the product they asked about"


@pytest.mark.parametrize("content", ["", "SKIP", "   ", "Too short."])
def test_unusable_model_output_falls_back_to_the_template(
    db, make_lead, followup, monkeypatch, content
):
    _live_mode(monkeypatch)
    lead = make_lead()
    monkeypatch.setattr(message_gen, "LLMClient", _StubClient(content=content))

    body = generate(db, lead, followup(lead))

    assert body.startswith("Hi ")


def test_a_provider_outage_falls_back_rather_than_failing_the_send(
    db, make_lead, followup, monkeypatch
):
    from app.agent.llm import LLMUnavailable

    _live_mode(monkeypatch)
    lead = make_lead()
    monkeypatch.setattr(message_gen, "LLMClient", _StubClient(raises=LLMUnavailable("down")))

    body = generate(db, lead, followup(lead))

    assert body.startswith("Hi "), "a follow-up must still go out when the model is down"


def test_long_model_output_is_capped(db, make_lead, followup, monkeypatch):
    _live_mode(monkeypatch)
    lead = make_lead()
    monkeypatch.setattr(message_gen, "LLMClient", _StubClient(content="Hi there. " + "word " * 400))

    body = generate(db, lead, followup(lead))

    assert len(body) <= MAX_CHARS


def test_an_assistant_prefix_is_stripped(db, make_lead, followup, monkeypatch):
    _live_mode(monkeypatch)
    lead = make_lead(name="Sana")
    monkeypatch.setattr(
        message_gen, "LLMClient", _StubClient(content="Assistant: Hi Sana, shall I hold a slot?")
    )

    assert generate(db, lead, followup(lead)).startswith("Hi Sana")


def test_subject_line_names_the_brand_and_the_agent():
    subject = subject_for(None)

    assert "Ather" in subject
    assert "test ride" in subject
