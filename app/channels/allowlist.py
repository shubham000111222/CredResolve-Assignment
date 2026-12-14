"""Outbound allowlist.

The assignment is explicit: no real customer is contacted. In `simulated` mode
nothing leaves the process. In `live` mode an address must additionally appear in
`OUTBOUND_ALLOWLIST`, so a mis-seeded CSV cannot page a stranger.
"""

from __future__ import annotations

import re

from app.settings import settings


def normalise(address: str | None) -> str:
    if not address:
        return ""
    value = address.strip().lower()
    if "@" in value:
        return value
    return re.sub(r"\D", "", value)


def is_allowlisted(address: str | None, entries: list[str] | None = None) -> bool:
    allow = entries if entries is not None else settings().allowlist_entries
    needle = normalise(address)
    if not needle:
        return False
    return any(normalise(entry) == needle for entry in allow)


def allowlist_required() -> bool:
    return settings().outbound_mode == "live"
