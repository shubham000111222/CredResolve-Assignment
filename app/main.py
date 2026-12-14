"""FastAPI application entrypoint.

Routers are mounted here; the scheduler is optional (`ENABLE_SCHEDULER=1`) so the
same image can run as API-only, worker-only, or a single-process demo.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app import clock
from app.admin.routes import router as admin_router
from app.api import api_router
from app.db.session import create_all, get_engine, session_scope
from app.observability import configure_logging
from app.settings import ROOT_DIR, settings

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):  # noqa: ANN201
    configure_logging()
    cfg = settings()
    if cfg.is_sqlite:
        # Local/demo convenience. In prod `alembic upgrade head` runs first.
        create_all()
    _restore_clock()
    log.info("app_started", extra={"extra_fields": {"env": cfg.app_env, "sqlite": cfg.is_sqlite}})
    if cfg.enable_scheduler:
        from app.scheduler import start_scheduler

        start_scheduler()
    yield
    if cfg.enable_scheduler:
        from app.scheduler import shutdown_scheduler

        shutdown_scheduler()


app = FastAPI(
    title="Aria — AI Sales Agent (Ather Energy)",
    description=(
        "An end-to-end AI sales agent: qualification, product Q&A, test-ride booking, "
        "objection handling, guardrails, autonomous follow-ups and automated reporting."
    ),
    version="0.1.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # public chat widget; admin routes use token auth instead
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(api_router)
app.include_router(admin_router)
app.mount("/static", StaticFiles(directory=ROOT_DIR / "web"), name="static")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(ROOT_DIR / "web" / "index.html")


@app.get("/inbox", include_in_schema=False)
def simulated_inbox() -> FileResponse:
    return FileResponse(ROOT_DIR / "web" / "inbox.html")


def _restore_clock() -> None:
    """Load the simulated-clock offset so a demo survives a restart."""
    from datetime import timedelta

    from app.db.models import SystemState

    try:
        with session_scope() as db:
            row = db.get(SystemState, "clock_offset_seconds")
            if row and isinstance(row.value_json, (int, float)):
                clock.set_offset(timedelta(seconds=float(row.value_json)))
    except Exception:  # first boot: table may not exist yet on a brand-new DB
        return

    def _persist(offset_seconds: float) -> None:
        with session_scope() as db:
            row = db.get(SystemState, "clock_offset_seconds")
            if row is None:
                db.add(SystemState(key="clock_offset_seconds", value_json=offset_seconds))
            else:
                row.value_json = offset_seconds

    clock.register_persistence(_persist)


@app.get("/healthz", tags=["ops"])
def healthz() -> dict[str, str]:
    return {"status": "ok", "env": settings().app_env}


@app.get("/readyz", tags=["ops"])
def readyz() -> dict[str, object]:
    """Readiness = DB reachable + config loadable. Used by Render/Railway probes."""
    checks: dict[str, object] = {}
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["db"] = "ok"
    except Exception as exc:  # pragma: no cover - defensive
        checks["db"] = f"error: {exc}"
    checks["clock"] = clock.CLOCK.state()
    checks["llm_mode"] = "live" if settings().has_real_llm else "offline-mock"
    checks["ready"] = checks["db"] == "ok"
    return checks
