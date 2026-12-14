"""Lead endpoints: list, detail (drill-down), and the HMAC-signed inbound webhook."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.serializers import lead_detail, lead_summary
from app.db.models import Lead
from app.db.session import get_db

router = APIRouter(prefix="/api", tags=["leads"])


@router.get("/leads")
def list_leads(
    db: Session = Depends(get_db),
    limit: int = Query(default=50, le=200),
    status: str | None = None,
) -> dict:
    stmt = select(Lead).order_by(Lead.updated_at.desc()).limit(limit)
    if status:
        stmt = stmt.where(Lead.status == status)
    leads = list(db.execute(stmt).scalars())
    return {"leads": [lead_summary(lead) for lead in leads], "count": len(leads)}


@router.get("/leads/{lead_id}")
def get_lead(lead_id: int, db: Session = Depends(get_db)) -> dict:
    lead = db.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    return lead_detail(db, lead)


@router.post("/leads/webhook")
async def lead_webhook(
    payload: dict, signature: str | None = None, db: Session = Depends(get_db)
) -> dict:
    """HMAC-signed ingestion for external lead sources.

    Kept thin: normalisation/dedupe/quarantine lives in `app/ingestion` so the CSV
    uploader and this webhook behave identically.
    """
    from app.ingestion.webhook import ingest_webhook

    result = await ingest_webhook(db, payload, signature)
    if not result.get("accepted") and result.get("status_code", 400) >= 400:
        raise HTTPException(status_code=result.get("status_code", 400), detail=result)
    return result
