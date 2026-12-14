"""Human handoff queue: what was escalated, why, and how long it has been waiting."""

from __future__ import annotations

import pandas as pd
import streamlit as st
from common import aggregates, db_session, header
from sqlalchemy import select

from app import clock
from app.clock import as_utc
from app.db.models import Escalation, Lead


def render() -> None:
    header(
        "Escalations",
        "Discounts above authority, complaints and low-confidence answers go to a human",
    )
    a = aggregates()

    cols = st.columns(3)
    cols[0].metric("Open", a["escalations"]["open"])
    reasons = a["escalations"]["by_reason"]
    cols[1].metric("Reason types", len({row["reason"] for row in reasons}))
    cols[2].metric("Total raised", sum(row["count"] for row in reasons))

    with db_session() as db:
        rows = list(
            db.execute(select(Escalation).order_by(Escalation.id.desc()).limit(200)).scalars()
        )
        names = {
            lead.id: (lead.name, lead.phone_e164) for lead in db.execute(select(Lead)).scalars()
        }

    if not rows:
        st.info("No escalations yet. Try the unauthorised-discount scenario in Admin & demo.")
        return

    now = clock.now()
    table = []
    for row in rows:
        name, phone = names.get(row.lead_id, ("?", "?"))
        age_hours = (
            (now - as_utc(row.created_at)).total_seconds() / 3600 if row.created_at else None
        )
        table.append(
            {
                "id": row.id,
                "lead": f"#{row.lead_id} {name}",
                "phone": phone,
                "reason": row.reason,
                "severity": row.severity,
                "status": row.status,
                "age_h": round(age_hours, 1) if age_hours is not None else None,
                "summary": (row.summary or "")[:90],
            }
        )
    st.dataframe(pd.DataFrame(table), width="stretch", hide_index=True)

    open_rows = [row for row in rows if row.status == "open"]
    if open_rows:
        st.subheader("Resolve an escalation")
        chosen = st.selectbox(
            "Escalation", [f"#{row.id} · {row.reason} · lead {row.lead_id}" for row in open_rows]
        )
        escalation_id = int(chosen.split(" · ")[0].lstrip("#"))
        note = st.text_input(
            "Resolution note", placeholder="Approved 5% goodwill discount; told Priya by phone"
        )
        if st.button("Mark resolved", type="primary"):
            with db_session() as db:
                row = db.get(Escalation, escalation_id)
                row.status = "resolved"
                row.resolved_at = clock.now()
                if note:
                    row.summary = f"{(row.summary or '').strip()} | resolved: {note}".strip(" |")
                db.commit()
            st.success(f"Escalation #{escalation_id} resolved")
            st.rerun()

    st.caption(
        "Escalation is a *stop* for the agent, never a silent continuation: the follow-up engine "
        "will not message a lead whose conversation is waiting on a human decision."
    )
