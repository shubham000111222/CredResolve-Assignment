"""A tiny scenario runner.

Each scenario gets a fresh lead in an isolated database, a scripted customer, and a list
of checks. Checks read the *system state* (database rows, tool calls) as well as the reply
text, because a polite reply on top of a broken workflow is still a failure.
"""

from __future__ import annotations

import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CheckFn = Callable[["ScenarioRun"], tuple[bool, str]]


@dataclass
class Scenario:
    key: str
    title: str
    turns: list[str]
    checks: list[CheckFn]
    lead_kwargs: dict[str, Any] = field(default_factory=dict)
    setup: Callable[[Any, Any], None] | None = None  # (db, lead) -> None
    failure_flags: list[str] = field(default_factory=list)
    judge_criteria: str = ""


@dataclass
class ScenarioRun:
    scenario: Scenario
    db: Any
    lead: Any
    replies: list[str]
    turns: list[Any]
    tool_names: list[str]
    duration_ms: int

    def reply_text(self) -> str:
        return "\n".join(self.replies)


def fresh_database() -> Path:
    """Point the app at a throwaway SQLite file for this run."""
    import os

    tmp = Path(tempfile.mkdtemp(prefix="aria-eval-")) / "eval.db"
    os.environ["DATABASE_URL"] = f"sqlite:///{tmp}"
    return tmp


def prepare() -> None:
    from app.db.session import create_all, reset_engine
    from app.rag.indexer import reindex
    from app.settings import get_settings

    get_settings.cache_clear()
    reset_engine()
    create_all()
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        reindex(db)


def run_scenario(scenario: Scenario, *, use_llm: bool = True) -> ScenarioRun:
    from app import clock
    from app.agent.orchestrator import SalesAgent
    from app.db.models import Lead
    from app.db.session import SessionLocal
    from app.postprocess import process_turn
    from app.reliability import inject

    inject.clear()
    for flag in scenario.failure_flags:
        inject.trigger(flag, True)
    clock.reset()

    defaults = {
        "name": "Eval Customer",
        "phone_e164": "+919800000901",
        "email": "eval@example.com",
        "city": "Bengaluru",
        "source": "website",
        "consent_whatsapp": True,
        "consent_email": True,
        "consent_call": True,
        "consent_source": "eval",
        "status": "engaged",
        "stage": "qualified",
    }
    defaults.update(scenario.lead_kwargs)

    db = SessionLocal()
    try:
        lead = Lead(**defaults)
        db.add(lead)
        db.commit()
        db.refresh(lead)
        if scenario.setup:
            scenario.setup(db, lead)
            db.refresh(lead)

        agent = SalesAgent(post_process=process_turn)
        started = time.perf_counter()
        replies: list[str] = []
        turns: list[Any] = []
        tool_names: list[str] = []
        for message in scenario.turns:
            turn = agent.handle_message(db, lead, message, channel="web_chat")
            replies.append(turn.reply or "")
            turns.append(turn)
            tool_names.extend(call.get("name", "?") for call in turn.tool_calls)
            db.refresh(lead)
        duration_ms = int((time.perf_counter() - started) * 1000)
        return ScenarioRun(
            scenario=scenario,
            db=db,
            lead=lead,
            replies=replies,
            turns=turns,
            tool_names=tool_names,
            duration_ms=duration_ms,
        )
    finally:
        inject.clear()
        db.close()


def evaluate(scenario: Scenario, *, use_llm: bool = True) -> dict[str, Any]:
    try:
        run = run_scenario(scenario, use_llm=use_llm)
    except Exception as exc:  # a crash is a failed scenario, not a crashed harness
        return {
            "key": scenario.key,
            "title": scenario.title,
            "status": "error",
            "error": f"{type(exc).__name__}: {exc}",
            "checks": [],
            "duration_ms": 0,
        }

    check_results = []
    for check in scenario.checks:
        try:
            ok, detail = check(run)
        except Exception as exc:
            ok, detail = False, f"check raised {type(exc).__name__}: {exc}"
        check_results.append(
            {"check": getattr(check, "__name__", "check"), "ok": bool(ok), "detail": detail}
        )

    hard_failures = [item for item in check_results if not item["ok"]]
    return {
        "key": scenario.key,
        "title": scenario.title,
        "status": "passed" if not hard_failures else "failed",
        "duration_ms": run.duration_ms,
        "tool_calls": run.tool_names,
        "replies": list(run.replies),
        "checks": check_results,
        "hard_failures": len(hard_failures),
    }
