"""The catalogue is where every quoted number comes from, so it gets its own tests.

Until now it was only exercised through the API and the agent, which meant the parts that
decide *which* product a customer meant, what an offer applies to, and how a comparison is
assembled had no direct coverage. Those are exactly the places where a silent wrong answer at
the wrong moment gets quoted to a customer.
"""

from __future__ import annotations

import pytest

from app import catalog
from app.db.models import CatalogOverride


@pytest.fixture(autouse=True)
def fresh_catalog():
    catalog.invalidate_cache()
    yield
    catalog.invalidate_cache()


# --- resolving what the customer said ---------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("rizta", "rizta-s"),
        ("Rizta S", "rizta-s"),
        ("ather-450x", "ather-450x"),
        ("450 X", "ather-450x"),
        ("450x", "ather-450x"),
        ("apex", "ather-450-apex"),
        ("Ather 450 Apex", "ather-450-apex"),
    ],
)
def test_free_text_resolves_to_a_product(text: str, expected: str) -> None:
    assert catalog.resolve_product_id(None, text) == expected


@pytest.mark.parametrize("text", ["", "   ", "club car", "activa"])
def test_unrecognised_text_resolves_to_nothing(text: str) -> None:
    assert catalog.resolve_product_id(None, text) is None


def test_product_lookup_accepts_id_or_name() -> None:
    assert catalog.get_product(None, "ather-450x")["name"] == "Ather 450X"
    assert catalog.get_product(None, "Ather 450X")["id"] == "ather-450x"
    assert catalog.get_product(None, "does-not-exist") is None


# --- filtering --------------------------------------------------------------


def test_products_are_ordered_by_price() -> None:
    prices = [p["ex_showroom_inr"] for p in catalog.list_products(None)]
    assert prices == sorted(prices)
    assert len(prices) == 5


def test_filters_compose() -> None:
    family = catalog.list_products(None, segment="family")
    assert {p["family"] for p in family} == {"Rizta"}

    under = catalog.list_products(None, max_price=140_000)
    assert all(p["ex_showroom_inr"] <= 140_000 for p in under)
    assert "ather-450-apex" not in {p["id"] for p in under}

    family_450_under = catalog.list_products(None, family="450", max_price=140_000)
    assert [p["id"] for p in family_450_under] == ["ather-450s"]


def test_unknown_filter_values_return_nothing_rather_than_everything() -> None:
    assert catalog.list_products(None, segment="spaceship") == []
    assert catalog.list_products(None, max_price=1_000) == []


# --- offers and comparisons -------------------------------------------------


def test_offers_are_filtered_by_city_but_generic_offers_always_apply() -> None:
    x_offers = {o["code"] for o in catalog.get_offers(None, "ather-450x", city="Bengaluru")}
    assert {"COMMUTE-BOOST-2026", "WARP-WEEKEND"} <= x_offers

    delhi = {o["code"] for o in catalog.get_offers(None, "ather-450x", city="Delhi")}
    assert "WARP-WEEKEND" not in delhi, "a Bengaluru-only offer must not leak"
    assert "COMMUTE-BOOST-2026" in delhi


def test_offers_without_a_city_argument_return_everything() -> None:
    assert len(catalog.get_offers(None, "ather-450x")) == 2
    assert catalog.get_offers(None, "no-such-product") == []
    assert catalog.get_offers(None, "ather-450-apex") == []


def test_a_comparison_carries_only_the_fields_that_matter() -> None:
    rows = catalog.compare(None, ["ather-450x", "rizta-s", "no-such-product"])

    assert [row["id"] for row in rows] == ["ather-450x", "rizta-s"]
    assert "offers" not in rows[0], "free-form fields must not reach the model"
    for row in rows:
        assert row["ex_showroom_inr"] and row["claimed_range_km_idc"]


# --- overrides --------------------------------------------------------------


def test_an_override_patches_the_product_and_drops_its_verified_stamp(db) -> None:
    db.add(
        CatalogOverride(
            product_id="ather-450x",
            patch_json={"ex_showroom_inr": 149_999},
            updated_by="test",
        )
    )
    db.commit()

    product = catalog.get_product(db, "ather-450x")
    assert product["ex_showroom_inr"] == 149_999
    assert product["override_applied"] is True
    assert product["verified"] is False, "an edited price is no longer the checked one"


def test_an_override_for_an_unknown_product_is_ignored(db) -> None:
    db.add(CatalogOverride(product_id="club-car", patch_json={"price": 1}, updated_by="test"))
    db.commit()

    assert catalog.get_product(db, "club-car") is None
    assert len(catalog.list_products(db)) == 5


# --- source metadata --------------------------------------------------------


def test_the_catalogue_records_where_its_numbers_came_from() -> None:
    meta = catalog.catalog_meta()

    assert catalog.source_path().name == "catalog.json"

    assert meta["snapshot_date"]
    assert meta["source"].startswith("https://")
    for product in catalog.list_products(None):
        assert product["source_url"].startswith("https://")
        assert product["verified_on"] == meta["snapshot_date"]


# --- competitors ------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ola", "ola-s1"),
        ("Ola S1 Pro", "ola-s1"),
        ("iqube", "tvs-iqube"),
        ("TVS", "tvs-iqube"),
        ("chetak", "bajaj-chetak"),
    ],
)
def test_competitor_lookup_is_fuzzy(text: str, expected: str) -> None:
    entry = catalog.get_competitor(text)
    assert entry is not None and entry["id"] == expected


@pytest.mark.parametrize("text", ["", "   ", "unicycle"])
def test_unknown_competitor_returns_nothing(text: str) -> None:
    assert catalog.get_competitor(text) is None


def test_competitor_meta_states_the_hedging_policy() -> None:
    meta = catalog.competitors_meta()

    policy = meta["policy"].lower()
    assert "never state a competitor's price" in policy
    assert "confidence=high" in policy


def test_editing_the_file_is_picked_up_without_a_restart(tmp_path, monkeypatch) -> None:
    """A saved edit must win, even when two writes land in the same timestamp tick.

    The cache used to key on the file's mtime, which silently kept the stale parse on
    filesystems with coarse timestamps. It now keys on a content digest.
    """
    import json
    import shutil
    import time

    copy = tmp_path / "catalog.json"
    shutil.copy(catalog.source_path(), copy)
    monkeypatch.setattr(catalog, "CATALOG_PATH", copy)
    catalog.invalidate_cache()

    assert catalog.get_product(None, "ather-450x")["ex_showroom_inr"] == 148_998

    data = json.loads(copy.read_text())
    for product in data["products"]:
        if product["id"] == "ather-450x":
            product["ex_showroom_inr"] = 151_111
    copy.write_text(json.dumps(data))
    time.sleep(0.01)  # let the mtime move

    assert catalog.get_product(None, "ather-450x")["ex_showroom_inr"] == 151_111
