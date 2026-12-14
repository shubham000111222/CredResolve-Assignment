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
