"""Daily volume, funnel, demand and the latest narrative — the one screen for a manager."""

from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st
from common import BRAND, aggregates, header, pct


def _funnel_chart(funnel: dict[str, int]) -> go.Figure:
    stages = ["Ingested", "Contacted", "Engaged", "Qualified", "Test ride", "Paid"]
    values = list(funnel.values())
    fig = go.Figure(
        go.Funnel(
            y=stages,
            x=values,
            texttemplate="%{value}",
            marker={"color": ["#cfe8da", "#b3ddc8", "#8fcfae", "#5fbd8f", BRAND, "#0b4f3d"]},
            connector={"line": {"color": "#cbd8d0"}},
        )
    )
    fig.update_layout(
        height=330,
        margin={"t": 10, "b": 10, "l": 10, "r": 10},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"size": 12},
    )
    return fig


def render() -> None:
    header("Overview", "Today's leads, the conversion funnel and where demand is coming from")
    a = aggregates()

    cols = st.columns(6)
    cols[0].metric("Leads", a["funnel"]["ingested"], f"{a['volume']['leads_today']} today")
    cols[1].metric(
        "Test rides",
        a["funnel"]["test_ride_booked"],
        pct(a["conversion_rates_pct"]["lead_to_test_ride"]),
    )
    cols[2].metric(
        "Bookings paid",
        a["funnel"]["booking_paid"],
        pct(a["conversion_rates_pct"]["test_ride_to_paid"]),
    )
    cols[3].metric("First response p50", f"{a['response_time']['p50_seconds']:.1f}s")
    cols[4].metric("Follow-up reply rate", pct(a["followups"]["reply_rate_pct"]))
    cols[5].metric(
        "Opt-outs", a["opt_outs"], "respected instantly" if a["opt_outs"] else "none yet"
    )

    st.caption(a["data_confidence"])

    left, right = st.columns([1.1, 1])
    with left:
        st.subheader("Funnel")
        st.plotly_chart(_funnel_chart(a["funnel"]), use_container_width=True)
    with right:
        st.subheader("Volume")
        wow, dod = a["volume"]["wow_change_pct"], a["volume"]["dod_change_pct"]
        st.metric(
            "Leads last 7 days",
            a["volume"]["leads_7d"],
            None if wow is None else f"{wow:+.1f}% vs previous 7",
        )
        st.metric(
            "Leads today",
            a["volume"]["leads_today"],
            None if dod is None else f"{dod:+.1f}% vs yesterday",
        )
        st.subheader("Objections")
        if a["objections"]:
            labels = [row["category"] for row in a["objections"]]
            counts = [row["count"] for row in a["objections"]]
            st.bar_chart(
                {"conversations": counts}, x_label="", y_label="", horizontal=True, height=220
            )
            st.caption("Categories: " + ", ".join(labels))
        else:
            st.info("No objections recorded yet.")

    lower_left, lower_right = st.columns(2)
    with lower_left:
        st.subheader("Product demand")
        demand = a["product_demand"]
        if demand:
            st.dataframe(
                [
                    {
                        "Product": row["product_id"],
                        "Interest recorded": row["interest_facts"],
                        "Test rides": row.get("bookings", 0),
                    }
                    for row in demand
                ],
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.info("No product interest recorded yet.")
    with lower_right:
        st.subheader("Source mix")
        st.dataframe(
            [{"Source": row["key"], "Leads": row["count"]} for row in a["by_source"]],
            use_container_width=True,
            hide_index=True,
        )

    st.subheader("Latest narrative")
    from common import db_session

    from app.db.models import Report

    with db_session() as db:
        report = db.query(Report).order_by(Report.id.desc()).first()
    if report is None:
        st.info("No report generated yet — open **Reports** and generate one.")
    else:
        st.caption(
            f"Report {report.report_date} · status {report.status} · see the Reports page for the full document"
        )
        st.markdown(report.markdown[:1800] + ("\n\n…" if len(report.markdown) > 1800 else ""))
