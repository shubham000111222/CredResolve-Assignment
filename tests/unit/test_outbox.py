"""The outbox: the one place that can prove what was (and was not) sent.

Every outbound message lands here first, including the ones that are deliberately never sent —
that is what makes "no message went out after the opt-out" checkable rather than a promise.
These tests cover the row-level contract: addressing, idempotency, and delivery outcomes.
"""

from __future__ import annotations

from sqlalchemy import select

from app.channels import outbox as outbox_mod
from app.db.models import Outbox


def _rows(db) -> list[Outbox]:
    return list(db.execute(select(Outbox).order_by(Outbox.id)).scalars())


def test_addresses_follow_the_channel(db, make_lead):
    lead = make_lead(phone_e164="+919800000123", email="ravi@example.com")

    whatsapp = outbox_mod.queue(db, lead, "whatsapp", "hello", idempotency_key="a")
    email = outbox_mod.queue(db, lead, "email", "hello", idempotency_key="b")
    web = outbox_mod.queue(db, lead, "web_chat", "hello", idempotency_key="c")

    assert whatsapp.to_address == "+919800000123"
    assert email.to_address == "ravi@example.com"
    assert web.to_address == f"web:{lead.id}"


def test_missing_contact_details_do_not_crash_the_queue(db, make_lead):
    lead = make_lead(phone_e164=None, email=None)

    whatsapp = outbox_mod.queue(db, lead, "whatsapp", "hello", idempotency_key="d")
    email = outbox_mod.queue(db, lead, "email", "hello", idempotency_key="e")

    assert whatsapp.to_address == "unknown-phone"
    assert email.to_address == "unknown-email"


def test_an_explicit_address_wins(db, make_lead):
    lead = make_lead()

    row = outbox_mod.queue(
        db, lead, "email", "hello", to_address="other@example.com", idempotency_key="f"
    )

    assert row.to_address == "other@example.com"


def test_the_same_idempotency_key_never_produces_two_messages(db, make_lead):
    lead = make_lead()

    first = outbox_mod.queue(db, lead, "whatsapp", "first body", idempotency_key="booking-1")
    second = outbox_mod.queue(db, lead, "whatsapp", "second body", idempotency_key="booking-1")

    assert first.id == second.id
    assert first.body == "first body", "the original row is reused, not rewritten"
    assert len(_rows(db)) == 1


def test_rows_without_a_key_still_get_one(db, make_lead):
    lead = make_lead()

    row = outbox_mod.queue(db, lead, "web_chat", "hello")

    assert row.idempotency_key


def test_delivery_in_simulated_mode_marks_the_row_sent(db, make_lead):
    lead = make_lead()
    row = outbox_mod.queue(db, lead, "web_chat", "hello", idempotency_key="g")

    result = outbox_mod.deliver(db, row)

    db.refresh(row)
    assert result["ok"] is True
    assert row.status == "sent"
    assert row.provider_message_id


def test_an_injected_channel_failure_is_recorded_rather_than_raised(db, make_lead):
    from app.reliability import inject

    lead = make_lead()
    row = outbox_mod.queue(db, lead, "web_chat", "hello", idempotency_key="h")

    inject.trigger("tool_error", True)
    try:
        result = outbox_mod.deliver(db, row)
    finally:
        inject.clear()

    db.refresh(row)
    assert result["ok"] is False
    assert row.status == "failed"
    assert "tool_error" in (row.error or "")
