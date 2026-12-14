"""Deterministic clamp applied to every planner decision.

The planner is allowed to want things. This module decides what actually happens:
send window, consent, attempt caps, minimum gaps, stop conditions, escalation.
Every clamp is recorded in `policy_decision_json` with a human-readable reason, which
is what makes the follow-up queue auditable in a review.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any

from app.clock import IST, as_utc
from app.db.models import Lead


@dataclass
class PolicyDecision:
    action: str  # send | wait | stop | escalate
    due_at: datetime | None
    channel: str
    allowed: bool
    reasons: list[str] = field(default_factory=list)
    clamped: bool = False
    attempt_no: int = 1

    def as_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "due_at": self.due_at.isoformat() if self.due_at else None,
            "channel": self.channel,
            "allowed": self.allowed,
            "reasons": self.reasons,
            "clamped": self.clamped,
            "attempt_no": self.attempt_no,
        }


def _hhmm(value: str) -> time:
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def _consented_channels(lead: Lead) -> list[str]:
    channels = []
    if lead.consent_whatsapp:
        channels.append("whatsapp")
    if lead.consent_email:
        channels.append("email")
    if lead.consent_call:
        channels.append("call")
    return channels


def pick_channel(lead: Lead, requested: str | None) -> tuple[str | None, str]:
    allowed = _consented_channels(lead)
    if requested and requested in allowed:
        return requested, f"requested channel {requested} is consented"
    if lead.preferred_channel and lead.preferred_channel in allowed:
        return (
            lead.preferred_channel,
            f"fell back to consented preferred channel {lead.preferred_channel}",
        )
    if allowed:
        return allowed[0], f"fell back to first consented channel {allowed[0]}"
    return None, "no consented outbound channel"


def clamp(
    lead: Lead,
    *,
    requested_action: str,
    requested_when: datetime | None,
    requested_channel: str | None,
    attempt_no: int,
    last_attempt_at: datetime | None,
    now: datetime,
    policy: dict[str, Any],
    negative_sentiment: bool = False,
    stalled_high_value: bool = False,
) -> PolicyDecision:
    cfg = policy.get("followups", {})
    reasons: list[str] = []
    clamped = False
    # Normalise anything that came from SQLite (naive) before comparing.
    now = as_utc(now)
    last_attempt_at = as_utc(last_attempt_at)
    requested_when = as_utc(requested_when)

    if lead.do_not_contact:
        return PolicyDecision(
            "stop", None, requested_channel or "none", False, ["lead is do-not-contact"]
        )

    if lead.status in {"closed", "lost", "converted"}:
        return PolicyDecision(
            "stop", None, requested_channel or "none", False, [f"lead status is {lead.status}"]
        )

    if lead.stage in {"test_ride_booked", "booking_paid", "opted_out", "invalid"}:
        return PolicyDecision(
            "stop", None, requested_channel or "none", False, [f"lead stage is {lead.stage}"]
        )

    max_attempts = int(cfg.get("max_attempts", 4))
    if attempt_no > max_attempts:
        return PolicyDecision(
            "stop",
            None,
            requested_channel or "none",
            False,
            [f"max attempts reached ({max_attempts})"],
        )

    if negative_sentiment:
        return PolicyDecision(
            "escalate",
            None,
            requested_channel or "none",
            False,
            ["negative sentiment spike — a human should take over"],
        )

    if stalled_high_value:
        return PolicyDecision(
            "escalate",
            None,
            requested_channel or "none",
            False,
            [f"high-value lead stalled after {attempt_no - 1} attempt(s)"],
        )

    if requested_action == "stop":
        return PolicyDecision(
            "stop", None, requested_channel or "none", False, ["planner said stop"]
        )

    if requested_action == "escalate":
        return PolicyDecision(
            "escalate", None, requested_channel or "none", False, ["planner requested escalation"]
        )

    channel, channel_reason = pick_channel(lead, requested_channel)
    reasons.append(channel_reason)
    if channel is None:
        return PolicyDecision("stop", None, "none", False, reasons)

    # Requested time, defaulting to the next slot gap.
    gaps = [float(x) for x in cfg.get("min_gap_hours", [4, 24, 72, 168])]
    gap_hours = gaps[min(attempt_no - 1, len(gaps) - 1)]
    requested_when = requested_when or now
    due = requested_when
    if last_attempt_at is not None:
        earliest = last_attempt_at + timedelta(hours=gap_hours)
        if due < earliest:
            due = earliest
            reasons.append(f"moved to satisfy the {gap_hours:g}h minimum gap between attempts")
            clamped = True

    # Send window (quiet hours) — outbound only, applied to the scheduled time.
    window = cfg.get("send_window", {"start": "09:00", "end": "20:00", "timezone": "Asia/Kolkata"})
    start, end = _hhmm(window.get("start", "09:00")), _hhmm(window.get("end", "20:00"))
    local = due.astimezone(IST)
    if local.time() < start:
        due = local.replace(hour=start.hour, minute=start.minute, second=0, microsecond=0)
        reasons.append("moved into the 09:00 send window")
        clamped = True
    elif local.time() >= end:
        tomorrow = local + timedelta(days=1)
        due = tomorrow.replace(hour=start.hour, minute=start.minute, second=0, microsecond=0)
        reasons.append("moved to tomorrow 09:00 (after quiet hours)")
        clamped = True

    if requested_action == "wait":
        return PolicyDecision(
            "wait", due, channel, True, reasons + ["planner asked to wait"], clamped, attempt_no
        )

    reasons.append(f"attempt {attempt_no} of {max_attempts}")
    return PolicyDecision("send", due, channel, True, reasons, clamped, attempt_no)


def should_escalate_stalled(
    lead: Lead, *, attempt_no: int, policy: dict[str, Any], hours_since_last: float
) -> bool:  # noqa: ARG001 - policy kept for signature stability / future thresholds
    # A lead that scores well but has gone quiet for days is worth a human, not a bot.
    high_value_stalled = bool(
        lead.score and lead.score >= 0.6 and attempt_no >= 3 and hours_since_last >= 48
    )
    unscored_stalled = lead.score is None and attempt_no >= 4
    return high_value_stalled or unscored_stalled
