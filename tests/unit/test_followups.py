"""Follow-up policy: quiet hours, gaps, attempts, opt-out, and the send-time claim."""

from __future__ import annotations

from datetime import timedelta

import pytest

from app import clock
from app.clock import IST
from app.db.models import Conversation, FollowUp, Message, Outbox
from app.followups import policy_engine, worker
from app.followups.message_gen import generate as generate_message
from app.followups.planner import plan_for_lead


def _at(hour: int, minute: int = 0, days: int = 0):
    """A concrete instant at HH:MM IST, expressed as an offset from the live clock."""
    target = clock.now_ist().replace(hour=hour, minute=minute, second=0, microsecond=0)
    target += timedelta(days=days)
    return target.astimezone(clock.UTC)


def _clamp(lead, **overrides):
    defaults = {
        "requested_action": "follow_up",
        "requested_when": _at(21, 30),
        "requested_channel": "whatsapp",
        "attempt_no": 1,
        "last_attempt_at": None,
        "now": _at(21, 30),
        "policy": get_policy_for_tests(),
    }
    defaults.update(overrides)
    return policy_engine.clamp(lead, **defaults)


def get_policy_for_tests():
    from app.policy_store import base_policy

    return base_policy()


def test_quiet_hours_push_into_send_window(db, make_lead):
    lead = make_lead()
    decision = _clamp(lead)
    assert decision.action in {"follow_up", "wait", "send"}
    assert decision.due_at is not None
    local = decision.due_at.astimezone(IST)
    assert 9 <= local.hour < 20, f"scheduled outside the send window: {local}"
    assert decision.clamped is True


def test_do_not_contact_always_stops(db, make_lead):
    lead = make_lead(do_not_contact=True)
    decision = _clamp(lead)
    assert decision.action == "stop"
    assert decision.due_at is None


def test_terminal_stages_stop(db, make_lead):
    for stage in ("test_ride_booked", "booking_paid", "opted_out"):
        lead = make_lead(stage=stage)
        assert _clamp(lead).action == "stop", stage


def test_max_attempts_stops(db, make_lead):
    lead = make_lead()
    policy = get_policy_for_tests()
    max_attempts = int(policy["followups"]["max_attempts"])
    decision = _clamp(lead, attempt_no=max_attempts + 1)
    assert decision.action == "stop"
    assert any("max attempts" in reason for reason in decision.reasons)


def test_min_gap_clamps_an_early_request(db, make_lead):
    lead = make_lead()
    policy = get_policy_for_tests()
    gap_hours = float(policy["followups"]["min_gap_hours"][0])
    now = _at(10)
    last_attempt = now - timedelta(hours=2)
    decision = _clamp(
        lead,
        requested_when=now + timedelta(minutes=30),
        last_attempt_at=last_attempt,
        now=now,
        attempt_no=1,
    )
    assert decision.due_at >= last_attempt + timedelta(hours=gap_hours) - timedelta(minutes=1)
    assert decision.clamped is True


def test_negative_sentiment_escalates_instead_of_messaging(db, make_lead):
    lead = make_lead()
    decision = _clamp(lead, negative_sentiment=True)
    assert decision.action == "escalate"
    assert decision.due_at is None


def test_missing_consent_falls_back_to_console(db, make_lead):
    lead = make_lead(consent_whatsapp=False, consent_email=False, consent_call=False)
    decision = _clamp(lead)
    assert decision.action == "stop"
    assert any("consent" in reason for reason in decision.reasons)


def test_planner_creates_one_pending_followup(db, make_lead):
    lead = make_lead(stage="qualified", status="qualified")
    conversation = Conversation(lead_id=lead.id, channel="web_chat")
    db.add(conversation)
    db.commit()
    db.add(
        Message(
            conversation_id=conversation.id,
            lead_id=lead.id,
            channel="web_chat",
            direction="inbound",
            text="The 450X looks good. I'll think about it.",
            created_at=clock.now() - timedelta(hours=30),
        )
    )
    db.commit()

    followup = plan_for_lead(db, lead, now=clock.now(), use_llm=False)
    assert followup is not None
    assert followup.status == "pending"
    assert followup.channel in {"whatsapp", "email", "call", "web_chat"}
    # A second call must not duplicate the plan.
    assert plan_for_lead(db, lead, now=clock.now(), use_llm=False) is None


