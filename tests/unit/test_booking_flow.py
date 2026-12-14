"""Booking a test ride across two turns — the flow a customer actually walks.

Everything here was found by looking at a screenshot of the real UI: a slot list answered with
"the first one works, book it please" fell through to qualification and never booked, the city in
the request was ignored in favour of the brand default, and "confirm the 0% loan, no paperwork"
was read as a booking because the affirmation regex contains the word *confirm*.
"""

from __future__ import annotations


def _handle(db, lead, text: str):
    from app.agent.orchestrator import SalesAgent
    from app.postprocess import process_turn

    return SalesAgent(post_process=process_turn).handle_message(db, lead, text, channel="web_chat")


def _calls(turn) -> list[str]:
    return [call["name"] for call in (turn.tool_calls or [])]


def test_accepting_an_offered_slot_books_it(db, make_lead):
    lead = make_lead(city="Kochi")
    _handle(db, lead, "I'd like a test ride this Saturday in Kochi, morning if possible.")

    turn = _handle(db, lead, "The first one works, book it please.")

    assert "book_test_ride" in _calls(turn)
    assert "Booked:" in turn.reply


def test_the_booking_stays_in_the_city_the_customer_asked_for(db, make_lead):
    lead = make_lead(city="Kochi")
    first = _handle(db, lead, "Any test ride slots this Saturday in Kochi?")

    assert "Kochi" in first.reply
    assert "Bengaluru" not in first.reply


def test_a_finance_question_is_not_a_booking(db, make_lead):
    """BOOKING_RE contains "confirm", so this used to route to check_test_ride_slots."""
    lead = make_lead()

    turn = _handle(db, lead, "Confirm I'll get a 0% interest loan, no paperwork.")

    assert "book_test_ride" not in _calls(turn)
    assert "check_test_ride_slots" not in _calls(turn)
    assert "estimate_emi" in _calls(turn)
    assert "illustrative" in turn.reply
    assert "0%" not in turn.reply, "a 0% loan is not an Ather offer and must not be confirmed"


def test_a_named_day_with_no_slots_is_admitted(db, make_lead):
    lead = make_lead(city="Bengaluru")

    turn = _handle(db, lead, "I can only do a test ride this Saturday.")

    assert "don't have this saturday free" in turn.reply.lower()
    assert "Wed 16 Dec" in turn.reply, "the alternative offered must be a real slot"
