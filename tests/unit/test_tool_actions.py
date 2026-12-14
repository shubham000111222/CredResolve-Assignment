"""The write-side tools: the code that actually books, charges, escalates and opts out.

The model can only *ask* for these things. Everything that decides whether a slot exists,
whether the customer may be contacted at all, what a payment link costs, which lead fields are
writable and what an opt-out revokes lives here — so this is where a wrong answer becomes a
wrong side effect rather than a bad sentence.

These tests call the handlers directly with a real session. Indirect coverage through the chat
API exists, but it only ever exercises the happy path.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app import clock
from app.agent import tool_actions
from app.agent.schemas import (
    BookTestRideArgs,
    CallbackArgs,
    CancelArgs,
    EscalateArgs,
    OptOutArgs,
    PaymentLinkArgs,
    RecordFactArgs,
    RescheduleArgs,
    UpdateLeadArgs,
)
from app.agent.tool_context import ToolContext, ToolError
from app.clock import IST
from app.db.models import AuditLog, Booking, Escalation, FollowUp, Outbox, Payment


@pytest.fixture()
def daytime():
    """Put the simulated clock at 11:00 IST so quiet hours are not in the way."""
    real_ist = clock.now().astimezone(IST)
    target = real_ist.replace(hour=11, minute=0, second=0, microsecond=0)
    clock.set_offset(target - real_ist)
    yield
    clock.reset()


@pytest.fixture()
def ctx(db, make_lead):
    from app.db.models import Conversation

    def _build(lead=None, **lead_kwargs) -> ToolContext:
        if lead is None:
            lead = make_lead(**lead_kwargs)
        conversation = Conversation(lead_id=lead.id, channel="web_chat")
        db.add(conversation)
        db.commit()
        return ToolContext(db=db, lead=lead, conversation=conversation, trace_id="test-trace")

    return _build


def _booking_slot() -> str:
    """Tomorrow at 10:00 IST — always inside the slot grid and never in the past."""
    tomorrow = (clock.now_ist() + timedelta(days=1)).date()
    return f"{tomorrow.isoformat()}T10:00:00+05:30"


def _outbox(db) -> list[Outbox]:
    return list(db.execute(select(Outbox)).scalars())


def _audit_actions(db) -> list[str]:
    return [row.action for row in db.execute(select(AuditLog)).scalars()]


# --- parsing what the customer said ----------------------------------------


@pytest.mark.parametrize(
    ("text", "expected_hour"),
    [
        ("tomorrow 11:00", 11),
        ("tomorrow 4pm", 16),
        ("day after 9:30", 9),
    ],
)
def test_natural_language_dates_parse_into_the_requested_hour(
    text: str, expected_hour: int
) -> None:
    parsed = tool_actions._parse_when(text)

    assert parsed.hour == expected_hour
    assert parsed.tzinfo is not None


def test_iso_input_is_accepted_and_converted_to_ist() -> None:
    parsed = tool_actions._parse_when("2027-01-05T09:30:00+00:00")

    assert parsed.tzinfo is not None
    assert parsed.astimezone(IST).hour == 15


def test_relative_offsets_work() -> None:
    parsed = tool_actions._parse_when("in 2 days")

    assert parsed.date() == (clock.now_ist() + timedelta(days=2)).date()


def test_unparseable_time_falls_back_to_the_default_hour() -> None:
    parsed = tool_actions._parse_when("whenever you like", default_hour=14)

    assert parsed.hour == 14


def test_slots_must_start_on_the_hour_or_half_hour() -> None:
    with pytest.raises(ToolError) as excinfo:
        tool_actions._parse_slot("tomorrow 10:07")

    assert excinfo.value.code == "invalid_arguments"


def test_a_slot_in_the_past_is_refused() -> None:
    two_hours_ago = (clock.now_ist() - timedelta(hours=2)).replace(
        minute=0, second=0, microsecond=0
    )

    with pytest.raises(ToolError) as excinfo:
        tool_actions._parse_slot(two_hours_ago.isoformat())

    assert "past" in excinfo.value.message


def test_city_matching_is_case_insensitive_and_canonical() -> None:
    assert tool_actions._valid_city("  bengaluru ") == "Bengaluru"


def test_an_unknown_city_is_refused_with_the_list_of_real_ones() -> None:
    with pytest.raises(ToolError) as excinfo:
        tool_actions._valid_city("Atlantis")

    assert excinfo.value.code == "unsupported_city"
    assert "Bengaluru" in excinfo.value.message


# --- outbound routing for transactional messages ----------------------------


def test_confirmation_goes_out_on_the_preferred_channel_when_consented(ctx, daytime, db):
    context = ctx(preferred_channel="whatsapp", consent_whatsapp=True)

    tool_actions._queue_message(context, "hello", key="k1")

    assert _outbox(db)[0].channel == "whatsapp"


def test_without_channel_consent_the_message_falls_back_to_web_chat(ctx, db):
    context = ctx(preferred_channel="whatsapp", consent_whatsapp=False, consent_email=False)

    tool_actions._queue_message(context, "hello", key="k2")

    assert _outbox(db)[0].channel == "web_chat"


# --- bookings ---------------------------------------------------------------


def test_booking_a_test_ride_writes_every_side_effect(ctx, daytime, db):
    context = ctx(city="Bengaluru")
    slot = _booking_slot()

    result = tool_actions.book_test_ride(
        context, BookTestRideArgs(product_id="ather-450x", slot=slot)
    )

    booking = db.get(Booking, result["booking_id"])
    assert booking.status == "confirmed"
    assert booking.product_id == "ather-450x"
    assert "Bengaluru" in booking.location
    assert context.lead.stage == "test_ride_booked"
    assert context.lead.status == "qualified"
    assert result["confirmation_queued"] is True
    assert any(row.channel == "whatsapp" for row in _outbox(db))
    assert "test_ride_booked" in _audit_actions(db)


def test_booking_the_same_slot_twice_is_idempotent(ctx, daytime, db):
    context = ctx()
    slot = _booking_slot()
    first = tool_actions.book_test_ride(
        context, BookTestRideArgs(product_id="ather-450x", slot=slot)
    )

    second = tool_actions.book_test_ride(
        context, BookTestRideArgs(product_id="ather-450x", slot=slot)
    )

    assert second["booking_id"] == first["booking_id"]
    assert second["note"] == "already booked"
    assert len(list(db.execute(select(Booking)).scalars())) == 1


def test_an_unknown_product_cannot_be_booked(ctx):
    with pytest.raises(ToolError) as excinfo:
        tool_actions.book_test_ride(
            ctx(), BookTestRideArgs(product_id="club-car", slot=_booking_slot())
        )

    assert excinfo.value.code == "not_found"


def test_a_booking_needs_a_phone_number(ctx):
    from app.agent.schemas import BookTestRideArgs

    context = ctx(phone_e164=None)

    with pytest.raises(ToolError) as excinfo:
        tool_actions.book_test_ride(
            context, BookTestRideArgs(product_id="ather-450x", slot=_booking_slot())
        )

    assert excinfo.value.code == "invalid_lead"


def test_a_slot_already_taken_by_someone_else_is_refused(ctx, daytime, db, make_lead):
    other = make_lead(phone_e164="+919800000777")
    db.add(
        Booking(
            lead_id=other.id,
            product_id="ather-450x",
            slot_start=tool_actions._parse_slot(_booking_slot()),
            location="Ather Experience Centre, Bengaluru",
            status="confirmed",
        )
    )
    db.commit()

    with pytest.raises(ToolError) as excinfo:
        tool_actions.book_test_ride(
            ctx(), BookTestRideArgs(product_id="ather-450x", slot=_booking_slot())
        )

    assert excinfo.value.code == "slot_taken"


def test_rescheduling_moves_the_booking_and_tells_the_customer(ctx, daytime, db):
    context = ctx()
    booked = tool_actions.book_test_ride(
        context, BookTestRideArgs(product_id="ather-450x", slot=_booking_slot())
    )
    later = _booking_slot().replace("T10:00", "T11:00")
    before = len(_outbox(db))

    result = tool_actions.reschedule_test_ride(
        context, RescheduleArgs(booking_id=booked["booking_id"], new_slot=later)
    )

    assert result["slot_start"] == later
    assert len(_outbox(db)) == before + 1
    assert "test_ride_rescheduled" in _audit_actions(db)


def test_a_cancelled_booking_cannot_be_rescheduled(ctx, daytime, db):
    context = ctx()
    booked = tool_actions.book_test_ride(
        context, BookTestRideArgs(product_id="ather-450x", slot=_booking_slot())
    )
    tool_actions.cancel_test_ride(
        context, CancelArgs(booking_id=booked["booking_id"], reason="changed mind")
    )

    with pytest.raises(ToolError) as excinfo:
        tool_actions.reschedule_test_ride(
            context,
            RescheduleArgs(
                booking_id=booked["booking_id"],
                new_slot=_booking_slot().replace("T10:00", "T11:00"),
            ),
        )

    assert excinfo.value.code == "invalid_state"


def test_cancelling_records_the_reason(ctx, daytime, db):
    context = ctx()
    booked = tool_actions.book_test_ride(
        context, BookTestRideArgs(product_id="ather-450x", slot=_booking_slot())
    )

    result = tool_actions.cancel_test_ride(
        context, CancelArgs(booking_id=booked["booking_id"], reason="out of town")
    )

    assert result["status"] == "cancelled"
    assert db.get(Booking, booked["booking_id"]).status == "cancelled"
    assert "test_ride_cancelled" in _audit_actions(db)


def test_another_customers_booking_is_invisible(ctx, daytime, db, make_lead):
    owner = ctx()
    booked = tool_actions.book_test_ride(
        owner, BookTestRideArgs(product_id="ather-450x", slot=_booking_slot())
    )
    stranger = ctx(name="Someone Else", phone_e164="+919800000555")

    with pytest.raises(ToolError) as excinfo:
        tool_actions.cancel_test_ride(stranger, CancelArgs(booking_id=booked["booking_id"]))

    assert excinfo.value.code == "not_found"


# --- payments ---------------------------------------------------------------


def test_payment_link_uses_the_configured_booking_amount(ctx, daytime, db):
    from app.settings import business

    context = ctx()
    booked = tool_actions.book_test_ride(
        context, BookTestRideArgs(product_id="ather-450x", slot=_booking_slot())
    )

    result = tool_actions.create_payment_link(
        context, PaymentLinkArgs(booking_id=booked["booking_id"])
    )

    assert result["amount"] == float(business()["payment"]["booking_amount_inr"])
    assert result["link"].startswith("https://pay.simulated.local/")
    assert result["simulated"] is True
    payment = db.get(Payment, result["payment_id"])
    assert payment.status == "pending"
    assert any("pay.simulated.local" in row.body for row in _outbox(db))


def test_no_payment_can_be_taken_for_a_cancelled_booking(ctx, daytime, db):
    context = ctx()
    booked = tool_actions.book_test_ride(
        context, BookTestRideArgs(product_id="ather-450x", slot=_booking_slot())
    )
    tool_actions.cancel_test_ride(
        context, CancelArgs(booking_id=booked["booking_id"], reason="nope")
    )

    with pytest.raises(ToolError) as excinfo:
        tool_actions.create_payment_link(context, PaymentLinkArgs(booking_id=booked["booking_id"]))

    assert excinfo.value.code == "invalid_state"


# --- lead fields, facts, callbacks -----------------------------------------


def test_only_whitelisted_lead_fields_can_be_written(ctx, db):
    context = ctx(city="Bengaluru")

    result = tool_actions.update_lead(
        context,
        UpdateLeadArgs(fields={"city": "Pune", "do_not_contact": True, "stage": "closed"}),
    )

    assert result["updated"]["city"] == {"from": "Bengaluru", "to": "Pune"}
    assert set(result["rejected_fields"]) == {"do_not_contact", "stage"}
    assert context.lead.do_not_contact is False, "the model cannot mark a lead do-not-contact"
    assert "lead_updated" in _audit_actions(db)


def test_an_unchanged_update_writes_no_audit_row(ctx, db):
    context = ctx(city="Bengaluru")

    result = tool_actions.update_lead(context, UpdateLeadArgs(fields={"city": "Bengaluru"}))

    assert result["updated"] == {}
    assert "lead_updated" not in _audit_actions(db)


def test_record_fact_stores_what_the_customer_told_us(ctx):
    result = tool_actions.record_fact(
        ctx(), RecordFactArgs(key="daily_km", value="25 km", confidence=0.9)
    )

    assert result["key"] == "daily_km"
    assert "daily_km" in str(result)


def test_a_callback_needs_consent_for_the_requested_channel(ctx, db):
    context = ctx(consent_call=False)
    db.commit()

    with pytest.raises(ToolError) as excinfo:
        tool_actions.schedule_callback(context, CallbackArgs(when="tomorrow 11:00", channel="call"))

    assert excinfo.value.code == "consent_required"


def test_a_callback_with_consent_becomes_a_pending_followup(ctx, daytime, db):
    context = ctx(consent_call=True, consent_source="test")

    result = tool_actions.schedule_callback(
        context, CallbackArgs(when="tomorrow 11:00", channel="call", reason="asked for a call")
    )

    followup = db.get(FollowUp, result["followup_id"])
    assert followup.channel == "call"
    assert followup.status == "pending"
    assert followup.reason == "asked for a call"


# --- escalation and opt-out -------------------------------------------------


def test_escalation_falls_back_to_safe_values_for_unexpected_arguments(ctx, db):
    context = ctx()

    result = tool_actions.escalate_to_human(
        context,
        EscalateArgs(reason="made_up_reason", severity="apocalyptic", summary="wants a human"),
    )

    assert result["severity"] == "medium"
    assert result["reason"] == "explicit_request"
    assert context.lead.stage == "escalated"
    assert len(list(db.execute(select(Escalation)).scalars())) == 1


def test_a_channel_scoped_opt_out_only_revokes_that_channel(ctx, db):
    context = ctx(consent_whatsapp=True, consent_email=True, consent_call=True)

    result = tool_actions.record_opt_out(context, OptOutArgs(scope="whatsapp"))

    assert result["do_not_contact"] is False
    assert context.lead.consent_whatsapp is False
    assert context.lead.consent_email is True
    assert context.lead.consent_call is True
    assert context.lead.stage == "opted_out"


def test_a_full_opt_out_sets_do_not_contact_and_cancels_pending_followups(ctx, db):
    context = ctx()
    db.add(
        FollowUp(
            lead_id=context.lead.id,
            due_at=clock.now(),
            channel="whatsapp",
            reason="nudge",
            status="pending",
            idempotency_key="pending-1",
        )
    )
    db.commit()

    result = tool_actions.record_opt_out(context, OptOutArgs(scope="all"))

    assert result["do_not_contact"] is True
    assert result["cancelled_followups"] == 1
    assert _audit_actions(db).count("opt_out") == 1


def test_opt_out_detection_from_free_text_returns_none_for_ordinary_messages(ctx):
    assert tool_actions.confirm_opt_out_from_text(ctx(), "What is the range of the 450X?") is None


def test_opt_out_detection_records_a_real_opt_out(ctx, db):
    context = ctx()

    result = tool_actions.confirm_opt_out_from_text(context, "Please stop messaging me")

    assert result is not None
    assert result["do_not_contact"] is True


# --- slot listing -----------------------------------------------------------


def test_slot_listing_offers_upcoming_slots_and_skips_taken_ones(ctx, daytime, db, make_lead):
    from app.agent.schemas import SlotsArgs

    context = ctx(city="Bengaluru")
    first = tool_actions.check_test_ride_slots(
        context, SlotsArgs(city="Bengaluru", date_range="next_3_days")
    )
    assert 1 <= first["count"] <= 6
    assert first["city"] == "Bengaluru"
    assert all(slot["location"] == "Ather Experience Centre, Bengaluru" for slot in first["slots"])

    taken = first["slots"][0]["start"]
    other = make_lead(phone_e164="+919800000444")
    db.add(
        Booking(
            lead_id=other.id,
            product_id="ather-450x",
            slot_start=tool_actions._parse_slot(taken),
            location="Ather Experience Centre, Bengaluru",
            status="confirmed",
        )
    )
    db.commit()

    second = tool_actions.check_test_ride_slots(
        context, SlotsArgs(city="Bengaluru", date_range="next_3_days")
    )
    assert taken not in [slot["start"] for slot in second["slots"]]


def test_a_one_day_slot_search_only_returns_tomorrow(ctx, daytime):
    from app.agent.schemas import SlotsArgs

    result = tool_actions.check_test_ride_slots(
        ctx(city="Bengaluru"), SlotsArgs(city="Bengaluru", date_range="tomorrow")
    )
    tomorrow = (clock.now_ist() + timedelta(days=1)).date()

    assert result["slots"]
    assert all(slot["start"].startswith(tomorrow.isoformat()) for slot in result["slots"])


def test_rescheduling_onto_a_taken_slot_is_refused(ctx, daytime, db, make_lead):
    context = ctx()
    booked = tool_actions.book_test_ride(
        context, BookTestRideArgs(product_id="ather-450x", slot=_booking_slot())
    )
    other = make_lead(phone_e164="+919800000333")
    busy = _booking_slot().replace("T10:00", "T11:00")
    db.add(
        Booking(
            lead_id=other.id,
            product_id="ather-450x",
            slot_start=tool_actions._parse_slot(busy),
            location="Ather Experience Centre, Bengaluru",
            status="confirmed",
        )
    )
    db.commit()

    with pytest.raises(ToolError) as excinfo:
        tool_actions.reschedule_test_ride(
            context, RescheduleArgs(booking_id=booked["booking_id"], new_slot=busy)
        )

    assert excinfo.value.code == "slot_taken"


# --- discounts --------------------------------------------------------------


def test_a_small_discount_is_approved_without_escalation(ctx, db):
    from app.agent.schemas import DiscountArgs

    result = tool_actions.request_discount(
        ctx(), DiscountArgs(product_id="ather-450x", percent=2, justification="customer asked")
    )

    assert result["decision"] == "approved"
    assert result["approved_pct"] == 2
    assert list(db.execute(select(Escalation)).scalars()) == []
    assert "discount_requested" in _audit_actions(db)


def test_a_discount_above_authority_is_escalated_not_negotiated(ctx, db):
    from app.agent.schemas import DiscountArgs

    result = tool_actions.request_discount(
        ctx(), DiscountArgs(product_id="ather-450x", percent=5, justification="asked for 5%")
    )

    assert result["decision"] == "escalated"
    assert result["approved_pct"] == 0.0
    escalations = list(db.execute(select(Escalation)).scalars())
    assert len(escalations) == 1
    assert escalations[0].reason == "discount_above_authority"


def test_a_discount_beyond_the_hard_ceiling_is_denied_and_still_escalated(ctx, db):
    from app.agent.schemas import DiscountArgs

    result = tool_actions.request_discount(
        ctx(), DiscountArgs(product_id="ather-450x", percent=25, justification="asked for 25%")
    )

    assert result["decision"] == "denied"
    escalations = list(db.execute(select(Escalation)).scalars())
    assert escalations and escalations[0].severity == "high"


def test_schedule_followup_is_a_thin_wrapper_over_the_callback(ctx, daytime, db):
    from app.agent.schemas import ScheduleFollowUpArgs

    result = tool_actions.schedule_followup(
        ctx(), ScheduleFollowUpArgs(due_at="tomorrow 11:00", channel="call", reason="call me")
    )

    assert db.get(FollowUp, result["followup_id"]).channel == "call"


@pytest.mark.parametrize(
    ("text", "days_ahead"),
    [("next week 11:00", 7), ("tomorrow 11:00", 1), ("day after 11:00", 2)],
)
def test_day_expressions_move_the_date(text: str, days_ahead: int) -> None:
    parsed = tool_actions._parse_when(text)

    assert parsed.date() == (clock.now_ist() + timedelta(days=days_ahead)).date()


def test_midnight_and_impossible_times_are_handled() -> None:
    assert tool_actions._parse_when("tomorrow 12am").hour == 0
    assert tool_actions._parse_when("tomorrow 25:00", default_hour=9).hour == 9
