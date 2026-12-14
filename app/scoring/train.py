"""Train the conversion model on synthetic outcomes.

Run: `python -m app.scoring.train` (writes app/scoring/model.joblib and
docs/results/scoring_metrics.json). Every number in docs/models.md comes from here.

Honesty note: the labels are synthetic (data/synthetic_outcomes.csv). The model shows
the *approach*; docs/models.md states plainly that it must be retrained on real
outcomes before operational use.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np

from app.scoring.features import FEATURE_NAMES, SCORING_FEATURES, build_features

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
RESULTS = ROOT / "docs" / "results"
MODEL_PATH = Path(__file__).resolve().parent / "model.joblib"


def _load_training_rows(data_dir: Path | None = None) -> tuple[np.ndarray, np.ndarray]:
    base = data_dir or DATA
    leads = {row["external_id"]: row for row in csv.DictReader((base / "leads_seed.csv").open())}
    rows: list[list[float]] = []
    labels: list[int] = []
    for outcome in csv.DictReader((base / "synthetic_outcomes.csv").open()):
        lead = leads.get(outcome["external_id"])
        if not lead:
            continue
        notes = (lead.get("notes") or "").lower()
        sentiment = float(outcome.get("sentiment_score") or 0)
        vector = build_features(
            source=lead.get("source"),
            consent_whatsapp=lead.get("consent_whatsapp") == "true",
            consent_email=lead.get("consent_email") == "true",
            consent_call=lead.get("consent_call") == "true",
            language=lead.get("language"),
            preferred_channel=lead.get("preferred_channel"),
            turns=int(float(outcome.get("turns") or 0)),
            objections_count=int(float(outcome.get("objections_raised") or 0)),
            negative_sentiment=sentiment < -0.2,
            has_budget_fact=("budget" in notes or "emi" in notes or "discount" in notes),
            has_daily_km_fact=("km" in notes or "kilometre" in notes),
            has_test_ride_booking=bool(int(float(outcome.get("test_ride_booked") or 0))),
            median_reply_latency_min=float(outcome.get("avg_reply_latency_min") or 180),
        )
        rows.append(vector.to_list(SCORING_FEATURES))
        labels.append(int(float(outcome.get("booking_paid") or 0)))
    return np.array(rows, dtype=float), np.array(labels, dtype=int)


def _reliability_curve(y_true: np.ndarray, probs: np.ndarray, bins: int = 5) -> list[dict]:
    edges = np.linspace(0, 1, bins + 1)
    curve = []
    for lo, hi in zip(edges[:-1], edges[1:], strict=False):
        mask = (probs >= lo) & (probs < hi if hi < 1 else probs <= hi)
        if mask.sum() == 0:
            continue
        curve.append(
            {
                "bin": f"{lo:.1f}-{hi:.1f}",
                "n": int(mask.sum()),
                "predicted": round(float(probs[mask].mean()), 3),
                "actual": round(float(y_true[mask].mean()), 3),
            }
        )
    return curve


def train(
    *,
    output_dir: Path | None = None,
    model_path: Path | None = None,
    data_dir: Path | None = None,
) -> dict:
    """Train, evaluate and write artefacts.

    Paths are injectable so the suite can train into a temporary directory instead of
    overwriting the committed model and metrics.
    """
    results_dir = output_dir or RESULTS
    model_out = model_path or MODEL_PATH

    from sklearn.ensemble import GradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import brier_score_loss, roc_auc_score
    from sklearn.model_selection import train_test_split
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    X, y = _load_training_rows(data_dir)
    if len(set(y.tolist())) < 2:
        raise SystemExit("Training needs both converted and non-converted examples.")
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.25, random_state=42, stratify=y
    )

    candidates = {
        "logistic_regression": Pipeline(
            [("scaler", StandardScaler()), ("clf", LogisticRegression(max_iter=1000))]
        ),
        "gradient_boosting": Pipeline(
            [
                ("scaler", StandardScaler()),
                ("clf", GradientBoostingClassifier(random_state=42, n_estimators=120, max_depth=2)),
            ]
        ),
    }

    results: dict[str, dict] = {}
    fitted: dict[str, object] = {}
    for name, model in candidates.items():
        model.fit(X_train, y_train)
        probs = model.predict_proba(X_test)[:, 1]
        results[name] = {
            "auc": round(float(roc_auc_score(y_test, probs)), 4),
            "brier": round(float(brier_score_loss(y_test, probs)), 4),
            "mean_predicted": round(float(probs.mean()), 4),
            "base_rate": round(float(y_test.mean()), 4),
            "n_train": int(len(y_train)),
            "n_test": int(len(y_test)),
            "calibration": _reliability_curve(y_test, probs),
        }
        fitted[name] = model

    best_name = max(results, key=lambda key: results[key]["auc"])
    best = fitted[best_name]
    import joblib

    model_out.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(best, model_out)

    # Feature importance for the write-up (GBM) or coefficients (LR).
    clf = best.named_steps["clf"]
    if hasattr(clf, "feature_importances_"):
        importance = clf.feature_importances_
    else:
        importance = np.abs(clf.coef_[0])
    importance = importance / (importance.sum() or 1)
    feature_importance = sorted(
        [
            {"feature": name, "importance": round(float(value), 4)}
            for name, value in zip(SCORING_FEATURES, importance, strict=False)
        ],
        key=lambda row: -row["importance"],
    )

    metrics = {
        "features_used": SCORING_FEATURES,
        "features_excluded": [n for n in FEATURE_NAMES if n not in SCORING_FEATURES],
        "exclusion_reason": (
            "has_test_ride_booking is a post-conversion funnel flag; including it inflates AUC "
            "and makes the score useless for leads that have not booked yet."
        ),
        "dataset": "data/synthetic_outcomes.csv (synthetic labels)",
        "label": "booking_paid",
        "selected_model": best_name,
        "models": results,
        "feature_importance": feature_importance,
        "caveat": "Synthetic labels. Retrain on real conversions before operational use.",
    }
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "scoring_metrics.json").write_text(json.dumps(metrics, indent=2))
    metrics_for_app = {
        "status": "trained",
        "selected_model": best_name,
        "auc": results[best_name]["auc"],
        "brier": results[best_name]["brier"],
        "n_train": results[best_name]["n_train"],
        "n_test": results[best_name]["n_test"],
        "trained_on": "synthetic_outcomes.csv",
    }
    app_metrics_path = (
        results_dir / "model_metrics.json"
        if output_dir is not None
        else Path(__file__).resolve().parent / "model_metrics.json"
    )
    app_metrics_path.write_text(json.dumps(metrics_for_app, indent=2))

    markdown = [
        "| model | ROC AUC | Brier | mean predicted | base rate |",
        "|---|---|---|---|---|",
    ]
    for name, row in results.items():
        markdown.append(
            f"| {name} | {row['auc']} | {row['brier']} | {row['mean_predicted']} | {row['base_rate']} |"
        )
    markdown.append("")
    markdown.append(f"Selected: **{best_name}** (highest AUC).")
    markdown.append("")
    markdown.append("| feature | importance |")
    markdown.append("|---|---|")
    for row in feature_importance[:6]:
        markdown.append(f"| {row['feature']} | {row['importance']} |")
    (results_dir / "scoring_metrics.md").write_text("\n".join(markdown) + "\n")

    print("\n".join(markdown))
    return metrics


if __name__ == "__main__":
    train()
