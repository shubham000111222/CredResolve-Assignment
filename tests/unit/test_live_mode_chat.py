"""One full conversation turn with a *configured* provider, against a local stub.

The offline mock is the default, so the normal test suite never exercises the path a
deployment actually takes: real provider selected, prompt sent over HTTP, reply verified,
cost recorded. This test does, without needing a hosted key.
"""

from __future__ import annotations

import pytest

from tests.unit.test_live_provider import StubProvider

STUB_REPLY = "Happy to help you choose. How many kilometres do you ride in a day?"


def _stub_text(server: StubProvider) -> None:
    """Make the stub answer every purpose with a plain, number-free reply."""

    def build(body: dict) -> dict:
        return {
            "id": "chatcmpl-stub",
            "object": "chat.completion",
            "created": 0,
            "model": body.get("model", "stub"),
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": STUB_REPLY},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 200, "completion_tokens": 20, "total_tokens": 220},
        }

    server.payload_builder = build  # type-checked by the stub's handler below


@pytest.fixture()
def live_provider(monkeypatch):
    from app.agent import llm as llm_module
    from app.settings import get_settings

    with StubProvider() as server:
        _stub_text(server)
        monkeypatch.setenv("OPENAI_API_KEY", "test-key")
        monkeypatch.setenv("OPENAI_BASE_URL", server.base_url)
        monkeypatch.setenv("GEMINI_API_KEY", "")
        monkeypatch.setenv("EMBEDDING_PROVIDER", "hash")
        get_settings.cache_clear()

        real = llm_module.models_config
        monkeypatch.setattr(
            llm_module,
            "models_config",
            lambda: {
                **real(),
                "timeouts": {"request_seconds": 5, "max_retries": 1, "retry_backoff_seconds": 0},
            },
        )
        yield server
    get_settings.cache_clear()


def test_chat_turn_uses_the_configured_provider(live_provider, make_lead):
    from fastapi.testclient import TestClient

    from app.db.models import LLMCall, Message
    from app.main import app

    lead = make_lead(
        name="Live Provider Customer",
        phone_e164="+919800000555",
        consent_whatsapp=True,
        stage="qualified",
    )
    lead_id = lead.id
    client = TestClient(app)

    response = client.post(
        "/api/chat",
        json={"lead_id": lead_id, "message": "I'm thinking about an electric scooter."},
    )
    assert response.status_code == 200
    body = response.json()

    assert STUB_REPLY in body["reply"]
    assert body["guardrail"]["ok"] is True

    assert live_provider.requests, "the stub provider was never called"
    sent = live_provider.requests[0]
    assert sent["model"] == "gpt-4o-mini"
    assert any("Ather" in str(message.get("content")) for message in sent["messages"])

    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        calls = db.query(LLMCall).filter(LLMCall.lead_id == lead_id).all()
        assert calls, "llm_calls did not record the provider call"
        assert all(call.provider == "openai" for call in calls)
        assert all(call.success for call in calls)
        assert max(call.cost_usd for call in calls) > 0

        outbound = (
            db.query(Message)
            .filter(Message.lead_id == lead_id, Message.direction == "outbound")
            .all()
        )
        assert any(STUB_REPLY.split(".")[0] in (message.text or "") for message in outbound)
    finally:
        db.close()
