"""The live-edit promise, tested end to end.

The README claims an evaluator can change a price in the admin panel and watch the agent
quote the new number in the next turn. `test_catalog_override_changes_the_read_path` only
proves the database row is merged on read — it says nothing about what the *agent* says.

These tests drive the real HTTP surface: admin PATCH, then a customer turn on `/api/chat`,
then the reply text. They also check the stale price is gone, because "quotes the new
number while still mentioning the old one" would be worse than no edit at all.
"""

from __future__ import annotations

import pytest

HEADERS = {"X-Admin-Token": "test-admin"}


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient

    from app.catalog import invalidate_cache
    from app.main import app

    invalidate_cache()
    with TestClient(app) as test_client:
        yield test_client
    invalidate_cache()


def _chat(client, lead_id: int, message: str) -> dict:
    response = client.post("/api/chat", json={"lead_id": lead_id, "message": message})
    assert response.status_code == 200, response.text
    return response.json()


def _patch_price(client, inr: int) -> None:
    response = client.patch(
        "/admin/catalog/ather-450x",
        headers=HEADERS,
        json={"patch": {"ex_showroom_inr": inr}},
    )
    assert response.status_code == 200, response.text


def _file_price() -> int:
    from app.catalog import load_catalog

    return next(p for p in load_catalog(None)["products"] if p["id"] == "ather-450x")[
        "ex_showroom_inr"
    ]


def _indian(inr_amount: int) -> str:
    """The digits as a customer reads them: 140000 -> ``1,40,000``."""
    from app.formatting import inr

    return inr(inr_amount).lstrip("₹")


def test_price_edit_changes_what_the_agent_quotes(client, make_lead):
    lead = make_lead()
    original = _file_price()
    assert original != 145_000

    _patch_price(client, 145_000)
    turn = _chat(client, lead.id, "What is the price of the 450X?")

    assert "1,45,000" in turn["reply"]
    assert "1,40,000" not in turn["reply"], "the agent quoted the pre-edit price as well"
    assert [call["name"] for call in turn["tool_calls"]] == ["get_product"]
    assert turn["guardrail"]["ok"] is True, turn["guardrail"]


def test_removing_the_edit_restores_the_file_price(client, make_lead):
    lead = make_lead()
    original = _file_price()

    _patch_price(client, 145_000)
    assert "1,45,000" in _chat(client, lead.id, "What is the price of the 450X?")["reply"]

    cleared = client.delete("/admin/catalog/ather-450x", headers=HEADERS)
    assert cleared.status_code == 200

    turn = _chat(client, lead.id, "And the price of the 450X now?")
    assert _indian(original) in turn["reply"]
    assert "1,45,000" not in turn["reply"], "a deleted override is still being quoted"
    assert turn["guardrail"]["ok"] is True, turn["guardrail"]


def test_an_edit_does_not_leak_into_a_different_variant(client, make_lead):
    """Overrides are per product; editing the 450X must leave the Rizta alone."""
    lead = make_lead()
    _patch_price(client, 145_000)

    turn = _chat(client, lead.id, "What does the Rizta S cost?")

    assert "1,09,000" in turn["reply"]
    assert "1,45,000" not in turn["reply"]
    assert turn["guardrail"]["ok"] is True, turn["guardrail"]
