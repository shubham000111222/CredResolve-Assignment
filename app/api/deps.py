"""API dependencies: admin auth + a tiny in-process rate limiter."""

from __future__ import annotations

import secrets
import threading
import time

from fastapi import Header, HTTPException

from app.settings import settings


def require_admin(x_admin_token: str | None = Header(default=None)) -> str:
    """Admin routes (catalog/policy/clock/failure toggles) require the token."""
    expected = settings().admin_token
    if not x_admin_token or not secrets.compare_digest(x_admin_token, expected):
        raise HTTPException(status_code=401, detail="admin token required")
    return "admin"


class RateLimiter:
    """Fixed-window limiter. Good enough for a single process; Redis in production.

    Keys are swept periodically. Without that, a public endpoint accumulates one entry per
    client address forever — a slow memory leak that only shows up in a long-running
    deployment, which is exactly when nobody is watching.
    """

    def __init__(self, sweep_every: int = 512) -> None:
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()
        self._calls = 0
        self._sweep_every = max(1, sweep_every)

    def allow(
        self, key: str, limit: int, window_seconds: int = 60, *, now: float | None = None
    ) -> bool:
        current = time.time() if now is None else now
        with self._lock:
            self._calls += 1
            if self._calls % self._sweep_every == 0:
                self._sweep(current, window_seconds)
            hits = [t for t in self._hits.get(key, []) if current - t < window_seconds]
            if len(hits) >= limit:
                self._hits[key] = hits
                return False
            hits.append(current)
            self._hits[key] = hits
            return True

    def _sweep(self, now: float, window_seconds: int) -> None:
        stale = [
            key
            for key, hits in self._hits.items()
            if not hits or now - hits[-1] >= window_seconds
        ]
        for key in stale:
            self._hits.pop(key, None)

    def size(self) -> int:
        with self._lock:
            return len(self._hits)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
            self._calls = 0


LIMITER = RateLimiter()


def limit_chat(client_key: str) -> None:
    from app.policy_store import get_policy

    limit = int(get_policy().get("rate_limit", {}).get("chat_requests_per_minute", 30))
    if not LIMITER.allow(f"chat:{client_key}", limit):
        raise HTTPException(status_code=429, detail="Too many messages. Please slow down.")
