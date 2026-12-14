"""Training is reproducible and refuses to leak the funnel label.

`train()` writes the committed model and metrics by default, so the test injects paths and
trains into a temporary directory — the same code, no repository churn.
"""

from __future__ import annotations

import json

import pytest

pytest.importorskip("sklearn", reason="scoring extras are not installed")


def test_training_produces_honest_metrics(tmp_path):
    from app.scoring.train import train

    metrics = train(output_dir=tmp_path, model_path=tmp_path / "model.joblib")

    selected = metrics["selected_model"]
    assert selected in {"logistic_regression", "gradient_boosting"}
    for name, row in metrics["models"].items():
        assert 0.4 <= row["auc"] <= 0.95, f"{name} AUC looks wrong: {row['auc']}"
        assert 0.0 <= row["brier"] <= 0.35, f"{name} Brier looks wrong: {row['brier']}"
        assert row["n_train"] + row["n_test"] == 195
        assert row["calibration"]

    assert "has_test_ride_booking" in metrics["features_excluded"]
    assert "has_test_ride_booking" not in metrics["features_used"]
    assert (tmp_path / "model.joblib").exists()
    assert (tmp_path / "scoring_metrics.json").exists()
    assert (tmp_path / "scoring_metrics.md").exists()

    # Selected model must be the one with the best AUC, not a hard-coded choice.
    best = max(metrics["models"], key=lambda key: metrics["models"][key]["auc"])
    assert selected == best


def test_training_is_deterministic(tmp_path):
    from app.scoring.train import train

    first = train(output_dir=tmp_path / "a", model_path=tmp_path / "a.joblib")
    second = train(output_dir=tmp_path / "b", model_path=tmp_path / "b.joblib")

    assert first["selected_model"] == second["selected_model"]
    for name in first["models"]:
        assert first["models"][name]["auc"] == second["models"][name]["auc"]
        assert first["models"][name]["brier"] == second["models"][name]["brier"]


def test_written_json_matches_returned_metrics(tmp_path):
    from app.scoring.train import train

    metrics = train(output_dir=tmp_path, model_path=tmp_path / "model.joblib")
    written = json.loads((tmp_path / "scoring_metrics.json").read_text())
    app_metrics = json.loads((tmp_path / "model_metrics.json").read_text())

    assert written["selected_model"] == metrics["selected_model"]
    assert app_metrics["auc"] == metrics["models"][metrics["selected_model"]]["auc"]
    assert app_metrics["status"] == "trained"
