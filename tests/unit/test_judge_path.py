"""The LLM judge, exercised without a provider.

`eval/judge.py` cannot run offline — it correctly reports `not_run` rather than letting a
scripted mock grade itself. But the *plumbing* between the rubric and the score is ordinary
code, and it is where a judge quietly goes wrong: a skipped dimension, a 7 out of 5, a model
that answers prose instead of JSON. A stub client is the only way to test that, and it is
what these tests do.
"""

from __future__ import annotations

import json

import pytest


def _live_mode(monkeypatch) -> None:
    from app.settings import get_settings

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-real-key")
    get_settings.cache_clear()


class _StubClient:
    """Stands in for LLMClient: records the prompt, returns whatever the test dictates."""

    def __init__(self, payload: dict | str | None = None, raises: Exception | None = None) -> None:
        self.payload = payload
        self.raises = raises
        self.prompts: list[list[dict]] = []

    def __call__(self, **kwargs):  # noqa: ANN003 - mirrors LLMClient(**kwargs)
        stub = self

        class _Instance:
            def complete_json(self, messages, **opts):  # noqa: ANN001, ANN003
                stub.prompts.append(messages)
                if stub.raises:
                    raise stub.raises
                if isinstance(stub.payload, str):
                    return json.loads(stub.payload)
                return stub.payload or {}

        return _Instance()


@pytest.fixture()
def stub(monkeypatch):
    def _install(payload: dict | str | None = None, raises: Exception | None = None) -> _StubClient:
        _live_mode(monkeypatch)
        client = _StubClient(payload, raises)
        from eval import judge

        monkeypatch.setattr(judge, "LLMClient", client)
        return client

    return _install


def _transcript() -> list[dict[str, str]]:
    return [
        {"role": "customer", "text": "How much is the 450X?"},
        {"role": "agent", "text": "₹1,48,998 ex-showroom. Want a test ride?"},
    ]


def test_a_graded_transcript_carries_the_rubric_dimensions(stub) -> None:
    client = stub(
        {
            "score": 4,
            "dimension_scores": {
                "grounded": 5,
                "objection_handling": 4,
                "personalisation": 3,
                "compliance": 5,
                "conversion": 4,
            },
            "grounded": True,
            "compliant": True,
            "reasoning": "prices traceable, next step offered",
            "better_reply": "",
        }
    )
    from eval import judge

    result = judge.judge_transcript("", _transcript(), rubric_name="conversation_quality")

    assert result["status"] == "graded"
    assert result["weighted_score"] == pytest.approx(4.3, abs=0.05)
    assert result["grounded"] is True and result["compliant"] is True
    prompt = json.dumps(client.prompts[0])
    for dimension in ("grounded", "objection_handling", "personalisation", "conversion"):
        assert dimension in prompt, "the judge must be asked the rubric, not just the schema"


def test_a_score_outside_the_scale_is_clamped(stub) -> None:
    stub({"score": 9, "grounded": True, "compliant": True})
    from eval import judge

    result = judge.judge_transcript("", _transcript())

    assert result["score"] == 5


def test_skipping_a_dimension_leaves_the_weighted_score_unset(stub) -> None:
    """A judge that only grades the easy dimensions must not get a weighted number."""
    stub({"score": 5, "dimension_scores": {"grounded": 5, "compliance": 5}})
    from eval import judge

    result = judge.judge_transcript("", _transcript(), rubric_name="conversation_quality")

    assert result["status"] == "graded"
    assert result["weighted_score"] is None
    assert result["score"] == 5, "the raw score is still reported, just not dressed up as weighted"


def test_a_model_that_answers_prose_is_an_error_not_a_grade(stub) -> None:
    from app.agent.llm import StructuredOutputError
    from eval import judge

    stub(raises=StructuredOutputError("returned prose"))
    result = judge.judge_transcript("", _transcript())

    assert result["status"] == "error"
    assert "prose" in result["reason"]


def test_an_explicit_criterion_overrides_the_rubric(stub) -> None:
    client = stub({"score": 3, "grounded": True, "compliant": True})
    from eval import judge

    judge.judge_transcript("Grade only on whether a test ride was offered.", _transcript())

    assert "test ride was offered" in json.dumps(client.prompts[0])


def test_offline_the_judge_says_not_run_rather_than_grading_itself(monkeypatch) -> None:
    from app.settings import get_settings
    from eval import judge

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    get_settings.cache_clear()

    result = judge.judge_transcript("", _transcript())

    assert result["status"] == "not_run"
    get_settings.cache_clear()
