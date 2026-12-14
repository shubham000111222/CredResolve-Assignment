"""Guardrail tests — these are the compliance-critical ones."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from app.agent.guardrails import (
    can_contact,
    check_discount,
    detect_opt_out,
    in_quiet_hours,
    next_allowed_time,
    verify_numbers,
    verify_reply,
)
from app.clock import IST
from app.policy_store import base_policy


@pytest.mark.parametrize(
    "text",
    [
        "stop",
        "STOP.",
        "please unsubscribe me",
        "don't call me again",
        "do not message me",
        "no more messages please",
        "remove me from your list",
        "mat bhejo",
        "mujhe message mat karo",
        "band karo",
        "मत भेजो",
        "stop whatsapp",
        "no calls please",
    ],
)
def test_opt_out_true_positives(text):
    assert detect_opt_out(text).matched, text


@pytest.mark.parametrize(
    "text",
    [
        "don't stop the test ride booking",
        "please do not stop sending me updates",
        "I'll stop by the showroom tomorrow",
        "non-stop flights are expensive",
        "can I stop charging at 80%?",
        "the bus stop is right outside",
        "I want to stop the motor before parking, is that automatic?",
        "don't unsubscribe me, I still want updates",
    ],
)
def test_opt_out_false_positives(text):
    assert not detect_opt_out(text).matched, text


def test_opt_out_scope_detection():
    assert detect_opt_out("stop whatsapp messages").scope == "whatsapp"
    assert detect_opt_out("stop").scope == "all"


def test_quiet_hours_window():
    policy = base_policy()
    late = datetime(2026, 12, 14, 21, 30, tzinfo=IST)
    day = datetime(2026, 12, 14, 11, 0, tzinfo=IST)
    assert in_quiet_hours(late, policy)
    assert not in_quiet_hours(day, policy)
    assert next_allowed_time(late, policy).hour == 9


def _lead(**kwargs):
    defaults = {
        "do_not_contact": False,
        "consent_whatsapp": True,
        "consent_email": True,
        "consent_call": True,
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def test_consent_and_dnd_gate():
    policy = base_policy()
    day = datetime(2026, 12, 14, 11, 0, tzinfo=IST)
    assert can_contact(_lead(), "whatsapp", policy, at=day).allowed
    assert not can_contact(_lead(do_not_contact=True), "whatsapp", policy, at=day).allowed
    assert not can_contact(_lead(consent_whatsapp=False), "whatsapp", policy, at=day).allowed
    assert "consent" in can_contact(_lead(consent_email=False), "email", policy, at=day).reason


def test_quiet_hours_blocks_outbound_but_not_inbound():
    policy = base_policy()
    night = datetime(2026, 12, 14, 22, 0, tzinfo=IST)
    assert not can_contact(_lead(), "whatsapp", policy, at=night).allowed
    assert can_contact(_lead(), "whatsapp", policy, at=night, direction="inbound").allowed
    assert can_contact(_lead(), "web_chat", policy, at=night).allowed


def test_discount_authority():
    policy = base_policy()
    product = {"id": "ather-450x"}
    assert check_discount(2, product, policy).decision == "approved"
    assert check_discount(3, product, policy).decision == "approved"
    escalated = check_discount(5, product, policy)
    assert escalated.decision == "escalated"
    assert "human" in escalated.reason
    assert check_discount(15, product, policy).decision == "denied"


def test_discount_product_exclusion():
    policy = base_policy()
    policy["discount"]["allowed_products"] = ["rizta-s"]
    assert check_discount(1, {"id": "ather-450x"}, policy).decision == "denied"


def test_numeric_verifier_accepts_traceable_numbers():
    evidence = [
        {"data": {"ex_showroom_inr": 140000, "claimed_range_km_idc": 150, "battery_kwh": 3.7}}
    ]
    reply = "The 450X is ₹1,40,000 ex-showroom, 3.7 kWh, 150 km claimed range."
    assert verify_numbers(reply, evidence) == []


def test_numeric_verifier_flags_invented_price_and_spec():
    evidence = [{"data": {"ex_showroom_inr": 140000}}]
    reply = "The 450X is ₹1,25,000 with 200 km range and a 5 kWh battery."
    violations = verify_numbers(reply, evidence)
    claims = " ".join(v.claim for v in violations)
    assert "1,25,000" in claims
    assert "200 km" in claims
    assert "5 kWh" in claims


def test_numeric_verifier_handles_lakh_and_commas():
    evidence = [{"data": {"price": 109000}}]
    assert verify_numbers("It's ₹1.09 lakh all-in for the base variant.", evidence) == []
    assert verify_numbers("It's ₹1,01,000.", evidence), "wrong lakh conversion should flag"


def test_numeric_verifier_exempts_counts_and_years():
    evidence = [{"data": {}}]
    assert verify_numbers("You get 3 ride modes and a 2027 warranty.", evidence) == []


def test_verify_reply_blocks_prohibited_content():
    result = verify_reply("I can guarantee loan approval and 50% off today.", [])
    assert not result.ok
    assert result.blocked_phrases


def test_verify_reply_disparages_competitor():
    result = verify_reply("Ola is a terrible scooter and you should avoid it.", [])
    assert not result.ok
