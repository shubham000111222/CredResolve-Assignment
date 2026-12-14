"""Tool registry: JSON-schema specs + validated execution + observability.

The model sees `llm_tool_specs()` (name, description, JSON schema generated from the
pydantic model). Execution always goes through `execute_tool`, which:
  * validates arguments (structured error the model can correct),
  * honours failure injection,
  * converts exceptions into the same envelope,
  * writes a `tool_calls` row with latency and result.

The uniform envelope `{ok, tool, data, error}` is what makes the orchestrator simple:
tool success is never inferred from prose.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from app.agent import schemas, tool_actions, tool_impl
from app.agent.tool_context import ToolContext, ToolError
from app.db.models import ToolCall
from app.reliability import inject

log = logging.getLogger(__name__)

Handler = Callable[[ToolContext, Any], dict[str, Any]]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Handler


SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(
        "search_kb",
        "Search the Ather knowledge base (range, charging, warranty, service, finance, "
        "subsidy, resale, exchange, test rides, policies). Always cite what you find.",
        schemas.SearchKBArgs,
        tool_impl.search_kb,
    ),
    ToolSpec(
        "get_product",
        "Authoritative specs and price for one product id. Use for any price or spec claim.",
        schemas.GetProductArgs,
        tool_impl.get_product_tool,
    ),
    ToolSpec(
        "get_plan",
        "Price and cover of an extended warranty, battery protection plan, service pack or "
        "accessory. Use for any question about paid extras - never quote one from memory.",
        schemas.PlansArgs,
        tool_impl.get_plan_tool,
    ),
    ToolSpec(
        "list_products",
        "List products, optionally filtered by segment, family or budget.",
        schemas.ListProductsArgs,
        tool_impl.list_products_tool,
    ),
    ToolSpec(
        "compare_products",
        "Side-by-side comparison of 2-3 products on price, battery, range, features.",
        schemas.CompareProductsArgs,
        tool_impl.compare_products_tool,
    ),
    ToolSpec(
        "get_competitor_info",
        "High-level public facts about Ola S1, TVS iQube or Bajaj Chetak. Hedge by the "
        "returned confidence and never disparage.",
        schemas.CompetitorArgs,
        tool_impl.get_competitor_info,
    ),
    ToolSpec(
        "get_offers",
        "Published offers for a product in the customer's city.",
        schemas.OffersArgs,
        tool_impl.get_offers_tool,
    ),
    ToolSpec(
        "estimate_emi",
        "Compute an illustrative EMI from the catalog price, down payment and tenure.",
        schemas.EMIArgs,
        tool_impl.estimate_emi,
    ),
    ToolSpec(
        "check_test_ride_slots",
        "Available test-ride slots for a city. Call before offering any time.",
        schemas.SlotsArgs,
        tool_actions.check_test_ride_slots,
    ),
    ToolSpec(
        "book_test_ride",
        "Book a test ride at a slot returned by check_test_ride_slots. Primary conversion.",
        schemas.BookTestRideArgs,
        tool_actions.book_test_ride,
    ),
    ToolSpec(
        "reschedule_test_ride",
        "Move an existing booking to a new slot.",
        schemas.RescheduleArgs,
        tool_actions.reschedule_test_ride,
    ),
    ToolSpec(
        "cancel_test_ride",
        "Cancel a booking when the customer asks. Do not argue.",
        schemas.CancelArgs,
        tool_actions.cancel_test_ride,
    ),
    ToolSpec(
        "create_payment_link",
        "Create the simulated booking-amount payment link for a booking.",
        schemas.PaymentLinkArgs,
        tool_actions.create_payment_link,
    ),
    ToolSpec(
        "request_discount",
        "Request a discount. Policy decides: may be approved, escalated or denied. "
        "Never promise a discount without calling this.",
        schemas.DiscountArgs,
        tool_actions.request_discount,
    ),
    ToolSpec(
        "update_lead",
        "Update whitelisted lead fields (city, language, preferred channel, etc.).",
        schemas.UpdateLeadArgs,
        tool_actions.update_lead,
    ),
    ToolSpec(
        "record_fact",
        "Record a qualification fact (daily_km, budget_inr, charging_access, parking, "
        "timeline, product_interest, decision_maker, family_use, licence).",
        schemas.RecordFactArgs,
        tool_actions.record_fact,
    ),
    ToolSpec(
        "schedule_callback",
        "Schedule a callback or a specific follow-up the customer asked for.",
        schemas.CallbackArgs,
        tool_actions.schedule_callback,
    ),
    ToolSpec(
        "schedule_followup",
        "Schedule a future follow-up when the customer asks to be contacted later.",
        schemas.ScheduleFollowUpArgs,
        tool_actions.schedule_followup,
    ),
    ToolSpec(
        "escalate_to_human",
        "Hand off to a human: complaints, legal threats, repeated failures, "
        "out-of-scope requests, or a stalled high-value lead.",
        schemas.EscalateArgs,
        tool_actions.escalate_to_human,
    ),
    ToolSpec(
        "record_opt_out",
        "Record that the customer asked for no further communication.",
        schemas.OptOutArgs,
        tool_actions.record_opt_out,
    ),
)

TOOLS: dict[str, ToolSpec] = {spec.name: spec for spec in SPECS}


def _strip_titles(schema: dict[str, Any]) -> dict[str, Any]:
    """Pydantic adds `title` everywhere; the model does not need it and it costs tokens."""
    if isinstance(schema, dict):
        return {k: _strip_titles(v) for k, v in schema.items() if k != "title"}
    if isinstance(schema, list):
        return [_strip_titles(v) for v in schema]
    return schema


def llm_tool_specs(only: list[str] | None = None) -> list[dict[str, Any]]:
    specs = [s for s in SPECS if not only or s.name in only]
    return [
        {
            "name": spec.name,
            "description": spec.description,
            "parameters": _strip_titles(spec.args_model.model_json_schema()),
        }
        for spec in specs
    ]


def ok_result(name: str, data: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "tool": name, "data": data, "error": None}


def error_result(name: str, code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "tool": name, "data": {}, "error": {"code": code, "message": message}}


def execute_tool(
    ctx: ToolContext, name: str, raw_args: dict[str, Any] | str | None
) -> dict[str, Any]:
    """Run one tool call and always return the envelope (never raise)."""
    started = time.perf_counter()
    spec = TOOLS.get(name)
    if spec is None:
        return error_result(name, "unknown_tool", f"No such tool. Available: {sorted(TOOLS)}")

    if isinstance(raw_args, str):
        import json

        try:
            raw_args = json.loads(raw_args or "{}")
        except json.JSONDecodeError:
            return error_result(name, "invalid_arguments", "Arguments were not valid JSON")
    args = raw_args or {}

    try:
        parsed = spec.args_model(**args)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()
        )
        result = error_result(name, "invalid_arguments", details)
        _log_call(ctx, name, args, result, started)
        return result

    if inject.tool_failing(name):
        result = error_result(
            name,
            "tool_unavailable",
            "The tool is temporarily unavailable. Try another approach or escalate.",
        )
        _log_call(ctx, name, args, result, started)
        return result

    try:
        inject.maybe_slow(0.6)
        data = spec.handler(ctx, parsed)
        result = ok_result(name, data)
    except ToolError as exc:
        result = error_result(name, exc.code, exc.message)
    except Exception as exc:  # pragma: no cover - defensive
        log.exception("tool_crashed", extra={"tool": name})
        result = error_result(name, "tool_error", f"{type(exc).__name__}: {exc}")
    _log_call(ctx, name, args, result, started)
    return result


def _log_call(ctx: ToolContext, name: str, args: dict, result: dict, started: float) -> None:
    latency = int((time.perf_counter() - started) * 1000)
    try:
        ctx.db.add(
            ToolCall(
                trace_id=ctx.trace_id,
                lead_id=ctx.lead.id,
                name=name,
                args_json=_jsonable(args),
                result_json=_jsonable(result),
                success=bool(result.get("ok")),
                latency_ms=latency,
            )
        )
        ctx.db.commit()
    except Exception:  # logging must never break a conversation
        ctx.db.rollback()
    log.info(
        "tool_call",
        extra={
            "tool": name,
            "extra_fields": {
                "ok": result.get("ok"),
                "latency_ms": latency,
                "error": (result.get("error") or {}).get("code"),
            },
        },
    )


def _jsonable(value: Any) -> Any:
    import json

    try:
        json.dumps(value)
        return value
    except TypeError:
        return json.loads(json.dumps(value, default=str))
