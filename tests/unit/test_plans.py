"""Plans and accessories: the paid extras, which used to have no way to be priced."""

from __future__ import annotations

import pytest

from app.agent.schemas import PlansArgs
from app.agent.tool_context import ToolError
from app.catalog import get_plan, list_plans


def test_every_plan_and_accessory_is_listed_and_priced():
    items = list_plans()

    assert {item["kind"] for item in items} == {"plan", "accessory"}
    assert all(isinstance(item["price_inr"], int) for item in items)


def test_kind_filter_narrows_the_list():
    plans = list_plans(kind="plan")
    accessories = list_plans(kind="accessory")

    assert plans and accessories
    assert {item["kind"] for item in plans} == {"plan"}
    assert {item["kind"] for item in accessories} == {"accessory"}


@pytest.mark.parametrize(
    ("phrase", "expected_price"),
    [
        ("extended warranty", 5999),
        ("battery protection", 7999),
        ("service pack", 2999),
        ("fast charger", 8500),
    ],
)
def test_a_customer_phrase_resolves_to_the_right_item(phrase: str, expected_price: int):
    item = get_plan(None, phrase)

    assert item is not None
    assert item["price_inr"] == expected_price


def test_an_unknown_target_resolves_to_nothing_rather_than_a_guess():
    assert get_plan(None, "free lifetime insurance") is None


def _context(db):
    from app.agent.tool_context import ToolContext
    from app.db.models import Conversation, Lead

    lead = Lead(
        name="Plan Buyer",
        phone_e164="+919800005555",
        email="plans@example.com",
        city="Bengaluru",
        source="website",
        status="engaged",
        stage="qualified",
        consent_whatsapp=True,
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    conversation = Conversation(lead_id=lead.id, channel="web_chat", status="active")
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return ToolContext(db=db, lead=lead, conversation=conversation, trace_id="plans-test")


def test_the_tool_answers_with_the_catalogue_price(db):
    from app.agent.tool_impl import get_plan_tool

    result = get_plan_tool(_context(db), PlansArgs(plan_id="extended warranty"))

    assert result["price_inr"] == 5999
    assert result["kind"] == "plan"


def test_the_tool_lists_plans_when_no_specific_one_is_asked_for(db):
    from app.agent.tool_impl import get_plan_tool

    result = get_plan_tool(_context(db), PlansArgs(kind="plan"))

    assert result["count"] >= 3
    assert {item["kind"] for item in result["plans"]} == {"plan"}


def test_an_unknown_plan_is_a_structured_error_the_model_can_fix(db):
    from app.agent.tool_impl import get_plan_tool

    with pytest.raises(ToolError) as excinfo:
        get_plan_tool(_context(db), PlansArgs(plan_id="free insurance"))

    assert excinfo.value.code == "not_found"
    assert "plan-extended-warranty" in excinfo.value.message
