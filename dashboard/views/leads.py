"""Lead explorer: scores, consent state, facts, objections and the score's reasons."""

from __future__ import annotations

import pandas as pd
import streamlit as st
from common import db_session, header
from sqlalchemy import select

from app.db.models import Escalation, FollowUp, Lead, LeadFact, Message, Objection


def render() -> None:
    header("Leads", "Every lead with score, consent state and the signals that moved the score")

    with db_session() as db:
        leads = list(
            db.execute(select(Lead).order_by(Lead.score.desc().nullslast(), Lead.id)).scalars()
        )

    if not leads:
        st.info("No leads yet. Run `make seed` (or the ingestion demo) first.")
        return

    stages = sorted({lead.stage for lead in leads if lead.stage})
    statuses = sorted({lead.status for lead in leads if lead.status})
    filters = st.columns(4)
    stage_filter = filters[0].multiselect("Stage", stages, default=[])
    status_filter = filters[1].multiselect("Status", statuses, default=[])
    min_score = filters[2].slider("Minimum score", 0.0, 1.0, 0.0, 0.05)
    only_consented = filters[3].checkbox("Has any consent", value=False)

    rows = []
    for lead in leads:
        if stage_filter and lead.stage not in stage_filter:
            continue
        if status_filter and lead.status not in status_filter:
            continue
        if lead.score is not None and lead.score < min_score:
            continue
        if only_consented and not (
            lead.consent_whatsapp or lead.consent_email or lead.consent_call
        ):
            continue
        rows.append(
            {
                "id": lead.id,
                "name": lead.name,
                "city": lead.city,
                "source": lead.source,
                "stage": lead.stage,
                "status": lead.status,
                "disposition": lead.disposition,
                "score": round(lead.score, 3) if lead.score is not None else None,
                "whatsapp": lead.consent_whatsapp,
                "email": lead.consent_email,
                "call": lead.consent_call,
                "dnd": lead.do_not_contact,
            }
        )

    st.caption(f"{len(rows)} of {len(leads)} leads shown")
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True, height=340)

    st.subheader("Lead detail")
    options = {f"#{row['id']} · {row['name']} · {row['stage']}": row["id"] for row in rows}
    if not options:
        return
    chosen = st.selectbox("Pick a lead", list(options))
    lead_id = options[chosen]

    with db_session() as db:
        lead = db.get(Lead, lead_id)
        facts = db.execute(select(LeadFact).where(LeadFact.lead_id == lead_id)).scalars().all()
        objections = (
            db.execute(select(Objection).where(Objection.lead_id == lead_id)).scalars().all()
        )
        followups = (
            db.execute(
                select(FollowUp).where(FollowUp.lead_id == lead_id).order_by(FollowUp.id.desc())
            )
            .scalars()
            .all()
        )
        messages = (
            db.execute(select(Message).where(Message.lead_id == lead_id).order_by(Message.id))
            .scalars()
            .all()
        )
        escalations = (
            db.execute(
                select(Escalation)
                .where(Escalation.lead_id == lead_id)
                .order_by(Escalation.id.desc())
            )
            .scalars()
            .all()
        )

        cols = st.columns(4)
        cols[0].metric("Score", "—" if lead.score is None else f"{lead.score:.2f}")
        cols[1].metric("Stage", lead.stage or "—")
        cols[2].metric("Disposition", lead.disposition or "—")
        cols[3].metric("Do not contact", "yes" if lead.do_not_contact else "no")

        if lead.score_explanation:
            explanation = lead.score_explanation
            st.caption(
                f"Model: {explanation.get('source')} · bucket {explanation.get('bucket')} · "
                f"{explanation.get('caveat', '')}"
            )
            top = explanation.get("top_features") or []
            if top:
                st.dataframe(
                    [
                        {
                            "signal": item.get("feature"),
                            "effect": item.get("direction"),
                            "note": item.get("note"),
                        }
                        for item in top
                    ],
                    use_container_width=True,
                    hide_index=True,
                )

        left, right = st.columns(2)
        with left:
            st.markdown("**Facts**")
            st.dataframe(
                [
                    {
                        "key": fact.key,
                        "value": fact.value,
                        "status": fact.status,
                        "confidence": fact.confidence,
                    }
                    for fact in facts
                ],
                use_container_width=True,
                hide_index=True,
            )
            st.markdown("**Objections**")
            st.dataframe(
                [{"category": o.category, "handled": o.handled} for o in objections],
                use_container_width=True,
                hide_index=True,
            )
        with right:
            st.markdown("**Follow-ups**")
            st.dataframe(
                [
                    {
                        "id": f.id,
                        "status": f.status,
                        "channel": f.channel,
                        "attempt": f.attempt_no,
                        "due": f.due_at.strftime("%d %b %H:%M") if f.due_at else None,
                        "reasons": "; ".join((f.policy_decision_json or {}).get("reasons", []))[
                            :60
                        ],
                    }
                    for f in followups
                ],
                use_container_width=True,
                hide_index=True,
            )
            st.markdown("**Escalations**")
            st.dataframe(
                [
                    {"reason": e.reason, "severity": e.severity, "status": e.status}
                    for e in escalations
                ],
                use_container_width=True,
                hide_index=True,
            )

        with st.expander(f"Transcript ({len(messages)} messages)"):
            for message in messages:
                who = "Customer" if message.direction == "inbound" else "Aria"
                st.markdown(f"**{who}** · {message.channel} · {message.created_at:%d %b %H:%M}")
                st.write(message.text)
