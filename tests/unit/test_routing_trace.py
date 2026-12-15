"""The trace must not describe a model call that never happened.

Offline, the routing decision prefers gpt-4o-mini and the offline double answers instead. The
trace shows both facts: what was preferred, and what actually served the turn.
"""

from __future__ import annotations


def _decision():
    from app.agent.router import RoutingDecision

    return RoutingDecision(
        model_spec={"provider": "openai", "model": "gpt-4o-mini"},
        reason="default cheap model",
        escalated=False,
    )


def _offline(monkeypatch) -> None:
    from app.settings import get_settings

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    get_settings.cache_clear()


def test_offline_the_trace_says_the_mock_answered(monkeypatch):
    _offline(monkeypatch)

    payload = _decision().as_dict()

    assert payload["model"] == {"provider": "openai", "model": "gpt-4o-mini"}
    assert payload["served_by"] == {"provider": "mock", "model": "mock (offline)"}


def test_with_credentials_the_trace_names_the_model_that_ran(monkeypatch):
    from app.settings import get_settings

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-real-key")
    get_settings.cache_clear()

    payload = _decision().as_dict()

    assert payload["served_by"] == {"provider": "openai", "model": "gpt-4o-mini"}
    get_settings.cache_clear()
