"""Catalog access layer — the single source of truth for prices and specs.

Two layers:
1. `data/catalog.json` (versioned, reviewed in git).
2. `catalog_overrides` rows written by the admin UI (hot edits, no redeploy).

Overrides are merged on read so the evaluator can change a price in the admin panel
and immediately see the agent quote the new number — no restart, no cache bust.
"""

from __future__ import annotations

import copy
import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.settings import DATA_DIR

log = logging.getLogger(__name__)
CATALOG_PATH = DATA_DIR / "catalog.json"


@lru_cache(maxsize=1)
def _load_base(_mtime: float = 0.0) -> dict[str, Any]:
    with CATALOG_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def load_catalog(db: Session | None = None) -> dict[str, Any]:
    catalog = copy.deepcopy(_load_base(CATALOG_PATH.stat().st_mtime))
    if db is None:
        return catalog
    from app.db.models import CatalogOverride

    overrides = list(db.execute(select(CatalogOverride)).scalars())
    by_id = {p["id"]: p for p in catalog.get("products", [])}
    for override in overrides:
        product = by_id.get(override.product_id)
        if product is None:
            log.warning(
                "catalog_override_for_unknown_product",
                extra={"product": override.product_id},
            )
            continue
        patch = override.patch_json or {}
        product.update(patch)
        product["verified"] = patch.get("verified", False)
        product["override_applied"] = True
    return catalog


def list_products(
    db: Session | None = None,
    *,
    segment: str | None = None,
    max_price: int | None = None,
    family: str | None = None,
) -> list[dict[str, Any]]:
    products = load_catalog(db).get("products", [])
    if segment:
        products = [p for p in products if p.get("segment") == segment]
    if family:
        products = [p for p in products if p.get("family", "").lower() == family.lower()]
    if max_price is not None:
        products = [p for p in products if int(p.get("ex_showroom_inr", 0)) <= max_price]
    return sorted(products, key=lambda p: int(p.get("ex_showroom_inr", 0)))


def get_product(db: Session | None, product_id: str) -> dict[str, Any] | None:
    pid = (product_id or "").strip().lower()
    for product in load_catalog(db).get("products", []):
        if product["id"] == pid or product["name"].lower() == pid:
            return product
    return None


def resolve_product_id(db: Session | None, text: str) -> str | None:
    """Best-effort mapping from free text ("rizta", "450x") to a product id."""
    needle = (text or "").lower().replace(" ", "")
    if not needle:
        return None
    products = load_catalog(db).get("products", [])
    for product in products:
        candidates = {
            product["id"].replace("-", ""),
            product["name"].lower().replace(" ", ""),
            product["id"].split("-")[-1],
        }
        if needle in candidates or any(needle == c for c in candidates):
            return product["id"]
    # substring fallback, longest match first so "450x" beats "450"
    for product in sorted(products, key=lambda p: -len(p["name"])):
        if needlify(needle) and needlify(needle) in product["name"].lower().replace(" ", ""):
            return product["id"]
    return None


def needlify(text: str) -> str:
    return "".join(ch for ch in text if ch.isalnum())


def get_offers(
    db: Session | None, product_id: str, city: str | None = None
) -> list[dict[str, Any]]:
    product = get_product(db, product_id)
    if not product:
        return []
    offers = product.get("offers") or []
    if not city:
        return offers
    return [o for o in offers if not o.get("cities") or city in o["cities"]]


def compare(db: Session | None, product_ids: list[str]) -> list[dict[str, Any]]:
    """Only the fields that matter for a comparison, so the LLM cannot riff."""
    fields = [
        "id", "name", "segment", "ex_showroom_inr", "battery_kwh", "claimed_range_km_idc",
        "real_world_range_km", "top_speed_kmh", "key_features", "ideal_customer",
        "pros", "limitations", "warranty", "finance_options",
    ]  # fmt: skip
    out = []
    for pid in product_ids:
        product = get_product(db, pid)
        if product:
            out.append({f: product.get(f) for f in fields})
    return out


def catalog_meta() -> dict[str, Any]:
    return _load_base(CATALOG_PATH.stat().st_mtime).get("meta", {})


def invalidate_cache() -> None:
    _load_base.cache_clear()


def source_path() -> Path:
    return CATALOG_PATH


# --------------------------------------------------------------------------- #
# Competitors (public, high-level, hedged)
# --------------------------------------------------------------------------- #
COMPETITORS_PATH = DATA_DIR / "competitors.json"


@lru_cache(maxsize=1)
def _load_competitors(_mtime: float = 0.0) -> dict[str, Any]:
    with COMPETITORS_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def competitors_meta() -> dict[str, Any]:
    return _load_competitors(COMPETITORS_PATH.stat().st_mtime).get("meta", {})


def get_competitor(name: str) -> dict[str, Any] | None:
    """Fuzzy match: 'ola', 'S1 Pro', 'iqube', 'chetak' all resolve."""
    needle = needlify((name or "").lower())
    if not needle:
        return None
    entries = _load_competitors(COMPETITORS_PATH.stat().st_mtime).get("competitors", [])
    for entry in entries:
        candidates = [
            needlify(entry["id"]),
            needlify(entry["name"]),
            needlify(entry["manufacturer"]),
        ]
        if any(needle in c or c in needle for c in candidates):
            return entry
    return None
