"""Draw the lead-scoring reliability curve as SVG — no plotting dependency.

`docs/results/scoring_metrics.json` already carries the binned predicted-vs-actual pairs.
This renders them into a small, diffable SVG so the calibration claim in docs/models.md has
a picture behind it, without adding matplotlib to a runtime dependency list.

    python -m scripts.calibration_plot
"""

from __future__ import annotations

import json
from pathlib import Path

METRICS = Path("docs/results/scoring_metrics.json")
OUT = Path("docs/results/calibration.svg")

W, H = 640, 440
LEFT, RIGHT, TOP, BOTTOM = 70, 600, 40, 360


def _x(value: float) -> float:
    return LEFT + value * (RIGHT - LEFT)


def _y(value: float) -> float:
    return BOTTOM - value * (BOTTOM - TOP)


def render(metrics: dict) -> str:
    model = metrics.get("selected") or max(
        metrics.get("models", {}), key=lambda key: metrics["models"][key]["auc"]
    )
    entry = metrics["models"][model] if "models" in metrics else metrics[model]
    curve = entry.get("calibration") or []
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
        f'viewBox="0 0 {W} {H}" font-family="ui-sans-serif, system-ui, sans-serif">',
        f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
        '<text x="18" y="24" font-size="15" font-weight="600" fill="#111">'
        "Lead scoring — reliability curve</text>",
        f'<text x="18" y="42" font-size="11" fill="#555">{model} · '
        f"AUC {entry['auc']:.3f} · Brier {entry['brier']:.3f} · "
        f"n={entry.get('n_test', '?')} held out</text>",
    ]
    # axes + grid
    for step in range(5):
        value = step / 4
        parts.append(
            f'<line x1="{_x(value):.1f}" y1="{TOP}" x2="{_x(value):.1f}" y2="{BOTTOM}" '
            'stroke="#e5e7eb"/>'
        )
        parts.append(
            f'<line x1="{LEFT}" y1="{_y(value):.1f}" x2="{RIGHT}" y2="{_y(value):.1f}" '
            'stroke="#e5e7eb"/>'
        )
        parts.append(
            f'<text x="{_x(value):.1f}" y="{BOTTOM + 18}" font-size="10" fill="#666" '
            f'text-anchor="middle">{value:.2f}</text>'
        )
        parts.append(
            f'<text x="{LEFT - 10}" y="{_y(value) + 3:.1f}" font-size="10" fill="#666" '
            f'text-anchor="end">{value:.2f}</text>'
        )
    parts += [
        f'<line x1="{LEFT}" y1="{BOTTOM}" x2="{RIGHT}" y2="{BOTTOM}" stroke="#111"/>',
        f'<line x1="{LEFT}" y1="{TOP}" x2="{LEFT}" y2="{BOTTOM}" stroke="#111"/>',
        f'<line x1="{_x(0)}" y1="{_y(0)}" x2="{_x(1)}" y2="{_y(1)}" stroke="#9ca3af" '
        'stroke-dasharray="5 4"/>',
        f'<text x="{(LEFT + RIGHT) / 2}" y="{BOTTOM + 38}" font-size="11" fill="#444" '
        'text-anchor="middle">predicted conversion probability</text>',
        f'<text transform="translate(16 {int((TOP + BOTTOM) / 2)}) rotate(-90)" font-size="11" '
        'fill="#444" text-anchor="middle">observed conversion rate</text>',
        f'<text x="{_x(0.72)}" y="{_y(0.62)}" font-size="10" fill="#9ca3af">perfect calibration'
        "</text>",
    ]
    if curve:
        points = " ".join(
            f"{_x(point['predicted']):.1f},{_y(point['actual']):.1f}" for point in curve
        )
        parts.append(f'<polyline points="{points}" fill="none" stroke="#2563eb" stroke-width="2"/>')
        for point in curve:
            parts.append(
                f'<circle cx="{_x(point["predicted"]):.1f}" cy="{_y(point["actual"]):.1f}" '
                f'r="5" fill="#2563eb"/>'
            )
            parts.append(
                f'<text x="{_x(point["predicted"]):.1f}" y="{_y(point["actual"]) - 10:.1f}" '
                'font-size="9" fill="#2563eb" text-anchor="middle">'
                f"n={point['n']}</text>"
            )
    parts.append(
        '<text x="18" y="424" font-size="10" fill="#777">Trained on synthetic outcomes '
        "(data/synthetic_outcomes.csv); retrain on real outcomes before use.</text>"
    )
    parts.append("</svg>")
    return "\n".join(parts)


def main() -> int:
    metrics = json.loads(METRICS.read_text(encoding="utf-8"))
    OUT.write_text(render(metrics), encoding="utf-8")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
