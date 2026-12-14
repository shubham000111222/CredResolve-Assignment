"""Admin surface: auth, validation, hot edits, scenario launcher."""

from __future__ import annotations

from fastapi.testclient import TestClient


def _client():
    from app.main import app

    return TestClient(app)


HEADERS = {"X-Admin-Token": "test-admin"}


def test_policy_override_is_validated_and_reversible():
    with _client() as client:
        bad = client.post(
            "/admin/policy",
            headers=HEADERS,
            json={"path": "followups.max_attempts", "value": "three"},
        )
        assert bad.status_code == 422

        ok = client.post(
            "/admin/policy", headers=HEADERS, json={"path": "followups.max_attempts", "value": 3}
        )
        assert ok.status_code == 200
        policy = client.get("/admin/policy", headers=HEADERS).json()["policy"]
        assert policy["followups"]["max_attempts"] == 3

        cleared = client.delete("/admin/policy/followups.max_attempts", headers=HEADERS)
        assert cleared.status_code == 200


def test_catalog_override_changes_the_read_path():
    from app.catalog import invalidate_cache, load_catalog
    from app.db.session import SessionLocal

    invalidate_cache()
    with _client() as client:
        patched = client.patch(
            "/admin/catalog/ather-450x",
            headers=HEADERS,
            json={"patch": {"ex_showroom_inr": 1_39_000}},
        )
        assert patched.status_code == 200
        assert patched.json()["product"]["ex_showroom_inr"] == 1_39_000

        db = SessionLocal()
        price = next(p for p in load_catalog(db)["products"] if p["id"] == "ather-450x")
        db.close()
        assert price["ex_showroom_inr"] == 1_39_000
        assert price["override_applied"] is True

        client.delete("/admin/catalog/ather-450x", headers=HEADERS)
    invalidate_cache()


def test_unknown_catalog_product_is_404():
    with _client() as client:
        response = client.patch(
            "/admin/catalog/nope", headers=HEADERS, json={"patch": {"ex_showroom_inr": 1}}
        )
        assert response.status_code == 404


def test_scenario_launcher_returns_prompt_and_lead():
    with _client() as client:
        scenarios = client.get("/admin/scenarios", headers=HEADERS).json()["scenarios"]
        assert {s["key"] for s in scenarios} == {
            "undecided",
            "competitor",
            "discount",
            "returning",
            "conflict",
            "failure",
            "optout",
        }
        activated = client.post("/admin/scenarios/optout/activate", headers=HEADERS).json()
        assert activated["lead_id"] > 0
        assert "Stop messaging" in activated["prompt"]


def test_failure_toggles_round_trip():
    with _client() as client:
        client.post("/admin/failures/clear", headers=HEADERS)
        toggled = client.post(
            "/admin/failures", headers=HEADERS, json={"flag": "llm_primary_down", "on": True}
        ).json()
        assert "llm_primary_down" in toggled["active"]
        cleared = client.post("/admin/failures/clear", headers=HEADERS).json()
        assert cleared["active"] == []


def test_clock_advance_and_reset():
    with _client() as client:
        advanced = client.post(
            "/admin/clock/advance", headers=HEADERS, json={"hours": 48, "run_jobs": False}
        ).json()
        assert advanced["clock"]["offset_seconds"] >= 48 * 3600
        reset = client.post("/admin/clock/reset", headers=HEADERS).json()
        assert reset["now"]
        assert client.get("/admin/state", headers=HEADERS).json()["clock"]["offset_seconds"] == 0
