"""Scheduler wiring: the two jobs exist, start once, and stop cleanly.

The jobs themselves are tested through their one-shot entry points elsewhere; this covers
the lifecycle that decides whether a deployment sends follow-ups at all.
"""

from __future__ import annotations

from app.scheduler import daily_report, followup_tick, jobs, shutdown_scheduler, start_scheduler


def test_scheduler_registers_both_jobs_and_is_idempotent():
    shutdown_scheduler()
    scheduler = start_scheduler()
    assert start_scheduler() is scheduler  # second call does not stack a second scheduler

    registered = {job["id"] for job in jobs()}
    assert registered == {"followup_tick", "daily_report"}
    assert all(job["next_run"] for job in jobs())

    shutdown_scheduler()
    assert jobs() == []


def test_shutdown_is_safe_when_never_started():
    shutdown_scheduler()
    shutdown_scheduler()
    assert jobs() == []


def test_job_functions_return_summaries():
    shutdown_scheduler()
    tick = followup_tick()
    assert {"planned", "sent", "cancelled", "deferred"} <= set(tick)

    report = daily_report()
    assert report.get("status") in {"delivered", "skipped", "failed"}
