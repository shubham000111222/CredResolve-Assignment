"""Shared data access and styling for the Streamlit dashboard.

The dashboard reads the same database and the same aggregate functions as the report —
one definition of every metric, so a number cannot disagree between the two surfaces.
"""

from __future__ import annotations

import contextlib
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))  # so `streamlit run dashboard/app.py` can import app.*

import streamlit as st  # noqa: E402

from app import clock  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.reporting.aggregates import collect  # noqa: E402
from app.settings import business, settings  # noqa: E402

BRAND = "#0f6b53"
ACCENT = "#1f8f6f"


def page_config(title: str) -> None:
    st.set_page_config(page_title=f"Aria · {title}", page_icon="🛴", layout="wide")


def style() -> None:
    st.markdown(
        f"""
        <style>
          .block-container {{ padding-top: 2.2rem; max-width: 1280px; }}
          h1, h2, h3 {{ letter-spacing: -0.01em; }}
          div[data-testid="stMetric"] {{
              background: #f4f8f5; border: 1px solid #dfeae3; border-radius: 10px;
              padding: 12px 14px;
          }}
          div[data-testid="stMetricLabel"] p {{ font-size: 0.78rem; color: #5b6f66; }}
          .brand {{ font-size: 0.8rem; letter-spacing: .14em; text-transform: uppercase;
                    color: {BRAND}; font-weight: 700; }}
          .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px;
                    background: #eaf6ef; color: {BRAND}; font-size: 0.72rem; font-weight: 600; }}
          .muted {{ color: #6d8078; font-size: 0.86rem; }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def header(title: str, subtitle: str) -> None:
    brand = business()["brand"]["name"]
    st.markdown(f"<div class='brand'>{brand} · Aria</div>", unsafe_allow_html=True)
    st.markdown(f"### {title}")
    st.markdown(f"<div class='muted'>{subtitle}</div>", unsafe_allow_html=True)
    st.caption(
        f"DB: `{settings().database_url.split('///')[-1]}` · clock: "
        f"{clock.now_ist():%d %b %Y, %H:%M} IST · outbound: {settings().outbound_mode}"
        f"{' · mock LLM' if not settings().has_real_llm else ''}"
    )


@contextlib.contextmanager
def db_session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@st.cache_data(ttl=10)
def aggregates(_version: int = 0) -> dict[str, Any]:
    with db_session() as db:
        return collect(db)


def refresh_button() -> None:
    if st.button("Refresh", help="Aggregates are cached for 10 seconds"):
        aggregates.clear()
        st.rerun()


def pct(value: float | None) -> str:
    return "—" if value is None else f"{value:.1f}%"


def inr(value: float | None) -> str:
    return "—" if value is None else f"₹{value:,.0f}"
