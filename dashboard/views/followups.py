"""Follow-up queue: what was planned, why, and what happened at send time."""

from __future__ import annotations

import pandas as pd
import streamlit as st
from common import aggregates, db_session, header, pct
from sqlalchemy import select

from app.db.models import FollowUp, Lead


def render() -> None:
    header(
        "Follow-ups",
        "Every nudge is planned by the model and clamped by policy: consent, caps, gaps and quiet hours",
    )
    a = aggregates()
    cols = st.columns(4)
    statuses = {row["status"]: row["count"] for row in a["followups"]["by_status"]}
    cols[0].metric("Sent", statuses.get("sent", 0))
    cols[1].metric("Pending", statuses.get("pending", 0))
    cols[2].metric("Reply rate", pct(a["followups"]["reply_rate_pct"]))
    cols[3].metric("Cancelled", statuses.get("cancelled", 0))

    actions = st.columns([1, 1, 3])
    run_tick = actions[0].button("Run send tick now", type="primary")
    plan_now = actions[1].button("Plan for eligible leads")
    actions[2].caption(
        "The scheduler calls the same functions every N minutes (ENABLE_SCHEDULER=true); "
        "these buttons exist so a demo does not have to wait."
    )

    if run_tick:
        from app.followups.worker import run_once

        with st.spinner("Planning and sending due follow-ups…"):
            result = run_once()
        st.success(
            f"planned {result['planned']} · sent {result['sent']} · cancelled {result['cancelled']} · "
            f"deferred {result['deferred']} · failed {result['failed']}"
        )
        aggregates.clear()
    if plan_now:
        from app.followups.planner import plan_all

        with db_session() as db:
            planned = plan_all(db)
        st.success(f"{planned} lead(s) planned")
        aggregates.clear()

    with db_session() as db:
        rows = list(
            db.execute(
                select(FollowUp).order_by(FollowUp.due_at.desc().nullslast()).limit(300)
            ).scalars()
        )
        names = {lead.id: lead.name for lead in db.execute(select(Lead)).scalars()}

    table = []
    for row in rows:
        decision = row.policy_decision_json or {}
        table.append(
            {
                "id": row.id,
                "lead": names.get(row.lead_id, row.lead_id),
                "status": row.status,
                "channel": row.channel,
                "attempt": row.attempt_no,
                "due": row.due_at.strftime("%d %b %H:%M") if row.due_at else None,
                "why": "; ".join(decision.get("reasons", []))[:80],
                "blocked": decision.get("send_blocked") or decision.get("deferred_reason") or "",
            }
        )

    stage_filter = st.multiselect(
        "Filter by status", sorted({row["status"] for row in table}), default=[]
    )
    if stage_filter:
        table = [row for row in table if row["status"] in stage_filter]
    st.dataframe(pd.DataFrame(table), use_container_width=True, hide_index=True, height=460)

    st.caption(
        "Quiet hours (21:00–09:00 IST) defer rather than cancel. Opt-outs cancel pending rows "
        "immediately, and consent is re-checked at the moment of sending, not only at planning."
    )
