"""Catalog + live overrides + demand. Editing here is the same path an admin API call takes."""

from __future__ import annotations

import streamlit as st
from common import db_session, header, inr
from sqlalchemy import func, select

from app.catalog import invalidate_cache, load_catalog
from app.db.models import Booking, CatalogOverride, LeadFact


def render() -> None:
    header(
        "Products",
        "Hot-editable catalog: an override row beats the JSON file, and every read invalidates its cache",
    )
    with db_session() as db:
        catalog = load_catalog(db)
        products = catalog["products"]
        interest = dict(
            db.execute(
                select(LeadFact.value, func.count())
                .where(LeadFact.key == "product_interest")
                .group_by(LeadFact.value)
            ).all()
        )
        bookings = dict(
            db.execute(select(Booking.product_id, func.count()).group_by(Booking.product_id)).all()
        )

    st.dataframe(
        [
            {
                "id": p["id"],
                "name": p["name"],
                "ex-showroom": inr(p["ex_showroom_inr"]),
                "range (IDC)": p.get("claimed_range_km_idc"),
                "verified": p.get("verified"),
                "override": p.get("override_applied", False),
                "interest": interest.get(p["id"], 0),
                "test rides": bookings.get(p["id"], 0),
            }
            for p in products
        ],
        use_container_width=True,
        hide_index=True,
    )
    st.caption(catalog.get("meta", {}).get("note", ""))

    st.subheader("Edit a product (runtime override)")
    chosen = st.selectbox("Product", [f"{p['id']} — {p['name']}" for p in products])
    product_id = chosen.split(" — ")[0]
    product = next(p for p in products if p["id"] == product_id)

    cols = st.columns(3)
    price = cols[0].number_input(
        "Ex-showroom (₹)",
        min_value=50_000,
        max_value=400_000,
        value=int(product["ex_showroom_inr"]),
        step=1000,
    )
    range_idc = cols[1].number_input(
        "Claimed range (IDC km)",
        min_value=40,
        max_value=300,
        value=int(product.get("claimed_range_km_idc") or 0),
        step=1,
    )
    verified = cols[2].checkbox(
        "Marketing-verified figure", value=bool(product.get("verified", True))
    )

    note = st.text_input("Admin note (stored with the override, shown in audit)")

    if st.button("Apply override", type="primary"):
        with db_session() as db:
            row = db.execute(
                select(CatalogOverride).where(CatalogOverride.product_id == product_id)
            ).scalar_one_or_none()
            patch = {
                "ex_showroom_inr": int(price),
                "claimed_range_km_idc": int(range_idc),
                "verified": bool(verified),
                "note": note,
            }
            if row is None:
                db.add(
                    CatalogOverride(product_id=product_id, patch_json=patch, updated_by="dashboard")
                )
            else:
                row.patch_json = {**row.patch_json, **patch}
                row.updated_by = "dashboard"
            db.commit()
        invalidate_cache()
        st.success(
            f"{product_id} overridden. The agent reads it on the next tool call — no restart, "
            "no redeploy."
        )
        st.rerun()

    with db_session() as db:
        overrides = list(db.execute(select(CatalogOverride)).scalars())
    if overrides:
        st.markdown("**Active overrides**")
        st.dataframe(
            [
                {
                    "product": o.product_id,
                    "patch": o.patch_json,
                    "by": o.updated_by,
                    "updated": o.updated_at.strftime("%d %b %H:%M"),
                }
                for o in overrides
            ],
            use_container_width=True,
            hide_index=True,
        )
        if st.button("Reset all overrides"):
            with db_session() as db:
                for override in db.execute(select(CatalogOverride)).scalars():
                    db.delete(override)
                db.commit()
            invalidate_cache()
            st.rerun()
