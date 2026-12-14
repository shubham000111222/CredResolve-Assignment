"""Admin & demo: the controls an evaluator needs during a live session."""

from __future__ import annotations

import json

import streamlit as st
from common import db_session, header

from app import clock
from app.admin.scenarios import list_scenarios
from app.catalog import invalidate_cache
from app.db.models import PolicyOverride
from app.policy_store import flattened_paths, get_policy
from app.reliability import inject
from app.settings import reload_config, settings


def render() -> None:
    header(
        "Admin & demo",
        "Clock, failure injection, policy, catalog and the seven evaluation scenarios",
    )

    tab_clock, tab_fail, tab_policy, tab_scenarios, tab_kb = st.tabs(
        ["Clock", "Failures & modes", "Policy", "Scenarios", "Knowledge base"]
    )

    with tab_clock:
        st.markdown("**Simulated clock**")
        st.caption(
            f"Now: {clock.now_ist():%d %b %Y, %H:%M} IST · offset {clock.CLOCK.offset_seconds / 3600:.1f} h"
        )
        cols = st.columns(4)
        if cols[0].button("+1 hour"):
            clock.advance(hours=1)
            st.rerun()
        if cols[1].button("+6 hours"):
            clock.advance(hours=6)
            st.rerun()
        if cols[2].button("+1 day"):
            clock.advance(days=1)
            st.rerun()
        if cols[3].button("Reset to real time"):
            clock.reset()
            st.rerun()

        jump = st.number_input("Jump N hours and run a follow-up tick", 0.0, 240.0, 24.0, 1.0)
        if st.button("Advance and tick", type="primary"):
            clock.advance(hours=float(jump))
            from app.followups.worker import run_once

            result = run_once()
            st.success(f"now {clock.now_ist():%d %b %H:%M} IST · tick {result}")

    with tab_fail:
        st.markdown("**Failure injection**")
        active = {str(flag) for flag in inject.active()}
        flags = [
            "llm_primary_down",
            "llm_all_down",
            "tool_slow",
            "tool_error",
            "db_slow",
            "channel_error",
        ]
        cols = st.columns(3)
        for index, flag in enumerate(flags):
            key = f"flag_{flag}"
            value = cols[index % 3].checkbox(flag, value=flag in active, key=key)
            if value and flag not in active:
                inject.trigger(flag, True)
            elif not value and flag in active:
                inject.trigger(flag, False)
        if st.button("Clear all failures"):
            inject.clear()
            st.rerun()

        st.markdown("**Runtime modes**")
        cfg = settings()
        st.code(
            json.dumps(
                {
                    "llm": "live" if cfg.has_real_llm else "offline mock (scripted test double)",
                    "outbound_mode": cfg.outbound_mode,
                    "allowlist": cfg.allowlist_entries,
                    "whatsapp_enabled": cfg.enable_whatsapp,
                    "scheduler": cfg.enable_scheduler,
                },
                indent=2,
            ),
            language="json",
        )

    with tab_policy:
        st.markdown("**Live policy overrides**")
        st.caption(
            "Values are validated against the type in config/policy.yaml. The agent reads them on "
            "every turn — no restart."
        )
        policy = get_policy()
        paths = flattened_paths(policy)
        path = st.selectbox("Path", paths)
        current = policy
        for part in path.split("."):
            current = current[part] if isinstance(current, dict) else current[int(part)]
        raw = st.text_input("New value (JSON)", value=json.dumps(current))
        if st.button("Apply override", type="primary"):
            try:
                parsed = json.loads(raw)
                from app.policy_store import set_override

                with db_session() as db:
                    set_override(db, path, parsed, actor="dashboard")
                st.success(f"{path} = {parsed}")
                st.rerun()
            except Exception as exc:  # noqa: BLE001 - surfaced to the operator
                st.error(str(exc))

        with db_session() as db:
            overrides = list(db.query(PolicyOverride).all())
        if overrides:
            st.dataframe(
                [
                    {"path": row.path, "value": row.value_json, "by": row.updated_by}
                    for row in overrides
                ],
                use_container_width=True,
                hide_index=True,
            )
            if st.button("Clear overrides"):
                with db_session() as db:
                    for row in db.query(PolicyOverride).all():
                        db.delete(row)
                    db.commit()
                st.rerun()

    with tab_scenarios:
        st.markdown("**Scenario launcher**")
        st.caption(
            "Each card pins a lead and gives the exact line to type in the chat window. "
            "Failure flags are set for you where a scenario needs them."
        )
        with db_session() as db:
            scenarios = list_scenarios(db)
        for scenario in scenarios:
            with st.expander(scenario["title"]):
                st.markdown(f"**Lead:** #{scenario['lead_id']} · {scenario['lead_name']}")
                st.code(scenario["prompt"], language="text")
                if scenario["failure_flags"]:
                    st.caption("Injects: " + ", ".join(scenario["failure_flags"]))
                st.markdown(f"*What to point out:* {scenario['what_to_point_out']}")
                if st.button(f"Arm “{scenario['title']}”", key=f"arm_{scenario['key']}"):
                    from app.admin.scenarios import activate

                    with db_session() as db:
                        result = activate(db, scenario["key"])
                    st.success(
                        f"Lead #{result['lead_id']} ready · flags {result['failure_flags'] or 'none'} · "
                        f"open {result['chat_url']}"
                    )

    with tab_kb:
        st.markdown("**Knowledge base**")
        st.caption("Re-index after editing anything under data/kb/. The agent cites chunk ids.")
        if st.button("Re-index knowledge base", type="primary"):
            from app.rag.indexer import reindex

            with db_session() as db:
                stats = reindex(db)
            st.success(f"{stats['chunks']} chunks from {stats['documents']} documents")
        if st.button("Reload config from disk"):
            reload_config()
            invalidate_cache()
            st.success("config/ reloaded")
