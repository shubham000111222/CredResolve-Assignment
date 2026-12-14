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
    """Fixed-window limiter. Good enough for a single-process demo; Redis in prod."""

    def __init__(self) -> None:
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window_seconds: int = 60) -> bool:
        now = time.time()
        with self._lock:
            hits = [t for t in self._hits.get(key, []) if now - t < window_seconds]
            if len(hits) >= limit:
                self._hits[key] = hits
                return False
            hits.append(now)
            self._hits[key] = hits
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


LIMITER = RateLimiter()


def limit_chat(client_key: str) -> None:
    from app.policy_store import get_policy

    limit = int(get_policy().get("rate_limit", {}).get("chat_requests_per_minute", 30))
    if not LIMITER.allow(f"chat:{client_key}", limit):
        raise HTTPException(status_code=429, detail="Too many messages. Please slow down.")
