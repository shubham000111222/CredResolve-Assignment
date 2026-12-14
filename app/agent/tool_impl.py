"""Read-only tools: the agent's only source of product truth.

Every price/spec that reaches a customer comes from here (catalog) or from the KB
(indexed markdown). The numeric verifier then refuses any reply containing a number
that did not appear in one of these results.
"""

from __future__ import annotations

from typing import Any

from app.agent.schemas import (
    CompareProductsArgs,
    CompetitorArgs,
    EMIArgs,
    GetProductArgs,
    ListProductsArgs,
    OffersArgs,
    PlansArgs,
    SearchKBArgs,
)
from app.agent.tool_context import ToolContext, ToolError
from app.catalog import (
    compare,
    competitors_meta,
    get_competitor,
    get_offers,
    get_plan,
    get_product,
    list_plans,
    list_products,
    load_catalog,
)
from app.rag.retriever import retrieve


def _compact(product: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": product["id"],
        "name": product["name"],
        "segment": product.get("segment"),
        "ex_showroom_inr": product.get("ex_showroom_inr"),
        "battery_kwh": product.get("battery_kwh"),
        "claimed_range_km_idc": product.get("claimed_range_km_idc"),
        "real_world_range_km": product.get("real_world_range_km"),
        "top_speed_kmh": product.get("top_speed_kmh"),
        "ideal_customer": product.get("ideal_customer"),
    }


def search_kb(ctx: ToolContext, args: SearchKBArgs) -> dict[str, Any]:
    from sqlalchemy import func, select

    from app.db.models import KBChunk

    if not ctx.db.execute(select(func.count(KBChunk.id))).scalar():
        raise ToolError(
            "kb_not_indexed",
            "Knowledge base is empty. Run `python -m scripts.reindex_kb` before answering.",
        )
    chunks = retrieve(ctx.db, args.query, k=args.k, doc_filter=args.doc)
    return {
        "results": [c.to_dict() for c in chunks],
        "count": len(chunks),
        "retrieval_mode": "hybrid-vector-keyword",
    }


def get_product_tool(ctx: ToolContext, args: GetProductArgs) -> dict[str, Any]:
    product = get_product(ctx.db, args.product_id)
    if product is None:
        available = [p["id"] for p in load_catalog(ctx.db).get("products", [])]
        raise ToolError("not_found", f"No product '{args.product_id}'. Available: {available}")
    return product


def get_plan_tool(ctx: ToolContext, args: PlansArgs) -> dict[str, Any]:
    """Plans and accessories: prices for the paid extras, never invented."""
    if args.plan_id:
        plan = get_plan(ctx.db, args.plan_id)
        if plan is None:
            available = [item["id"] for item in list_plans(ctx.db)]
            raise ToolError(
                "not_found", f"No plan or accessory '{args.plan_id}'. Available: {available}"
            )
        return plan
    items = list_plans(ctx.db, kind=args.kind)
    return {"plans": items, "count": len(items)}


def list_products_tool(ctx: ToolContext, args: ListProductsArgs) -> dict[str, Any]:
    products = list_products(
        ctx.db, segment=args.segment, family=args.family, max_price=args.max_price
    )
    return {"products": [_compact(p) for p in products], "count": len(products)}


def compare_products_tool(ctx: ToolContext, args: CompareProductsArgs) -> dict[str, Any]:
    products = compare(ctx.db, args.product_ids)
    if len(products) < 2:
        raise ToolError("not_found", "Need at least two valid product ids to compare")
    return {"products": products}


def get_competitor_info(ctx: ToolContext, args: CompetitorArgs) -> dict[str, Any]:
    entry = get_competitor(args.name)
    if entry is None:
        raise ToolError(
            "not_found",
            "We only hold high-level public information on Ola, TVS iQube and Bajaj Chetak.",
        )
    return {
        **entry,
        "policy": competitors_meta().get("policy"),
        "disclaimer": competitors_meta().get("disclaimer"),
    }


def get_offers_tool(ctx: ToolContext, args: OffersArgs) -> dict[str, Any]:
    product = get_product(ctx.db, args.product_id)
    if product is None:
        raise ToolError("not_found", f"Unknown product '{args.product_id}'")
    offers = get_offers(ctx.db, args.product_id, args.city or ctx.lead.city)
    return {
        "product_id": product["id"],
        "city": args.city or ctx.lead.city,
        "offers": offers,
        "count": len(offers),
    }


def estimate_emi(ctx: ToolContext, args: EMIArgs) -> dict[str, Any]:
    product = get_product(ctx.db, args.product_id)
    if product is None:
        raise ToolError("not_found", f"Unknown product '{args.product_id}'")
    meta = load_catalog(ctx.db).get("meta", {}).get("finance_assumptions", {})
    rate = float(meta.get("interest_rate_pa", 9.5))
    price = float(product["ex_showroom_inr"])
    down = float(args.down_payment) if args.down_payment is not None else round(price * 0.10)
    if down >= price:
        raise ToolError(
            "invalid_arguments", "Down payment cannot cover the full price in an EMI quote"
        )
    principal = price - down
    monthly_rate = rate / 12 / 100
    n = args.tenure_months
    factor = (1 + monthly_rate) ** n
    emi = principal * monthly_rate * factor / (factor - 1)
    return {
        "product_id": product["id"],
        "product_name": product["name"],
        "ex_showroom_inr": round(price),
        "down_payment_inr": round(down),
        "principal_inr": round(principal),
        "interest_rate_pa": rate,
        "tenure_months": n,
        "emi_inr": round(emi),
        "total_payable_inr": round(emi * n + down),
        "processing_fee_inr": meta.get("processing_fee_inr", 1500),
        "note": "Illustrative EMI. The lender's quote is binding; on-road price differs from ex-showroom.",
    }
