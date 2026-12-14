"""The documented rate limit is real: the chat route returns 429 past the policy limit.

The README and security doc both claim 30 chat requests/minute per client. This test
turns that claim into something a reviewer can check, rather than a comment in code.
"""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_chat_route_rejects_requests_over_the_policy_limit():
    from app.api.deps import LIMITER
    from app.db.models import Lead
    from app.db.session import SessionLocal
    from app.main import app
    from app.policy_store import get_policy

    LIMITER.reset()
    db = SessionLocal()
    lead = Lead(
        name="Rate Limited",
        phone_e164="+919700000077",
        city="Pune",
        source="test",
        status="engaged",
        stage="qualified",
        consent_whatsapp=True,
        consent_source="test",
    )
    db.add(lead)
    db.commit()
    lead_id = lead.id
    db.close()

    limit = int(get_policy()["rate_limit"]["chat_requests_per_minute"])
    statuses = []
    with TestClient(app) as client:
        for _ in range(limit + 2):
            response = client.post("/api/chat", json={"lead_id": lead_id, "message": "Range?"})
            statuses.append(response.status_code)
    LIMITER.reset()

    assert statuses.count(200) == limit
    assert statuses[-1] == 429
    assert 429 not in statuses[:limit]


def test_health_endpoints_are_not_rate_limited():
    from app.api.deps import LIMITER
    from app.main import app

    LIMITER.reset()
    with TestClient(app) as client:
        for _ in range(40):
            assert client.get("/healthz").status_code == 200


def test_stale_client_keys_are_swept():
    """A public endpoint must not accumulate one entry per address forever."""
    from app.api.deps import RateLimiter

    limiter = RateLimiter(sweep_every=5)
    for index in range(20):
        assert limiter.allow(f"client-{index}", limit=10, window_seconds=60, now=1000.0)
    assert limiter.size() == 20

    # Long after those hits expired, a sweep is triggered by the counter.
    for _ in range(5):
        limiter.allow("fresh", limit=10, window_seconds=60, now=2000.0)

    assert limiter.size() == 1
    assert limiter.allow("fresh", limit=10, window_seconds=60, now=2000.0)


def test_active_clients_survive_a_sweep():
    from app.api.deps import RateLimiter

    limiter = RateLimiter(sweep_every=3)
    limiter.allow("active", limit=5, window_seconds=60, now=1000.0)
    limiter.allow("idle", limit=5, window_seconds=60, now=1000.0)
    limiter.allow("active", limit=5, window_seconds=60, now=1030.0)  # triggers sweep

    assert limiter.size() == 2
    assert limiter.allow("active", limit=5, window_seconds=60, now=1031.0)
