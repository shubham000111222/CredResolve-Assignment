"""Admin API — everything an evaluator might change live.

All routes require the `X-Admin-Token` header. Every mutation writes an audit row.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.admin import scenarios
from app.api.deps import require_admin
from app.audit import write as audit
from app.catalog import invalidate_cache, load_catalog
from app.db.models import CatalogOverride, FollowUp, Lead
from app.db.session import get_db
from app.policy_store import clear_override, flattened_paths, get_policy, set_override
from app.reliability import inject
from app.settings import reload_config, settings

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])


class ClockAdvance(BaseModel):
    hours: float = 0
    minutes: float = 0
    days: float = 0
    run_jobs: bool = True


class FailureToggle(BaseModel):
    flag: str
    on: bool


class PolicyUpdate(BaseModel):
    path: str
    value: Any


class CatalogPatch(BaseModel):
    patch: dict[str, Any]


@router.get("/state")
def state(db: Session = Depends(get_db)) -> dict[str, Any]:
    from app.scheduler import jobs

    return {
        "clock": clock.CLOCK.state(),
        "failures": sorted(inject.active()),
        "llm_mode": "live" if settings().has_real_llm else "offline-mock",
        "outbound_mode": settings().outbound_mode,
        "allowlist_size": len(settings().allowlist_entries),
        "leads": db.query(Lead).count(),
        "pending_followups": db.query(FollowUp).filter(FollowUp.status == "pending").count(),
        "jobs": jobs(),
    }


@router.post("/clock/advance")
def advance_clock(payload: ClockAdvance, db: Session = Depends(get_db)) -> dict[str, Any]:
    new_now = clock.advance(hours=payload.hours, minutes=payload.minutes, days=payload.days)
    audit(
        db,
        actor="admin",
        action="clock_advanced",
        entity="clock",
        diff=payload.model_dump(),
    )
    result: dict[str, Any] = {"now": new_now.isoformat(), "clock": clock.CLOCK.state()}
    if payload.run_jobs:
        from app.followups.worker import run_once

        result["followups"] = run_once(now=clock.now())
    return result


@router.post("/clock/reset")
def reset_clock(db: Session = Depends(get_db)) -> dict[str, Any]:
    now = clock.reset()
    audit(db, actor="admin", action="clock_reset", entity="clock")
    return {"now": now.isoformat()}


@router.post("/failures")
def toggle_failure(payload: FailureToggle, db: Session = Depends(get_db)) -> dict[str, Any]:
    active = inject.trigger(payload.flag, payload.on)
    audit(
        db,
        actor="admin",
        action="failure_toggled",
        entity="reliability",
        entity_id=payload.flag,
        diff={"on": payload.on},
    )
    return {"active": sorted(active)}


@router.post("/failures/clear")
def clear_failures(db: Session = Depends(get_db)) -> dict[str, Any]:
    inject.clear()
    audit(db, actor="admin", action="failures_cleared", entity="reliability")
    return {"active": []}


@router.get("/policy")
def read_policy(db: Session = Depends(get_db)) -> dict[str, Any]:
    policy = get_policy(db)
    return {"policy": policy, "editable_paths": flattened_paths(policy)}


@router.post("/policy")
def update_policy(payload: PolicyUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        row = set_override(db, payload.path, payload.value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"path": row.path, "value": row.value_json}


@router.delete("/policy/{path}")
def delete_policy(path: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"cleared": clear_override(db, path)}


@router.get("/catalog")
def read_catalog(db: Session = Depends(get_db)) -> dict[str, Any]:
    catalog = load_catalog(db)
    return {
        "meta": catalog.get("meta"),
        "products": [
            {
                "id": p["id"],
                "name": p["name"],
                "ex_showroom_inr": p["ex_showroom_inr"],
                "claimed_range_km_idc": p.get("claimed_range_km_idc"),
                "verified": p.get("verified"),
                "override_applied": p.get("override_applied", False),
            }
            for p in catalog.get("products", [])
        ],
    }


@router.patch("/catalog/{product_id}")
def patch_catalog(
    product_id: str, payload: CatalogPatch, db: Session = Depends(get_db)
) -> dict[str, Any]:
    catalog = load_catalog(db)
    if not any(p["id"] == product_id for p in catalog.get("products", [])):
        raise HTTPException(status_code=404, detail=f"unknown product {product_id}")
    row = db.execute(
        select(CatalogOverride).where(CatalogOverride.product_id == product_id)
    ).scalar_one_or_none()
    if row is None:
        row = CatalogOverride(product_id=product_id, patch_json=payload.patch, updated_by="admin")
        db.add(row)
    else:
        row.patch_json = {**row.patch_json, **payload.patch}
        row.updated_by = "admin"
    db.commit()
    audit(
        db,
        actor="admin",
        action="catalog_patched",
        entity="product",
        entity_id=product_id,
        diff=payload.patch,
    )
    invalidate_cache()
    product = next(p for p in load_catalog(db)["products"] if p["id"] == product_id)
    return {"product": product}


@router.delete("/catalog/{product_id}")
def reset_catalog(product_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.execute(
        select(CatalogOverride).where(CatalogOverride.product_id == product_id)
    ).scalar_one_or_none()
    if row is not None:
        db.delete(row)
        db.commit()
    invalidate_cache()
    return {"reset": product_id}


@router.post("/kb/reindex")
def reindex(db: Session = Depends(get_db)) -> dict[str, Any]:
    from app.rag.indexer import reindex as run_reindex
    from app.rag.retriever import retrieve

    reload_config()
    stats = run_reindex(db)
    probe = retrieve(db, "charging at home", k=1)
    audit(db, actor="admin", action="kb_reindexed", entity="kb", diff=stats)
    return {**stats, "probe_top_chunk": probe[0].source_id if probe else None}


@router.get("/scenarios")
def get_scenarios(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"scenarios": scenarios.list_scenarios(db)}


@router.post("/scenarios/{key}/activate")
def activate_scenario(key: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        result = scenarios.activate(db, key)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    audit(db, actor="admin", action="scenario_activated", entity="scenario", entity_id=key)
    return result


@router.post("/report/generate")
def generate_report(force: bool = True, db: Session = Depends(get_db)) -> dict[str, Any]:
    from app.reporting.deliver import generate_and_deliver

    result = generate_and_deliver(force=force)
    return result


@router.get("/optouts")
def optouts(db: Session = Depends(get_db)) -> dict[str, Any]:
    leads = list(db.execute(select(Lead).where(Lead.do_not_contact.is_(True))).scalars())
    return {
        "count": len(leads),
        "leads": [
            {
                "id": lead.id,
                "name": lead.name,
                "opted_out_at": lead.opted_out_at.isoformat() if lead.opted_out_at else None,
                "consent": {
                    "whatsapp": lead.consent_whatsapp,
                    "email": lead.consent_email,
                    "call": lead.consent_call,
                },
            }
            for lead in leads
        ],
    }
