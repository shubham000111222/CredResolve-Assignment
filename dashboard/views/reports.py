"""Reports: the last generated daily report, and a button that runs the same job as cron."""

from __future__ import annotations

import json

import streamlit as st
from common import db_session, header
from sqlalchemy import select

from app.db.models import Report


def render() -> None:
    header(
        "Reports",
        "Generated at 20:00 IST by the scheduler and on demand here — one code path, idempotent per day",
    )
    with db_session() as db:
        reports = list(db.execute(select(Report).order_by(Report.id.desc()).limit(20)).scalars())

    generate = st.button("Generate report now", type="primary")
    st.caption(
        "Sends to the configured recipient through the email channel (simulated by default) and "
        "stores the HTML + Markdown + aggregates used to produce it."
    )

    if generate:
        from app.reporting.deliver import generate_and_deliver

        with st.spinner("Aggregating, writing the narrative and verifying every numberâ€¦"):
            result = generate_and_deliver(force=True, write_artifacts=True)
        st.success(
            f"Report {result['report_id']} for {result['report_date']} — status {result['status']}, "
            f"narrative {result.get('narrative_source')}, "
            f"{result.get('verification_failures')} unverified statements."
        )
        st.rerun()

    if not reports:
        st.info("No reports yet. Click **Generate report now**.")
        return

    labels = {
        f"{report.report_date} · #{report.id} · {report.status} · delivered to {report.delivered_to or '—'}": report
        for report in reports
    }
    chosen = st.selectbox("Report", list(labels))
    report = labels[chosen]

    cols = st.columns(2)
    cols[0].download_button(
        "Download Markdown", report.markdown, file_name=f"aria-report-{report.report_date}.md"
    )
    cols[1].download_button(
        "Download HTML", report.html, file_name=f"aria-report-{report.report_date}.html"
    )

    st.markdown(report.markdown)

    with st.expander("Aggregates this report was built from (JSON)"):
        st.code(json.dumps(report.aggregates_json, indent=2, default=str)[:6000], language="json")
