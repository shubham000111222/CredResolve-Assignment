"""Aria dashboard — one entry point, explicit page functions.

Run with `make dashboard` (streamlit run dashboard/main.py --server.port 8501).
Pages are plain functions over `dashboard/pages.py` so the navigation stays explicit and
each page can be reviewed on its own.
"""

from __future__ import annotations

import streamlit as st
from common import page_config, style  # noqa: F401  (path bootstrap happens on import)
from views import (  # noqa: E402
    admin,
    ai_ops,
    conversations,
    escalations,
    evaluation,
    followups,
    leads,
    overview,
    products,
    reports,
)

PAGES = {
    "Overview": overview.render,
    "Leads": leads.render,
    "Conversations": conversations.render,
    "Products": products.render,
    "Follow-ups": followups.render,
    "Escalations": escalations.render,
    "AI operations": ai_ops.render,
    "Evaluation": evaluation.render,
    "Reports": reports.render,
    "Admin & demo": admin.render,
}


def main() -> None:
    page_config("Sales & AI operations")
    style()
    with st.sidebar:
        st.markdown("### Aria")
        st.caption("AI sales agent · Ather Energy")
        choice = st.radio("Go to", list(PAGES), label_visibility="collapsed")
        st.divider()
        st.caption(
            "All data is synthetic. Outbound messages go to a simulated channel by default; "
            "nothing reaches a real person."
        )
    PAGES[choice]()


if __name__ == "__main__":
    main()
