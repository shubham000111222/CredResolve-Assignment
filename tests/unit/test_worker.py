"""The worker entrypoint used for dedicated deployments and cron."""

from __future__ import annotations

from app.worker import main


def test_ready_check_reports_policy() -> None:
    assert main(["--ready-check"]) == 0


def test_single_tick_returns_a_summary() -> None:
    assert main(["--once"]) == 0


def test_worker_module_is_runnable() -> None:
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, "-m", "app.worker", "--help"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0
    assert "--once" in result.stdout


def test_report_mode_generates_and_delivers(monkeypatch, capsys) -> None:
    from app.reporting import deliver

    calls: list[bool] = []

    def fake_generate_and_deliver(*, force: bool = False) -> dict:
        calls.append(force)
        return {"status": "delivered", "date": "2026-12-14"}

    monkeypatch.setattr(deliver, "generate_and_deliver", fake_generate_and_deliver)

    assert main(["--report"]) == 0

    out = capsys.readouterr().out
    assert calls == [True], "--report must force a fresh report, not reuse one on disk"
    assert "report: delivered date=2026-12-14" in out


def test_the_long_running_loop_starts_and_stops_on_signal(monkeypatch) -> None:
    """Run the real loop, then fire SIGTERM at it: the scheduler must be shut down cleanly."""
    import os
    import signal
    import threading

    from app import scheduler

    started: list[bool] = []
    stopped: list[bool] = []
    monkeypatch.setattr(scheduler, "start_scheduler", lambda: started.append(True))
    monkeypatch.setattr(scheduler, "shutdown_scheduler", lambda: stopped.append(True))

    def _stop_soon() -> None:
        import time as _time

        _time.sleep(0.2)
        os.kill(os.getpid(), signal.SIGTERM)

    thread = threading.Thread(target=_stop_soon, daemon=True)
    thread.start()
    code = main([])
    thread.join(timeout=5)

    assert code == 0
    assert started == [True]
    assert stopped == [True], "the scheduler must be shut down on the way out"
