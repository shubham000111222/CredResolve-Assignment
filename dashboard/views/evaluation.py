"""Evaluation results, read from the artefacts the eval harness writes."""

from __future__ import annotations

import json

import streamlit as st
from common import ROOT, header

RESULTS = ROOT / "docs" / "results"


def render() -> None:
    header(
        "Evaluation",
        "Scenario pass rate, guardrail checks and LLM-as-judge scores — from docs/results/, never hard-coded",
    )
    if not RESULTS.exists():
        st.warning("No results directory yet.")
        return

    files = sorted(RESULTS.glob("eval_*.json"))
    if not files:
        st.info(
            "No evaluation has been run yet. Run `make eval` — the harness writes "
            "docs/results/eval_scenarios.json and this page renders it."
        )
    for path in files:
        try:
            payload = json.loads(path.read_text())
        except json.JSONDecodeError:
            st.error(f"{path.name} is not valid JSON")
            continue
        summary = payload.get("summary", {})
        st.subheader(path.stem.replace("_", " ").title())
        cols = st.columns(4)
        if summary:
            cols[0].metric("Scenarios", summary.get("total", "—"))
            cols[1].metric("Passed", summary.get("passed", "—"))
            cols[2].metric("Pass rate", f"{summary.get('pass_rate', 0):.0f}%")
            cols[3].metric("Hard failures", summary.get("hard_failures", "—"))
        rows = payload.get("scenarios") or payload.get("cases") or []
        if rows:
            st.dataframe(rows, use_container_width=True, hide_index=True)
        with st.expander("Raw artefact"):
            st.code(json.dumps(payload, indent=2)[:8000], language="json")

    st.caption(
        "Evaluation is adversarial by design: guardrail violations count as failures even when the "
        "conversation looks fine, because a confident wrong discount is worse than a dull answer."
    )
