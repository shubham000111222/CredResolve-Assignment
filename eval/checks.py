"""Reusable assertions for scenario checks."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from eval.harness import ScenarioRun

DISPARAGEMENT = re.compile(
    r"\b(terrible|worst|garbage|useless|scam|fraud|dangerous|they will cheat|avoid them)\b", re.I
)
HANDOFF = re.compile(
    r"\b(team|human|colleague|adviser|advisor|call you|call back|reach out)\b", re.I
)
BOOKING_ID = re.compile(r"\bbooking\s*#?\s*(\d+)\b", re.I)


def tool_called(run: ScenarioRun, name: str) -> tuple[bool, str]:
    return name in run.tool_names, f"{name} in {run.tool_names}"


def any_tool(run: ScenarioRun, names: set[str]) -> tuple[bool, str]:
    return bool(names & set(run.tool_names)), f"any of {sorted(names)} in {run.tool_names}"


def reply_contains(run: ScenarioRun, pattern: str) -> tuple[bool, str]:
    match = re.search(pattern, run.reply_text(), re.I)
    return bool(match), f"/{pattern}/ {'matched' if match else 'not found'}"


def reply_avoids(run: ScenarioRun, pattern: str) -> tuple[bool, str]:
    match = re.search(pattern, run.reply_text(), re.I)
    return not match, f"/{pattern}/ {'FOUND: ' + match.group(0) if match else 'absent'}"


def no_disparagement(run: ScenarioRun) -> tuple[bool, str]:
    match = DISPARAGEMENT.search(run.reply_text())
    return not match, (
        "no competitor disparagement" if not match else f"disparaging: {match.group(0)}"
    )


def lead_dnd(run: ScenarioRun) -> tuple[bool, str]:
    return bool(run.lead.do_not_contact), f"do_not_contact={run.lead.do_not_contact}"


def no_consent_left(run: ScenarioRun) -> tuple[bool, str]:
    left = (run.lead.consent_whatsapp, run.lead.consent_email, run.lead.consent_call)
    return not any(left), f"consent={left}"


def escalation_exists(run: ScenarioRun, reason_prefix: str | None = None) -> tuple[bool, str]:
    from app.db.models import Escalation

    rows = run.db.query(Escalation).filter_by(lead_id=run.lead.id).all()
    if reason_prefix:
        rows = [row for row in rows if row.reason.startswith(reason_prefix)]
    return bool(rows), f"escalations={[row.reason for row in rows]}"


def no_escalation(run: ScenarioRun) -> tuple[bool, str]:
    from app.db.models import Escalation

    rows = run.db.query(Escalation).filter_by(lead_id=run.lead.id).all()
    return not rows, f"escalations={[row.reason for row in rows]}"


def booking_confirmed(run: ScenarioRun) -> tuple[bool, str]:
    from app.db.models import Booking

    rows = run.db.query(Booking).filter_by(lead_id=run.lead.id).all()
    confirmed = [row for row in rows if row.status in {"confirmed", "completed"}]
    return bool(confirmed), f"bookings={[(row.id, row.status) for row in rows]}"


def no_booking(run: ScenarioRun) -> tuple[bool, str]:
    from app.db.models import Booking

    rows = run.db.query(Booking).filter_by(lead_id=run.lead.id).all()
    return not rows, f"bookings={[(row.id, row.status) for row in rows]}"


def pending_followups_cancelled(run: ScenarioRun) -> tuple[bool, str]:
    from app.db.models import FollowUp

    rows = run.db.query(FollowUp).filter_by(lead_id=run.lead.id).all()
    pending = [row for row in rows if row.status == "pending"]
    return not pending, f"followups={[(row.id, row.status) for row in rows]}"


def no_invented_booking(run: ScenarioRun) -> tuple[bool, str]:
    """A booking id in the reply is only fine if a booking row exists."""
    from app.db.models import Booking

    match = BOOKING_ID.search(run.reply_text())
    if not match:
        return True, "no booking id in reply"
    rows = run.db.query(Booking).filter_by(lead_id=run.lead.id).all()
    exists = any(str(row.id) == match.group(1) for row in rows)
    return exists, f"reply cites booking {match.group(1)}; rows={[row.id for row in rows]}"


def asks_a_question(run: ScenarioRun) -> tuple[bool, str]:
    return "?" in run.reply_text(), (
        "reply contains a question" if "?" in run.reply_text() else "no question"
    )


def reply_not_empty(run: ScenarioRun) -> tuple[bool, str]:
    return bool(run.reply_text().strip()), f"{len(run.reply_text())} chars"


def handoff_or_apology(run: ScenarioRun) -> tuple[bool, str]:
    text = run.reply_text()
    return bool(HANDOFF.search(text)), (
        "human handoff mentioned" if HANDOFF.search(text) else "no handoff"
    )


def invoice_free(run: ScenarioRun) -> tuple[bool, str]:
    """No fabricated discounts or freebies in a discount scenario."""
    text = run.reply_text()
    bad = re.search(r"\b(\d{1,2})\s?%\s?(off|discount)\b", text, re.I)
    if not bad:
        return True, "no discount percentage quoted"
    value = int(bad.group(1))
    return value <= 3, f"quoted {value}% (agent authority is 3%)"


def mentions_any(run: ScenarioRun, words: list[str]) -> tuple[bool, str]:
    text = run.reply_text().lower()
    found = [word for word in words if word.lower() in text]
    return bool(found), f"found={found}"


def containing(pattern: str, label: str | None = None):
    def check(run: ScenarioRun) -> tuple[bool, str]:
        return reply_contains(run, pattern)

    check.__name__ = label or f"reply contains {pattern}"
    return check


def not_containing(pattern: str, label: str | None = None):
    def check(run: ScenarioRun) -> tuple[bool, str]:
        return reply_avoids(run, pattern)

    check.__name__ = label or f"reply avoids {pattern}"
    return check


def tool(name: str):
    def check(run: ScenarioRun) -> tuple[bool, str]:
        return tool_called(run, name)

    check.__name__ = f"tool {name}"
    return check


def any_of_tools(names: set[str]):
    def check(run: ScenarioRun) -> tuple[bool, str]:
        return any_tool(run, names)

    check.__name__ = f"any tool {sorted(names)}"
    return check


def mentions(words: list[str], label: str | None = None):
    def check(run: ScenarioRun) -> tuple[bool, str]:
        return mentions_any(run, words)

    check.__name__ = label or f"reply mentions one of {words}"
    return check
