"""Simulated channel inbox — proof of exactly what would have been sent."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Lead, Outbox
from app.db.session import get_db

router = APIRouter(prefix="/api", tags=["outbox"])


@router.get("/outbox")
def list_outbox(
    db: Session = Depends(get_db),
    limit: int = Query(default=100, le=500),
    lead_id: int | None = None,
) -> dict:
    stmt = select(Outbox).order_by(Outbox.id.desc()).limit(limit)
    if lead_id:
        stmt = stmt.where(Outbox.lead_id == lead_id)
    rows = list(db.execute(stmt).scalars())
    names = (
        {
            lead.id: lead.name
            for lead in db.execute(
                select(Lead).where(Lead.id.in_({r.lead_id for r in rows}))
            ).scalars()
        }
        if rows
        else {}
    )
    return {
        "messages": [
            {
                "id": row.id,
                "lead_id": row.lead_id,
                "lead_name": names.get(row.lead_id),
                "channel": row.channel,
                "to": row.to_address,
                "body": row.body,
                "status": row.status,
                "error": row.error,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ],
        "count": len(rows),
        "mode": "simulated",
    }
