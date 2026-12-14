"""Render the schema as PostgreSQL DDL, without a database.

CI and the demo run on SQLite; the deployment target is Postgres. This compiles the same
SQLAlchemy metadata through the *PostgreSQL* dialect, which catches the things SQLite never
will — an SQLite-only type, a constraint the server rejects, an identifier that needs
quoting. The output is committed so a reviewer can read the schema without a database.

    python -m scripts.postgres_ddl     # -> docs/results/postgres_schema.sql
"""

from __future__ import annotations

from pathlib import Path

OUT = Path("docs/results/postgres_schema.sql")


def render() -> tuple[str, list[str]]:
    from sqlalchemy import create_mock_engine
    from sqlalchemy.schema import CreateIndex, CreateTable

    from app.db.models import Base

    statements: list[str] = []
    tables: list[str] = []
    engine = create_mock_engine("postgresql+psycopg://", lambda *args, **kwargs: None)

    for table in Base.metadata.sorted_tables:
        tables.append(table.name)
        statements.append(str(CreateTable(table).compile(dialect=engine.dialect)).strip() + ";")
        for index in sorted(table.indexes, key=lambda item: item.name or ""):
            statements.append(str(CreateIndex(index).compile(dialect=engine.dialect)).strip() + ";")

    header = [
        "-- PostgreSQL schema, compiled from app/db/models.py via scripts/postgres_ddl.py",
        "-- Generated, not hand-written. Tables: " + ", ".join(tables),
        "",
    ]
    return "\n".join(header + statements) + "\n", tables


def main() -> int:
    ddl, tables = render()
    OUT.write_text(ddl, encoding="utf-8")
    print(f"wrote {OUT} · {len(tables)} tables")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
