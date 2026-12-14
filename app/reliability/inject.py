"""Failure injection.

WHY in the product, not just in tests: the assignment requires demonstrating how the
system behaves when an external API or model fails *during the live demo*. The
admin panel toggles these flags; every component checks them at the point of use.

Flags:
  llm_primary_down   primary provider raises ProviderDown (fallback should answer)
  llm_all_down       every provider raises -> orchestrator safe-fallback path
  llm_timeout        providers hang until timeout
  malformed_json     structured outputs return invalid JSON (planner/analysis)
  tool_error         every tool call raises a ToolError
  tool_error:<name>  one specific tool fails (e.g. tool_error:book_test_ride)
  embedding_down     embedding provider unavailable (retriever goes keyword-only)
  db_slow            add latency to a DB touchpoint to test timeouts/degradation
"""

from __future__ import annotations

import logging
import threading
import time

from app.settings import settings

log = logging.getLogger(__name__)
_lock = threading.Lock()
_runtime: set[str] = set()


def active() -> set[str]:
    """Environment flags plus admin toggles, for display in AI Ops."""
    with _lock:
        return set(settings().failures) | set(_runtime)


def is_on(flag: str) -> bool:
    flags = active()
    return flag in flags


def tool_failing(name: str | None = None) -> bool:
    flags = active()
    return "tool_error" in flags or (name is not None and f"tool_error:{name}" in flags)


def trigger(flag: str, value: bool = True) -> set[str]:
    with _lock:
        if value:
            _runtime.add(flag)
        else:
            _runtime.discard(flag)
    log.warning("failure_injection_changed", extra={"extra_fields": {"flag": flag, "on": value}})
    return active()


def clear() -> set[str]:
    with _lock:
        _runtime.clear()
    return active()


def maybe_slow(seconds: float = 1.5) -> None:
    """Used by DB/tool touchpoints when `db_slow` is on."""
    if is_on("db_slow"):
        time.sleep(seconds)


class ProviderDown(RuntimeError):
    pass


class ToolFailure(RuntimeError):
    pass


class InjectedTimeout(TimeoutError):
    pass
