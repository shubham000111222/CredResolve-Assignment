"""Deployment files are code that nobody runs until deploy day.

No Docker daemon exists in this environment (`docs/limitations.md`), so the image cannot be
built. What can be checked is everything up to that point: the YAML parses, the services and
health checks are the ones the runbook documents, the Dockerfile's entrypoint files exist,
and every environment variable the blueprint injects is a real setting.
"""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def _compose() -> dict:
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))


def _render() -> dict:
    return yaml.safe_load((ROOT / "render.yaml").read_text(encoding="utf-8"))


def test_compose_defines_the_three_services_the_runbook_promises():
    services = _compose()["services"]

    assert set(services) == {"db", "api", "dashboard"}
    assert services["db"]["image"].startswith("pgvector/pgvector")
    assert services["api"]["build"] == "."
    assert services["api"]["healthcheck"], "a container without a healthcheck is undebuggable"


def test_the_api_container_migrates_seeds_and_indexes_before_serving():
    command = _compose()["services"]["api"]["command"]

    for step in ("alembic upgrade head", "scripts.seed", "scripts.reindex_kb", "uvicorn"):
        assert step in command, f"container start is missing {step}"


def test_render_blueprint_targets_a_health_endpoint_that_exists():
    services = _render()["services"]
    api = next(service for service in services if service["type"] == "web")
    routes = (ROOT / "app" / "main.py").read_text(encoding="utf-8")

    assert api["healthCheckPath"] == "/healthz"
    assert "/healthz" in routes
    assert any(
        env.get("key") == "DATABASE_URL" and "fromDatabase" in env for env in api["envVars"]
    ), "the managed database must be wired, not hand-pasted"


def test_every_blueprint_env_var_is_a_real_setting():
    from app.settings import Settings

    fields = set(Settings.model_fields)
    for service in _render()["services"]:
        for env in service.get("envVars") or []:
            assert env["key"].lower() in fields, f"{env['key']} is not in app/settings.py"


def test_the_image_ships_everything_a_fresh_container_needs():
    """`COPY . .` is right here — but only if nothing the app reads is excluded."""
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "COPY . ." in dockerfile, "the image must contain the app, config, data and migrations"
    for required in ("app", "config", "data", "dashboard", "alembic.ini", "pyproject.toml"):
        assert (ROOT / required).exists(), f"{required} is missing from the repository"

    ignore = ROOT / ".dockerignore"
    if ignore.exists():
        ignored = {line.strip() for line in ignore.read_text().splitlines() if line.strip()}
        for required in ("app", "config", "data", "dashboard"):
            assert required not in ignored, f"{required} is excluded from the image but needed"
    assert "uvicorn" in dockerfile or "app.main" in dockerfile
