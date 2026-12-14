"""Opt-out: the first message is answered, the next ones are not.

Two behaviours hang off the same flag, and only one of them is obvious:

* the opt-out itself is transactional — it has to be delivered even though it is the
  message that sets `do_not_contact`, which is why the orchestrator passes
  `transactional=True` for exactly that reply;
* every later inbound message gets **no reply at all**. That is a deliberate policy choice
  (say nothing rather than risk another marketing message), so it is pinned here: no
  text, no outbox row, `blocked=True`, and a reason a human can read.
"""

from __future__ import annotations

from sqlalchemy import select

from app.db.models import Lead, Message, Outbox


def _handle(db, lead, text: str):
    from app.agent.orchestrator import SalesAgent
    from app.postprocess import process_turn

    return SalesAgent(post_process=process_turn).handle_message(db, lead, text, channel="web_chat")


def _outbox_count(db) -> int:
    return len(list(db.execute(select(Outbox)).scalars()))


def test_the_optout_confirmation_is_sent_even_though_it_sets_dnd(db, make_lead):
    lead = make_lead()

    turn = _handle(db, lead, "Please stop messaging me, remove my number.")

    assert turn.opt_out is True
    assert turn.reply.strip(), "the confirmation must reach the customer"
    db.refresh(lead)
    assert lead.do_not_contact is True

    rows = list(db.execute(select(Outbox)).scalars())
    assert len(rows) == 1
    assert rows[0].status == "sent", "confirmation is transactional, not a queued campaign"
    stored = list(db.execute(select(Message).where(Message.direction == "outbound")).scalars())
    assert stored and stored[0].text == turn.reply


def test_later_inbound_messages_get_silence_and_no_outbox_row(db, make_lead):
    lead = make_lead()
    _handle(db, lead, "Stop messaging me.")
    before = _outbox_count(db)

    turn = _handle(db, lead, "Hello?")

    assert turn.reply == ""
    assert turn.blocked is True
    assert turn.guardrail["reason"] == "do_not_contact"
    assert _outbox_count(db) == before, "nothing may be queued for a do-not-contact lead"

    db.refresh(lead)
    assert lead.do_not_contact is True


def test_an_opted_out_lead_drops_out_of_the_followup_candidate_list(db, make_lead):
    """Second line of defence: even if a job ran, the planner never picks them up."""
    from app.followups import planner

    lead = make_lead()
    _handle(db, lead, "Stop messaging me.")
    db.refresh(lead)

    candidates = planner.candidate_leads(db)
    assert all(candidate.id != lead.id for candidate in candidates)
    assert db.get(Lead, lead.id).do_not_contact is True


def test_the_stream_sends_no_tokens_for_a_suppressed_turn(db, make_lead):
    """An empty reply must not become a stream of blank tokens in the chat UI."""
    from fastapi.testclient import TestClient

    from app.main import app

    lead = make_lead()
    _handle(db, lead, "Stop messaging me.")

    with TestClient(app) as client:
        response = client.post("/api/chat/stream", json={"lead_id": lead.id, "message": "Hello?"})
    assert response.status_code == 200
    body = response.text
    assert "event: token" not in body
    assert '"blocked": true' in body
    assert "event: done" in body
