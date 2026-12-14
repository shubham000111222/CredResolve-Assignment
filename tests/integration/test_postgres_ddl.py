"""The deployment target is Postgres; CI runs SQLite. This closes the gap as far as it can
be closed without a server: the schema is compiled through the PostgreSQL dialect and the
result is checked for the mistakes SQLite never surfaces."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _ddl() -> tuple[str, list[str]]:
    from scripts.postgres_ddl import render

    return render()


def test_every_table_compiles_for_postgres() -> None:
    from app.db.models import Base

    ddl, tables = _ddl()

    assert sorted(tables) == sorted(Base.metadata.tables), "no table may be skipped"
    assert ddl.count("CREATE TABLE") == len(tables)
    for name in ("leads", "followups", "llm_calls", "kb_chunks", "audit_log", "outbox"):
        assert f"CREATE TABLE {name}" in ddl


def test_no_sqlite_only_types_leak_into_the_postgres_schema() -> None:
    ddl, _ = _ddl()

    assert "DATETIME" not in ddl.upper(), "SQLite's DATETIME has no Postgres equivalent"
    assert "AUTOINCREMENT" not in ddl.upper()
    assert "JSONB" not in ddl, "plain JSON is used deliberately (ADR-002: no pgvector type yet)"


def test_the_committed_schema_matches_the_models() -> None:
    committed = ROOT / "docs" / "results" / "postgres_schema.sql"
    if not committed.exists():  # pragma: no cover - artefact may be regenerated
        return
    ddl, _ = _ddl()

    assert (
        committed.read_text(encoding="utf-8").strip() == ddl.strip()
    ), "docs/results/postgres_schema.sql is stale — run `python -m scripts.postgres_ddl`"
