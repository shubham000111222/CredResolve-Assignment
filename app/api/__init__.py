"""HTTP surface. Admin routes live in `app/admin` and require a token."""

from fastapi import APIRouter

from app.api import chat, leads, outbox_api

api_router = APIRouter()
api_router.include_router(chat.router)
api_router.include_router(leads.router)
api_router.include_router(outbox_api.router)

__all__ = ["api_router"]
