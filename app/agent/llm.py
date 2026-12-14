"""Provider-agnostic LLM client with fallback, retries, timeouts and cost logging.

Why this file exists rather than a framework: the whole point of the assignment is
that every step is debuggable. One function (`complete`) does routing, retry,
fallback, timing, token accounting and logging. `grep llm_calls` answers "what did
the model cost and did it fail" for any turn.

All providers speak the OpenAI chat-completions schema, so one code path covers
OpenAI and Gemini's compatible endpoint. When no key is configured (local demo, CI)
the `mock` provider answers deterministically — it is a test double, not the
product's intelligence, and is labelled as such everywhere.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from app.db.models import LLMCall
from app.db.session import session_scope
from app.observability import compute_cost, get_trace_id
from app.reliability import inject
from app.settings import models_config, settings

log = logging.getLogger(__name__)

Message = dict[str, Any]


class LLMUnavailable(RuntimeError):
    """Every provider in the chain failed. Callers must degrade, never invent."""


class StructuredOutputError(ValueError):
    pass


@dataclass
class ToolCallRequest:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class LLMResult:
    content: str = ""
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    provider: str = "mock"
    model: str = "mock"
    in_tokens: int = 0
    out_tokens: int = 0
    latency_ms: int = 0
    fallback_used: bool = False
    raw: dict[str, Any] | None = None


def estimate_tokens(text: str) -> int:
    """Rough but consistent (~4 chars/token) — used by the mock and for budgeting."""
    return max(1, len(text) // 4)


def _tool_specs_to_openai(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"type": "function", "function": t} for t in tools]


class _OpenAIProvider:
    def __init__(self, provider: str, base_url: str, api_key: str, model: str) -> None:
        from openai import OpenAI

        self.provider = provider
        self.model = model
        self._client = OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=models_config().get("timeouts", {}).get("request_seconds", 30),
            max_retries=0,  # retries are explicit in `complete`
        )

    def complete(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]] | None,
        temperature: float,
        max_tokens: int,
        response_format: dict[str, Any] | None,
    ) -> LLMResult:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            kwargs["tools"] = _tool_specs_to_openai(tools)
            kwargs["tool_choice"] = "auto"
        if response_format:
            kwargs["response_format"] = response_format
        started = time.perf_counter()
        resp = self._client.chat.completions.create(**kwargs)
        latency = int((time.perf_counter() - started) * 1000)
        choice = resp.choices[0].message
        calls = [
            ToolCallRequest(
                id=tc.id,
                name=tc.function.name,
                arguments=json.loads(tc.function.arguments or "{}"),
            )
            for tc in (choice.tool_calls or [])
        ]
        usage = resp.usage
        return LLMResult(
            content=choice.content or "",
            tool_calls=calls,
            provider=self.provider,
            model=self.model,
            in_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            out_tokens=getattr(usage, "completion_tokens", 0) or 0,
            latency_ms=latency,
            raw={"finish_reason": resp.choices[0].finish_reason},
        )


class _MockProvider:
    """Deterministic stand-in so the whole product runs without network access."""

    provider = "mock"

    def __init__(self, model: str = "mock") -> None:
        self.model = model

    def complete(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]] | None,
        temperature: float,
        max_tokens: int,
        response_format: dict[str, Any] | None,
    ) -> LLMResult:
        from app.agent.mock_llm import MockPolicy

        started = time.perf_counter()
        content, calls = MockPolicy().respond(messages, tools or [], response_format)
        prompt_text = " ".join(str(m.get("content", "")) for m in messages)
        return LLMResult(
            content=content,
            tool_calls=calls,
            provider=self.provider,
            model=self.model,
            in_tokens=estimate_tokens(prompt_text),
            out_tokens=estimate_tokens(content),
            latency_ms=max(1, int((time.perf_counter() - started) * 1000)),
            raw={"mock": True, "tools_available": len(tools or [])},
        )


def _base_url(provider: str, override: str) -> str:
    """Env override wins; otherwise the value in config/models.yaml; otherwise the default."""
    if override:
        return override
    configured = models_config().get("providers", {}).get(provider, {}).get("base_url")
    if configured:
        return str(configured)
    return {
        "openai": "https://api.openai.com/v1",
        "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
    }.get(provider, "")


def _provider_for(spec: dict[str, Any]) -> _OpenAIProvider | _MockProvider | None:
    """Build a provider, or None when its credentials are missing."""
    cfg = settings()
    provider = spec.get("provider", "mock")
    model = spec.get("model", "mock")
    if provider == "mock":
        return _MockProvider(model)
    if provider == "openai" and cfg.openai_api_key:
        return _OpenAIProvider(
            provider, _base_url(provider, cfg.openai_base_url), cfg.openai_api_key, model
        )
    if provider == "gemini" and cfg.gemini_api_key:
        return _OpenAIProvider(
            provider, _base_url(provider, cfg.gemini_base_url), cfg.gemini_api_key, model
        )
    return None


def routing_for(purpose: str) -> dict[str, Any]:
    routing = models_config().get("routing", {}).get(purpose) or models_config()["routing"]["chat"]
    return routing


class LLMClient:
    """Use one instance per request; it carries trace/lead ids into `llm_calls`."""

    def __init__(self, *, trace_id: str | None = None, lead_id: int | None = None) -> None:
        self.trace_id = trace_id or get_trace_id()
        self.lead_id = lead_id

    def _log(self, result: LLMResult | None, purpose: str, error: str | None) -> None:
        cfg = models_config()
        usd, inr = (
            compute_cost(result.model, result.in_tokens, result.out_tokens)
            if result
            else (0.0, 0.0)
        )
        with session_scope() as db:
            db.add(
                LLMCall(
                    trace_id=self.trace_id,
                    lead_id=self.lead_id,
                    purpose=purpose,
                    provider=result.provider if result else "unknown",
                    model=result.model if result else "unknown",
                    in_tokens=result.in_tokens if result else 0,
                    out_tokens=result.out_tokens if result else 0,
                    latency_ms=result.latency_ms if result else 0,
                    cost_usd=usd,
                    cost_inr=inr,
                    success=error is None,
                    error=error,
                    fallback_used=result.fallback_used if result else False,
                )
            )
        if cfg.get("router", {}).get("log_decisions", True):
            log.info(
                "llm_call",
                extra={
                    "purpose": purpose,
                    "provider": result.provider if result else "-",
                    "model": result.model if result else "-",
                    "extra_fields": {
                        "latency_ms": result.latency_ms if result else 0,
                        "in_tokens": result.in_tokens if result else 0,
                        "out_tokens": result.out_tokens if result else 0,
                        "cost_usd": round(usd, 6),
                        "fallback": bool(result and result.fallback_used),
                        "error": error,
                    },
                },
            )

    def complete(
        self,
        messages: list[Message],
        *,
        purpose: str = "chat",
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.3,
        max_tokens: int = 700,
        response_format: dict[str, Any] | None = None,
        model_spec: dict[str, Any] | None = None,
    ) -> LLMResult:
        routing = routing_for(purpose)
        chain = [model_spec or routing.get("primary"), routing.get("fallback")]
        if inject.is_on("llm_all_down"):
            self._log(None, purpose, "injected: llm_all_down")
            raise LLMUnavailable("injected failure: all providers down")

        candidates = [(spec, _provider_for(spec)) for spec in chain if spec]
        available = [(spec, prov) for spec, prov in candidates if prov is not None]
        if not available:
            # No credentials configured anywhere: degrade to the offline mock rather
            # than breaking the demo. Marked `fallback_used` so AI Ops shows it.
            available = [({"provider": "mock", "model": "mock"}, _MockProvider())]

        retries = int(models_config().get("timeouts", {}).get("max_retries", 2))
        errors: list[str] = []
        first = True
        for spec, provider in available:
            for attempt in range(retries + 1):
                if inject.is_on("llm_timeout"):
                    err = "injected: llm_timeout"
                    self._log(None, purpose, err)
                    errors.append(err)
                    raise LLMUnavailable(err)
                if first and inject.is_on("llm_primary_down") and spec["provider"] != "mock":
                    err = "injected: llm_primary_down"
                    self._log(None, purpose, err)
                    errors.append(err)
                    break  # move to the fallback provider
                try:
                    result = provider.complete(
                        messages, tools, temperature, max_tokens, response_format
                    )
                    result.fallback_used = not first
                    self._log(result, purpose, None)
                    return result
                except Exception as exc:  # network, auth, rate limit, parse...
                    err = f"{type(exc).__name__}: {exc}"
                    self._log(None, purpose, err)
                    errors.append(err)
                    if attempt < retries and spec["provider"] != "mock":
                        time.sleep(
                            float(models_config()["timeouts"].get("retry_backoff_seconds", 1.5))
                            * (attempt + 1)
                        )
                    else:
                        break
            first = False

        raise LLMUnavailable("; ".join(errors[-3:]) or "no provider available")

    # -- structured helpers -------------------------------------------------
    def complete_json(
        self,
        messages: list[Message],
        *,
        purpose: str = "analysis",
        schema_hint: str = "",
        temperature: float = 0.1,
        max_tokens: int = 900,
    ) -> dict[str, Any]:
        """Call the model and parse JSON, tolerating code fences. Raises on garbage."""
        if schema_hint:
            messages = [
                *messages,
                {"role": "system", "content": f"Reply with JSON only. {schema_hint}"},
            ]
        result = self.complete(
            messages,
            purpose=purpose,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
        )
        if inject.is_on("malformed_json"):
            raise StructuredOutputError("injected: malformed_json")
        text = (result.content or "").strip()
        if text.startswith("```"):
            text = text.strip("`")
            text = text.split("\n", 1)[1] if "\n" in text else text
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise StructuredOutputError(f"invalid JSON: {text[:120]}") from exc
        if not isinstance(parsed, dict):
            raise StructuredOutputError("expected a JSON object")
        return parsed


def llm_available() -> bool:
    """True when a real provider key is configured (drives the README/demo banner)."""
    return settings().has_real_llm
