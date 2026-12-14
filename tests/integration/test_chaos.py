"""Chaos: what the system does when the outside world fails.

The flags live in `app/reliability/inject.py` and are also toggled from the admin panel
during a live demo (scenario 6). Each test asserts two things: the customer gets a sane
answer, and the failure is *visible* in the operations tables — an invisible failure is the
one that reaches a customer twice.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.agent.orchestrator import SalesAgent
from app.db.models import Booking, Escalation, LLMCall, ToolCall
from app.reliability import inject


@pytest.fixture(autouse=True)
def _no_flags():
    inject.clear()
    yield
    inject.clear()


@pytest.fixture()
def indexed(db):
    from app.rag.indexer import reindex

    reindex(db)
    return db


def _turn(db, lead, text: str):
    agent = SalesAgent(post_process=None)
    return agent.handle_message(db, lead, text, channel="web_chat")


def test_every_provider_down_still_answers_and_logs_the_failure(db, make_lead, indexed):
    lead = make_lead()
    inject.trigger("llm_all_down", True)

    turn = _turn(db, lead, "What does the 450X cost?")

    assert turn.reply, "the customer must always get a reply"
    assert turn.guardrail, "a fallback must be recorded on the turn, not just returned"
    calls = list(db.execute(select(LLMCall)).scalars())
    assert calls and any(not call.success for call in calls), "AI Ops must see the outage"


def test_a_dead_model_never_produces_a_booking(db, make_lead, indexed):
    lead = make_lead()
    inject.trigger("llm_all_down", True)

    _turn(db, lead, "Book a test ride tomorrow at 11")

    assert list(db.execute(select(Booking)).scalars()) == []


def test_tool_failure_is_reported_not_faked(db, make_lead, indexed):
    lead = make_lead()
    inject.trigger("tool_error", True)

    turn = _turn(db, lead, "What does the Rizta S cost?")

    assert turn.reply
    assert "1,21,999" not in turn.reply, "a failed tool must not be answered from memory"
    tool_rows = list(db.execute(select(ToolCall)).scalars())
    assert tool_rows and any(not row.success for row in tool_rows)


def test_one_broken_tool_does_not_end_the_conversation(db, make_lead, indexed):
    lead = make_lead()
    inject.trigger("tool_error:book_test_ride", True)

    turn = _turn(db, lead, "Book a test ride tomorrow at 11")

    assert turn.reply
    assert list(db.execute(select(Booking)).scalars()) == []


def test_malformed_structured_output_degrades_to_the_template(db, make_lead):
    from app.followups.planner import plan_for_lead

    lead = make_lead()
    inject.trigger("malformed_json", True)

    plan = plan_for_lead(db, lead, use_llm=True)

    assert plan is None or plan.status == "pending"
    assert (
        plan is None or plan.policy_decision_json
    ), "a degraded plan must still record why it was made"


def test_embeddings_down_falls_back_to_keyword_search(db, make_lead, indexed):
    from app.rag.retriever import retrieve

    inject.trigger("embedding_down", True)

    results = retrieve(db, "battery warranty", k=3)

    assert results, "keyword search must still answer; an empty list would be a silent outage"
    assert all(result.source_id for result in results)


def test_a_slow_database_still_completes_the_turn(db, make_lead, indexed):
    lead = make_lead()
    inject.trigger("db_slow", True)

    turn = _turn(db, lead, "What is your phone number?")

    assert turn.reply


def test_a_failure_is_escalated_to_a_human_when_it_blocks_the_sale(db, make_lead, indexed):
    lead = make_lead()
    inject.trigger("llm_all_down", True)

    _turn(db, lead, "I want to book a test ride, please help")

    escalations = list(db.execute(select(Escalation)).scalars())
    assert escalations, "a dead model on a booking request needs a human, not a shrug"
