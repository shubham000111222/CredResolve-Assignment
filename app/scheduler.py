"""APScheduler wiring.

Two jobs, both idempotent:
  * follow-up tick — plan + send every N minutes
  * daily report   — 20:00 IST, generated and delivered with no manual step

`ENABLE_SCHEDULER=true` runs them in-process (single-container deploy). Set it false
and run `python -m app.worker` separately if you prefer a dedicated worker.
"""

from __future__ import annotations

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.settings import business, settings

log = logging.getLogger(__name__)
_scheduler: BackgroundScheduler | None = None


def followup_tick() -> dict:
    from app.followups.worker import run_once

    return run_once()


def daily_report() -> dict:
    from app.reporting.deliver import generate_and_deliver

    return generate_and_deliver()


def start_scheduler() -> BackgroundScheduler:
    global _scheduler
    if _scheduler is not None:
        return _scheduler
    cfg = settings()
    tz = business()["brand"]["timezone"]
    _scheduler = BackgroundScheduler(timezone=tz)
    _scheduler.add_job(
        followup_tick,
        IntervalTrigger(minutes=cfg.scheduler_interval_minutes),
        id="followup_tick",
        max_instances=1,
        coalesce=True,
        replace_existing=True,
    )
    hourly, minute = ("20", "00")
    _scheduler.add_job(
        daily_report,
        CronTrigger(hour=int(hourly), minute=int(minute), timezone=tz),
        id="daily_report",
        max_instances=1,
        coalesce=True,
        replace_existing=True,
    )
    _scheduler.start()
    log.info(
        "scheduler_started",
        extra={"extra_fields": {"interval_min": cfg.scheduler_interval_minutes}},
    )
    return _scheduler


def shutdown_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def jobs() -> list[dict]:
    if _scheduler is None:
        return []
    return [
        {"id": job.id, "next_run": str(job.next_run_time), "trigger": str(job.trigger)}
        for job in _scheduler.get_jobs()
    ]


def run_now(job_id: str) -> dict:
    """Admin helper: run a scheduled job synchronously."""
    if job_id == "followup_tick":
        return followup_tick()
    if job_id == "daily_report":
        return daily_report()
    raise ValueError(f"unknown job {job_id}")
