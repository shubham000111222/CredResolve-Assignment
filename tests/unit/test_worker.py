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
