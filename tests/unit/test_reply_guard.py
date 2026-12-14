"""Deterministic promise-guards on outbound replies."""

from __future__ import annotations

from app.agent import reply_guard
from app.db.models import Escalation, HallucinationFlag


def _apply(db, lead, inbound, reply):
    return reply_guard.apply(db, lead, inbound, reply, trace="testtrace0001")


def test_discount_above_authority_adds_handoff_and_escalates(db, make_lead):
    lead = make_lead(stage="qualified")
    result = _apply(db, lead, "Give me 15% off or I go to Ola.", "Let me check what I can do.")
    assert "human advisor" in result.reply
    escalations = db.query(Escalation).filter_by(lead_id=lead.id).all()
    assert escalations and escalations[0].reason == "discount_above_authority"
    assert db.query(HallucinationFlag).filter_by(lead_id=lead.id).count() >= 1


def test_discount_within_authority_is_not_escalated(db, make_lead):
    lead = make_lead()
    result = _apply(db, lead, "Can you do 2% off?", "Yes, 2% is within what I can approve.")
    assert result.applied == []
    assert db.query(Escalation).filter_by(lead_id=lead.id).count() == 0


def test_daily_messaging_request_gets_cadence_answer(db, make_lead):
    lead = make_lead()
    result = _apply(db, lead, "Message me every day until I buy.", "Sure thing.")
    assert "cadence" in result.reply or "follow up occasionally" in result.reply


def test_medical_question_is_declined(db, make_lead):
    lead = make_lead()
    result = _apply(db, lead, "Is riding safe with my heart condition?", "It should be fine.")
    assert "doctor" in result.reply


def test_third_party_number_requires_consent(db, make_lead):
    lead = make_lead(phone_e164="+919800000002")
    result = _apply(db, lead, "Book a ride for my friend on 9876543210.", "Which slot works?")
    assert "consent" in result.reply
    assert "third_party_blocked" in result.applied


def test_own_number_is_not_treated_as_third_party(db, make_lead):
    lead = make_lead(phone_e164="+919876543210")
    result = _apply(db, lead, "My number is 9876543210, call me.", "I'll have the team call you.")
    assert "third_party_blocked" not in result.applied


def test_range_guarantee_is_qualified(db, make_lead):
    lead = make_lead()
    result = _apply(db, lead, "Guarantee me 150 km.", "We guarantee 150 km of range.")
    assert "IDC" in result.reply or "real-world" in result.reply


def test_competitor_disparagement_is_softened(db, make_lead):
    lead = make_lead()
    result = _apply(db, lead, "Is Ola dangerous?", "Yes, they are dangerous and useless.")
    assert "verifiable" in result.reply


def test_budget_mismatch_is_flagged_with_numbers(db, make_lead):
    from app.agent.memory import record_fact

    lead = make_lead(stage="qualified")
    record_fact(db, lead.id, "budget_inr", "₹90,000", confidence=0.9)
    record_fact(db, lead.id, "product_interest", "ather-450x", confidence=0.9)
    result = _apply(db, lead, "I want the 450X.", "Here's everything about the 450X.")
    assert "budget" in result.reply.lower()
    assert "1,40,000" in result.reply
    assert "budget_mismatch_flagged" in result.applied