def test_template_message_uses_real_facts(db, make_lead):
    lead = make_lead(name="Ravi")
    followup = FollowUp(
        lead_id=lead.id,
        channel="whatsapp",
        status="pending",
        due_at=clock.now(),
        attempt_no=1,
        policy_decision_json={"carried": {"product": "450X"}},
    )
    db.add(followup)
    db.commit()
    body = generate_message(db, lead, followup, use_llm=False)
    assert "Ravi" in body
    assert "Ather" in body


def test_worker_sends_due_followup_once(db, make_lead):
    lead = make_lead(name="Meera")
    followup = FollowUp(
        lead_id=lead.id,
        channel="whatsapp",
        status="pending",
        due_at=clock.now() - timedelta(minutes=5),
        attempt_no=1,
    )
    db.add(followup)
    db.commit()

    first = worker.send_due(db, now=_at(10, days=1))
    assert first["sent"] == 1
    second = worker.send_due(db, now=_at(10, days=1))
    assert second["sent"] == 0

    db.refresh(followup)
    assert followup.status == "sent"
    assert db.query(Outbox).filter_by(lead_id=lead.id, status="sent").count() == 1


def test_opt_out_cancels_pending_followups(db, make_lead):
    lead = make_lead(name="Kiran")
    followup = FollowUp(
        lead_id=lead.id,
        channel="whatsapp",
        status="pending",
        due_at=clock.now() + timedelta(hours=2),
        attempt_no=1,
    )
    db.add(followup)
    db.commit()

    lead.do_not_contact = True
    lead.opted_out_at = clock.now()
    db.commit()

    result = worker.run_once(now=_at(10, days=1), use_llm=False, db=db)
    db.refresh(followup)
    assert followup.status == "cancelled"
    assert result["cancelled"] >= 1


def test_send_time_recheck_blocks_a_lead_that_opted_out(db, make_lead):
    lead = make_lead()
    followup = FollowUp(
        lead_id=lead.id,
        channel="whatsapp",
        status="pending",
        due_at=clock.now() - timedelta(minutes=1),
        attempt_no=1,
    )
    db.add(followup)
    db.commit()
    # Opt out after planning, before dispatch: the gate at send time must catch it.
    lead.do_not_contact = True
    db.commit()

    stats = worker.send_due(db, now=_at(10, days=1))
    db.refresh(followup)
    assert stats["sent"] == 0
    assert followup.status in {"cancelled", "failed"}


@pytest.mark.parametrize("hour", [9, 13, 19])
def test_daytime_requests_are_not_moved(db, make_lead, hour):
    lead = make_lead()
    decision = _clamp(lead, requested_when=_at(hour, 30), now=_at(hour, 0))
    assert decision.due_at is not None
    assert decision.due_at.astimezone(IST).hour == hour


def test_exhausted_lead_is_marked_lost_with_a_reason():
    """A lead that runs out of attempts is a loss that the report can count."""
    from app.db.models import Lead
    from app.db.session import SessionLocal

    db = SessionLocal()
    lead = Lead(
        name="Exhausted Lead",
        phone_e164="+919700000123",
        city="Pune",
        source="test",
        status="engaged",
        stage="qualified",
        consent_whatsapp=True,
        consent_source="test",
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)

    for attempt in range(1, 6):
        db.add(
            FollowUp(
                lead_id=lead.id,
                due_at=clock.now(),
                channel="whatsapp",
                reason="nudge",
                status="sent",
                attempt_no=attempt,
                created_by="test",
            )
        )
    db.commit()

    plan_for_lead(db, lead, now=clock.now(), use_llm=False)
    db.refresh(lead)
    assert lead.status == "lost"
    assert lead.loss_reason == "no_response"
    assert lead.disposition == "No Response"
    db.close()
