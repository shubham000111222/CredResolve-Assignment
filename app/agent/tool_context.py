"""Shared context and error type for tool handlers.

Kept in its own module so `tools.py` (registry) and the handler modules can both
import it without a cycle.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.db.models import Conversation, Lead


class ToolError(Exception):
    """A structured, model-readable failure. The agent can retry or explain it."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


@dataclass
class ToolContext:
    db: Session
    lead: Lead
    conversation: Conversation | None
    trace_id: str
    channel: str = "web_chat"

    @property
    def lead_id(self) -> int:
        return self.lead.id
