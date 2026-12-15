"""The offline provider is a test double, so its routing rules need tests of their own.

Every branch here exists because a real customer phrasing fell through it — the golden-QA
and persona suites are what found them, and these keep them fixed.
"""

from __future__ import annotations

import pytest

from app.agent import mock_llm


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("How much is the extended warranty?", "extended warranty"),
        ("What does the battery protection plan cost?", "battery protection"),
        ("How much is the annual service pack?", "service pack"),
        ("What does the fast charger cost?", "fast charger"),
    ],
)
def test_a_plan_question_resolves_to_a_catalogue_phrase(text: str, expected: str) -> None:
    assert mock_llm._plan_guess(text) == expected


def test_plan_regex_matches_the_common_phrasings() -> None:
    assert mock_llm.PLAN_RE.search("extended warranty")
    assert mock_llm.PLAN_RE.search("accessories")
    assert not mock_llm.PLAN_RE.search("what is the range")


def test_warranty_regex_matches_the_noun_not_only_the_verb() -> None:
    """`\\bwarrant\\b` does not match "warranty" — that bug hid a whole question class."""
    assert mock_llm.WARRANTY_RE.search("what is the warranty")
    assert mock_llm.WARRANTY_RE.search("warranties explained")


def test_the_chunk_that_answers_the_question_wins():
    chunks = [
        {"text": "EMI = P x r x (1+r)^n / ((1+r)^n - 1)"},
        {"text": "A booking amount of 2,500 confirms your order and is refundable."},
    ]

    best = mock_llm.MockPolicy._best_chunk(chunks, "how much is the booking amount?")

    assert best is chunks[1]


def test_the_rerank_falls_back_to_the_first_chunk_when_nothing_overlaps():
    chunks = [{"text": "alpha beta gamma"}, {"text": "delta epsilon"}]

    best = mock_llm.MockPolicy._best_chunk(chunks, "zzz")

    assert best is chunks[0]


def test_a_day_part_picks_the_matching_slot():
    slots = [
        {"start": "2026-12-19T10:00:00+05:30", "location": "Bengaluru"},
        {"start": "2026-12-20T11:00:00+05:30", "location": "Bengaluru"},
    ]

    chosen = mock_llm.MockPolicy._choose_slot(slots, "sunday works for me")

    assert chosen is slots[1]


def test_one_broken_plan_question_does_not_crash_the_router():
    assert mock_llm._plan_guess("") is None
    assert mock_llm._plan_guess("is the boot big enough") is None


def test_the_product_being_asked_about_wins_over_the_first_one_named():
    # Seen in a real turn: "comparing the 450X and the Rizta — what does the 450X cost?" used to
    # answer about the Rizta, because "_product_from" took the first alias in the table.
    text = "Hi, I'm comparing the 450X and the Rizta. What does the 450X cost?"

    assert mock_llm._product_from(text) == "ather-450x"


def test_an_even_mention_picks_the_one_raised_first():
    assert mock_llm._product_from("is the rizta or the 450x better for me?") == "rizta-s"
    assert mock_llm._product_from("Ather 450 Apex vs 450X?") == "ather-450-apex"
    assert mock_llm._product_from("no idea yet") is None


def test_naming_a_day_that_is_not_free_is_said_out_loud():
    """Seen in the README capture: "this Saturday" answered with Wednesday slots and no remark."""
    from app.agent.mock_llm import MockPolicy

    policy = MockPolicy.__new__(MockPolicy)
    messages = [{"role": "user", "content": "Bengaluru. I can do a test ride this Saturday."}]
    results = [
        {
            "ok": True,
            "tool": "check_test_ride_slots",
            "data": {
                "slots": [
                    {"start": "2026-12-16T10:00:00+05:30", "location": "Bengaluru"},
                    {"start": "2026-12-16T11:00:00+05:30", "location": "Bengaluru"},
                ]
            },
        }
    ]

    reply = policy._finalise(messages, results)

    assert "don't have this saturday" in reply.lower()
    assert "Wed 16 Dec" in reply


def test_a_matching_day_still_gets_the_plain_offer():
    from app.agent.mock_llm import MockPolicy

    policy = MockPolicy.__new__(MockPolicy)
    messages = [{"role": "user", "content": "Saturday works, Bengaluru."}]
    results = [
        {
            "ok": True,
            "tool": "check_test_ride_slots",
            "data": {"slots": [{"start": "2026-12-19T10:00:00+05:30", "location": "Bengaluru"}]},
        }
    ]

    reply = policy._finalise(messages, results)

    assert "I have these free" in reply
    assert "don't have this saturday" not in reply.lower()


def test_a_variant_name_beats_its_own_prefix():
    """ "Rizta Z" must not be answered with the Rizta S: the shorter alias is a prefix."""
    assert mock_llm._product_from("What is the ex-showroom price of the Rizta Z?") == "rizta-z"
    assert mock_llm._product_from("and the Rizta S?") == "rizta-s"
    assert mock_llm._product_from("the 450 Apex please") == "ather-450-apex"
