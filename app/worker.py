"""Dedicated worker process: follow-up ticks and the daily report, no HTTP server.

The API can run the scheduler in-process (`ENABLE_SCHEDULER=true`) which is the right
choice for a single-container demo. In a multi-instance deployment run this instead, on
exactly one replica, so a rollout cannot double-send.

    python -m app.worker            # long-running scheduler loop
    python -m app.worker --once     # one follow-up tick, then exit (cron / smoke tests)
    python -m app.worker --report   # generate and deliver today's report, then exit
"""

from __future__ import annotations

import argparse
import logging
import signal
import threading
import time

from app.observability import configure_logging

log = logging.getLogger(__name__)


def _prepare() -> None:
    from app.db.session import create_all, get_engine
    from app.settings import settings

    if settings().is_sqlite:
        create_all()
        get_engine()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Aria worker")
    parser.add_argument("--once", action="store_true", help="run one follow-up tick and exit")
    parser.add_argument("--report", action="store_true", help="generate the daily report and exit")
    parser.add_argument(
        "--ready-check", action="store_true", help="verify DB and policy load, then exit"
    )
    args = parser.parse_args(argv)

    configure_logging()
    _prepare()

    if args.ready_check:
        from app.db.session import session_scope
        from app.policy_store import get_policy

        with session_scope() as db:
            policy = get_policy(db)
        print(f"ok: policy loaded (max_agent_steps={policy['attempts']['max_agent_steps']})")
        return 0

    if args.once:
        from app.followups.worker import run_once

        result = run_once()
        print(f"follow-up tick: {result}")
        return 0

    if args.report:
        from app.reporting.deliver import generate_and_deliver

        result = generate_and_deliver(force=True)
        print(f"report: {result.get('status')} date={result.get('date')}")
        return 0

    from app.scheduler import shutdown_scheduler, start_scheduler

    stop = threading.Event()

    def _handle(signum: int, _frame: object) -> None:
        log.info("worker_shutdown_signal", extra={"extra_fields": {"signal": signum}})
        stop.set()

    signal.signal(signal.SIGTERM, _handle)
    signal.signal(signal.SIGINT, _handle)

    start_scheduler()
    log.info("worker_started", extra={"extra_fields": {"mode": "scheduler"}})
    try:
        while not stop.is_set():
            stop.wait(timeout=30)
    finally:
        shutdown_scheduler()
        log.info("worker_stopped")
        time.sleep(0)  # flush any queued log handlers before exit
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
