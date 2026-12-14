"""Simulated clock.

WHY this exists: a sales-agent demo is mostly *time* — quiet hours, follow-up
gaps, "we'll call you tomorrow", the 8pm report. Waiting real days is impossible
in a live evaluation, so the whole app reads time through `now()` and an admin
endpoint can push it forward ("advance 48 hours"). Nothing else calls
`datetime.now()` directly in business logic.

The offset is persisted in `system_state` so a demo survives a process restart.
"""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), name="Asia/Kolkata")


class Clock:
    """Monotonic offset clock. Thread-safe enough for our single-process demo."""

    def __init__(self) -> None:
        self._offset = timedelta(0)
        self._real_baseline = datetime.now(UTC)

    def now(self) -> datetime:
        """Current (possibly simulated) time in UTC, timezone-aware."""
        return datetime.now(UTC) + self._offset

    def now_ist(self) -> datetime:
        return self.now().astimezone(IST)

    def advance(self, *, hours: float = 0, minutes: float = 0, days: float = 0) -> datetime:
        self._offset += timedelta(hours=hours, minutes=minutes, days=days)
        return self.now()

    def set_offset(self, offset: timedelta) -> datetime:
        self._offset = offset
        return self.now()

    def reset(self) -> datetime:
        self._offset = timedelta(0)
        return self.now()

    @property
    def offset_seconds(self) -> float:
        return self._offset.total_seconds()

    def state(self) -> dict[str, object]:
        return {
            "simulated_now": self.now().isoformat(),
            "offset_seconds": self.offset_seconds,
            "offset_human": str(self._offset),
        }


CLOCK = Clock()


def now() -> datetime:
    """The only sanctioned way to get 'now' for business logic."""
    return CLOCK.now()


def now_ist() -> datetime:
    return CLOCK.now_ist()


def as_utc(value):
    """Attach UTC to naive datetimes.

    SQLite (the zero-setup demo database) does not preserve tzinfo, so every value that
    crosses the DB boundary is normalised here rather than sprinkling `tzinfo=` checks
    through the business logic. Postgres returns aware values and this is a no-op.
    """
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


# --- persistence hooks (wired in app/main.py; no-op when unused) -------------
_persist_hook = None


def register_persistence(hook) -> None:
    """`hook(offset_seconds)` is called on every mutation, e.g. to write a row."""
    global _persist_hook
    _persist_hook = hook


def _persist() -> None:
    if _persist_hook is not None:
        # Never let persistence break a demo clock change.
        with contextlib.suppress(Exception):
            _persist_hook(CLOCK.offset_seconds)


_advance = CLOCK.advance
_set_offset = CLOCK.set_offset
_reset = CLOCK.reset


def advance(**kwargs) -> datetime:
    result = _advance(**kwargs)
    _persist()
    return result


def set_offset(offset: timedelta) -> datetime:
    result = _set_offset(offset)
    _persist()
    return result


def reset() -> datetime:
    result = _reset()
    _persist()
    return result
