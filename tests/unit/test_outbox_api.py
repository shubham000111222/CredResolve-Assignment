"""The simulated inbox API: what the operator sees when they ask "what did we send?"."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client():
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


def _queue(db, lead, body: str, key: str):
    from app.channels import outbox as outbox_mod

    return outbox_mod.queue(db, lead, "web_chat", body, idempotency_key=key)


def test_messages_are_returned_newest_first(client, db, make_lead):
    lead = make_lead(name="Ravi Kumar")
    _queue(db, lead, "first", "api-1")
    _queue(db, lead, "second", "api-2")

    payload = client.get("/api/outbox").json()

    assert payload["count"] == 2
    assert payload["mode"] == "simulated"
    assert [row["body"] for row in payload["messages"]] == ["second", "first"]
    assert payload["messages"][0]["lead_name"] == "Ravi Kumar"
    assert payload["messages"][0]["channel"] == "web_chat"
    assert payload["messages"][0]["to"].startswith("web:")


def test_the_inbox_can_be_filtered_to_one_customer(client, db, make_lead):
    ravi = make_lead(name="Ravi")
    meera = make_lead(name="Meera", phone_e164="+919800000222")
    _queue(db, ravi, "to ravi", "api-3")
    _queue(db, meera, "to meera", "api-4")

    payload = client.get("/api/outbox", params={"lead_id": ravi.id}).json()

    assert payload["count"] == 1
    assert payload["messages"][0]["body"] == "to ravi"
    assert payload["messages"][0]["lead_name"] == "Ravi"


def test_an_empty_outbox_is_an_empty_list_not_an_error(client):
    payload = client.get("/api/outbox").json()

    assert payload == {"messages": [], "count": 0, "mode": "simulated"}


def test_the_limit_is_bounded(client):
    assert client.get("/api/outbox", params={"limit": 501}).status_code == 422
