"""Application settings and YAML config loading.

Design notes (the WHY):
- Secrets and environment-specific values come from env vars only (12-factor).
- Business/policy/model *content* lives in `config/*.yaml` so a non-engineer can
  read it, and runtime edits go to the database (see `app/policy_store.py`).
- We cache parsed YAML because every request reads policy.
"""

from __future__ import annotations

import functools
from pathlib import Path
from typing import Any

import yaml
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT_DIR / "config"
DATA_DIR = ROOT_DIR / "data"
DOCS_DIR = ROOT_DIR / "docs"


class Settings(BaseSettings):
    """Env-driven configuration. Defaults are safe for a local demo."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_env: str = "local"
    debug: bool = False
    secret_key: str = "dev-only-change-me"
    admin_token: str = "demo-admin-token"
    log_level: str = "INFO"

    database_url: str = "sqlite:///./data/runtime/dev.db"

    openai_api_key: str = ""
    gemini_api_key: str = ""
    # Overrides for gateways (Azure OpenAI, LiteLLM, a local stub in tests). Empty means
    # "use the base_url from config/models.yaml".
    openai_base_url: str = ""
    gemini_base_url: str = ""
    judge_api_key: str = ""
    judge_base_url: str = ""
    judge_model: str = "gpt-4o"

    embedding_provider: str = "hash"  # `openai` in prod, `hash` works offline
    embedding_model: str = "text-embedding-3-small"

    outbound_mode: str = "simulated"  # `live` unlocks real providers (behind allowlist)
    outbound_allowlist: str = ""
    resend_api_key: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    email_from: str = "aria@example.com"
    report_email_to: str = "demo-reports@example.com"

    enable_scheduler: bool = False
    enable_whatsapp: bool = False
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_whatsapp_from: str = ""
    scheduler_interval_minutes: int = 15
    daily_report_hour: int = 20

    # csv of failure injections; see app/agent/llm.py + app/reliability/inject.py
    failure_injection: str = ""
    rate_limit_per_minute: int = 30

    @property
    def allowlist_entries(self) -> list[str]:
        return [v.strip() for v in self.outbound_allowlist.split(",") if v.strip()]

    @property
    def failures(self) -> set[str]:
        return {v.strip() for v in self.failure_injection.split(",") if v.strip()}

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def has_real_llm(self) -> bool:
        """True when at least one real provider key is configured."""
        return bool(self.openai_api_key or self.gemini_api_key)


@functools.lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


@functools.cache
def load_config(name: str) -> dict[str, Any]:
    """Load `config/<name>.yaml`. Cached; use `reload_config()` after edits."""
    path = CONFIG_DIR / f"{name}.yaml"
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def reload_config() -> None:
    load_config.cache_clear()


def business() -> dict[str, Any]:
    return load_config("business")


def models_config() -> dict[str, Any]:
    return load_config("models")


def settings() -> Settings:
    return get_settings()
