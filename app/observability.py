"""Structured observability: trace ids, PII-masked JSON logs, cost calculation.

Every inbound turn runs inside a trace id that is stamped on messages, tool calls,
llm_calls and hallucination flags, so a reviewer can follow one turn end-to-end:

    trace=8f2c  ->  llm_calls(3)  ->  tool_calls(2)  ->  hallucination_flags(0)
"""

from __future__ import annotations

import json
import logging
import re
import sys
import uuid
from contextvars import ContextVar
from typing import Any

from app.settings import models_config, settings

_trace_id: ContextVar[str] = ContextVar("trace_id", default="-")

# --- PII masking -----------------------------------------------------------
# We keep the last 2 digits of a phone number so support can still disambiguate.
_PHONE_RE = re.compile(r"(?<!\d)(\+?\d[\d\s-]{8,15}\d)(?!\d)")
_EMAIL_RE = re.compile(r"([\w.+-])([\w.+-]*?)@([\w-]+\.[\w.-]+)")


def mask_pii(text: str) -> str:
    """Redact phones/emails before anything reaches a log file."""
    if not text:
        return text

    def _phone(m: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", m.group(1))
        return f"***{digits[-2:]}" if len(digits) >= 4 else "***"

    def _email(m: re.Match[str]) -> str:
        return f"{m.group(1)}***@{m.group(3)}"

    return _EMAIL_RE.sub(_email, _PHONE_RE.sub(_phone, text))


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "trace": _trace_id.get(),
            "msg": mask_pii(record.getMessage()),
        }
        for key in ("lead_id", "conversation_id", "tool", "provider", "model", "purpose", "event"):
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        extra = getattr(record, "extra_fields", None)
        if isinstance(extra, dict):
            payload.update({k: mask_pii(str(v)) for k, v in extra.items()})
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(level: str | None = None) -> None:
    root = logging.getLogger()
    root.handlers.clear()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    root.setLevel((level or settings().log_level).upper())
    # Noisy third-party loggers
    for noisy in ("httpx", "httpcore", "openai", "apscheduler.executors"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def new_trace_id() -> str:
    trace = uuid.uuid4().hex[:12]
    _trace_id.set(trace)
    return trace


def set_trace_id(trace: str | None = None) -> str:
    trace = trace or uuid.uuid4().hex[:12]
    _trace_id.set(trace)
    return trace


def get_trace_id() -> str:
    return _trace_id.get()


def log_event(event: str, **fields: Any) -> None:
    """One-line structured event, used for business milestones."""
    logging.getLogger("agent.event").info(event, extra={"event": event, "extra_fields": fields})


# --- cost -------------------------------------------------------------------
def compute_cost(model: str, in_tokens: int, out_tokens: int) -> tuple[float, float]:
    """Return (usd, inr) using config/models.yaml. Unknown models cost 0 and are logged."""
    cfg = models_config()
    prices = cfg.get("pricing_usd_per_1m_tokens", {})
    rate = prices.get(model)
    if not rate:
        logging.getLogger(__name__).warning("unknown_model_pricing", extra={"model": model})
        return 0.0, 0.0
    usd = (in_tokens / 1_000_000) * float(rate.get("input", 0.0)) + (
        out_tokens / 1_000_000
    ) * float(rate.get("output", 0.0))
    return usd, usd * float(cfg.get("usd_to_inr", 84.0))
