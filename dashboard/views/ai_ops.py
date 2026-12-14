"""AI operations: latency, failures, fallbacks, cost and guardrail flags."""

from __future__ import annotations

import json

import plotly.express as px
import streamlit as st
from common import aggregates, db_session, header, inr
from sqlalchemy import select

from app.db.models import HallucinationFlag, LLMCall, ToolCall


def render() -> None:
    header(
        "AI operations",
        "How the model behaves in production: latency, errors, fallbacks, spend and guardrail flags",
    )
    a = aggregates()
    ops = a["ai_ops"]

    cols = st.columns(5)
    cols[0].metric("Model calls", ops["llm_calls"])
    cols[1].metric("p50 / p95", f"{ops['latency_p50_ms']:.0f} / {ops['latency_p95_ms']:.0f} ms")
    cols[2].metric("Error rate", f"{ops['error_rate_pct']:.1f}%")
    cols[3].metric("Fallback rate", f"{ops['fallback_rate_pct']:.1f}%")
    cols[4].metric("Cost / conversation", inr(ops["cost_per_conversation_inr"]))

    with db_session() as db:
        calls = list(db.execute(select(LLMCall).order_by(LLMCall.id.desc()).limit(500)).scalars())
        tool_rows = list(
            db.execute(select(ToolCall).order_by(ToolCall.id.desc()).limit(300)).scalars()
        )
        flags = list(
            db.execute(
                select(HallucinationFlag).order_by(HallucinationFlag.id.desc()).limit(100)
            ).scalars()
        )

    left, right = st.columns(2)
    with left:
        st.subheader("Latency distribution")
        if calls:
            fig = px.histogram(
                x=[call.latency_ms for call in calls],
                nbins=24,
                labels={"x": "latency (ms)", "y": "calls"},
            )
            fig.update_layout(
                height=260, margin={"t": 10, "b": 10, "l": 10, "r": 10}, showlegend=False
            )
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("No model calls recorded yet.")
    with right:
        st.subheader("Calls by purpose")
        if calls:
            purposes: dict[str, int] = {}
            for call in calls:
                purposes[call.purpose] = purposes.get(call.purpose, 0) + 1
            st.dataframe(
                [
                    {"purpose": key, "calls": value}
                    for key, value in sorted(purposes.items(), key=lambda x: -x[1])
                ],
                use_container_width=True,
                hide_index=True,
            )
        st.caption(
            "In offline mode the provider is a scripted mock, so latency and cost read as near-zero. "
            "Live numbers are what the same tables produce with a real key."
        )

    st.subheader("Tool health")
    if tool_rows:
        by_tool: dict[str, dict[str, int]] = {}
        for row in tool_rows:
            entry = by_tool.setdefault(row.name, {"calls": 0, "errors": 0})
            entry["calls"] += 1
            if not row.success:
                entry["errors"] += 1
        st.dataframe(
            [
                {"tool": name, "calls": stats["calls"], "errors": stats["errors"]}
                for name, stats in sorted(by_tool.items(), key=lambda x: -x[1]["calls"])
            ],
            use_container_width=True,
            hide_index=True,
        )
        failures = [row for row in tool_rows if not row.success][:5]
        if failures:
            st.caption("Recent tool failures")
            st.dataframe(
                [
                    {
                        "tool": row.name,
                        "error": json.dumps(row.result_json or {})[:110],
                        "at": row.created_at.strftime("%d %b %H:%M"),
                    }
                    for row in failures
                ],
                use_container_width=True,
                hide_index=True,
            )
    else:
        st.info("No tool calls recorded yet.")

    st.subheader("Guardrail flags")
    if flags:
        st.dataframe(
            [
                {
                    "kind": flag.flag_type,
                    "detail": (flag.detail or "")[:140],
                    "severity": flag.severity,
                    "lead": flag.lead_id,
                    "at": flag.created_at.strftime("%d %b %H:%M"),
                }
                for flag in flags
            ],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.success("No hallucination or guardrail flags recorded.")
    st.caption(
        "Spend is computed per call from config/models.yaml pricing at ₹84/USD, so the unit-economics "
        "page and this one cannot drift apart."
    )
