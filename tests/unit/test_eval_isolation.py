"""Evaluation must not touch the demo database.

A previous version of the runner imported `fresh_database` but never called it, so every
eval run appended "Eval Customer" leads to the development database — which then showed up
in the dashboard and the daily report. This test keeps the isolation honest.
"""

from __future__ import annotations

import importlib

import pytest


@pytest.fixture()
def clean_env(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "ci")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    return tmp_path


def test_eval_runs_against_a_database_it_was_given(clean_env, monkeypatch) -> None:
    from app.settings import get_settings

    results_dir = clean_env / "results"
    results_dir.mkdir()
    eval_db = clean_env / "isolated.db"

    module = importlib.import_module("eval.run_eval")
    monkeypatch.setattr(module, "RESULTS_DIR", results_dir)

    exit_code = module.main(
        ["--config", "eval/configs/ci_smoke.yaml", "--database", str(eval_db), "--no-judge"]
    )

    assert exit_code == 0
    assert eval_db.exists(), "the runner ignored --database"
    # The CI gate writes suffixed artefacts so a local `make eval-smoke` cannot
    # overwrite the published full-run results.
    assert (results_dir / "eval_scenarios_ci_smoke.json").exists()
    assert not (results_dir / "eval_scenarios.json").exists()

    from sqlalchemy import create_engine, text

    engine = create_engine(f"sqlite:///{eval_db}")
    with engine.connect() as conn:
        leads = conn.execute(text("select count(*) from leads")).scalar_one()
    engine.dispose()
    assert leads >= 3, "scenarios should create their own leads in the evaluation database"
    get_settings.cache_clear()
