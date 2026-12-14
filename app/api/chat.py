"""Chat API: plain JSON and a progressive SSE stream.

Streaming note: tool-calling turns are multi-step, so token-by-token streaming from the
provider would interleave with tool execution and make the trace harder to read. We
stream *events* instead: a `status` event per phase/tool, then the verified final text
in word chunks. The reply is always the post-guardrail text — never a draft.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.orchestrator import SalesAgent
from app.api.deps import limit_chat
from app.api.serializers import lead_summary
from app.db.models import Lead
from app.db.session import get_db
from app.postprocess import process_turn

router = APIRouter(prefix="/api", tags=["chat"])


class ChatRequest(BaseModel):
    lead_id: int | None = None
    external_id: str | None = None
    message: str = Field(min_length=1, max_length=2000)
    channel: str = Field(default="web_chat", pattern="^(web_chat|whatsapp|email)$")


class ChatResponse(BaseModel):
    reply: str
    trace_id: str
    conversation_id: int
    tool_calls: list[dict]
    guardrail: dict
    routing: dict
    opt_out: bool
    blocked: bool
    latency_ms: int
    lead: dict


def _resolve_lead(db: Session, payload: ChatRequest) -> Lead:
    lead = None
    if payload.lead_id is not None:
        lead = db.get(Lead, payload.lead_id)
    elif payload.external_id:
        lead = db.execute(
            select(Lead).where(Lead.external_id == payload.external_id)
        ).scalar_one_or_none()
    if lead is None:
        raise HTTPException(
            status_code=404, detail="Lead not found. Pick a seeded lead or post one via /api/leads."
        )
    return lead


@router.post("/chat", response_model=ChatResponse)
def chat(payload: ChatRequest, request: Request, db: Session = Depends(get_db)) -> ChatResponse:
    limit_chat(request.client.host if request.client else "anon")
    lead = _resolve_lead(db, payload)
    turn = SalesAgent(post_process=process_turn).handle_message(
        db, lead, payload.message, channel=payload.channel
    )
    db.refresh(lead)
    return ChatResponse(**turn.as_dict(), lead=lead_summary(lead))


@router.post("/chat/stream")
async def chat_stream(payload: ChatRequest, request: Request, db: Session = Depends(get_db)):
    limit_chat(request.client.host if request.client else "anon")
    lead = _resolve_lead(db, payload)
    lead_id = lead.id

    async def event_stream() -> AsyncIterator[bytes]:
        def send(event: str, data: dict) -> bytes:
            return f"event: {event}\ndata: {json.dumps(data)}\n\n".encode()

        yield send("status", {"phase": "thinking"})
        # Run the (synchronous, DB-bound) loop off the event loop.
        turn = await asyncio.to_thread(_run_turn, lead_id, payload.message, payload.channel)
        yield send("status", {"phase": "verified", "trace_id": turn["trace_id"]})
        for tool in turn["tool_calls"]:
            yield send("tool", tool)
        if turn["reply"]:
            for word in turn["reply"].split(" "):
                yield send("token", {"text": word + " "})
                await asyncio.sleep(0.012)
        yield send("done", turn)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _run_turn(lead_id: int, message: str, channel: str) -> dict:
    """Thread body: its own session, so the request session is never shared across threads."""
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        lead = db.get(Lead, lead_id)
        assert lead is not None
        turn = SalesAgent(post_process=process_turn).handle_message(
            db, lead, message, channel=channel
        )
        db.refresh(lead)
        return {**turn.as_dict(), "lead": lead_summary(lead)}
    finally:
        db.close()
