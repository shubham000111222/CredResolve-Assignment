"""`.env.example` and Settings must stay in step.

The WhatsApp bug that prompted this test was exactly a settings/documentation mismatch:
the runbook promised `TWILIO_*` variables that did not exist, so an operator following the
docs would configure nothing and see the adapter read the SMTP credentials instead.
"""

from __future__ import annotations

import re
from pathlib import Path

from app.settings import Settings

ROOT = Path(__file__).resolve().parents[2]


def _documented_keys() -> set[str]:
    text = (ROOT / ".env.example").read_text()
    return set(re.findall(r"^([A-Z0-9_]+)=", text, re.M))


def test_every_setting_is_documented() -> None:
    documented = _documented_keys()
    fields = {name.upper() for name in Settings.model_fields}
    assert fields - documented == set(), (
        "settings missing from .env.example: " f"{sorted(fields - documented)}"
    )


def test_every_documented_variable_exists() -> None:
    documented = _documented_keys()
    fields = {name.upper() for name in Settings.model_fields}
    assert documented - fields == set(), (
        ".env.example documents variables that Settings ignores (pydantic is configured "
        f"with extra='ignore', so they fail silently): {sorted(documented - fields)}"
    )
