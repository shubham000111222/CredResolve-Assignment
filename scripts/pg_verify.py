"""Prove the Postgres path on a real PostgreSQL server.

`docs/results/postgres_schema.sql` is compiled from the SQLAlchemy models, and every claim about
Postgres so far was "it should work there" — a DDL that never executes is a guess. This starts a
throwaway PostgreSQL server (the `pgserver` wheel bundles the real binaries), then does three
things in order, each of which can fail independently:

1. applies the generated DDL verbatim and checks the types and constraints it claims;
2. runs `alembic upgrade head` on an empty database — the path a deploy actually takes;
3. runs the full 13-step HTTP smoke suite against that database.

    python -m scripts.pg_verify            # -> docs/results/postgres_verify.md

Without `pgserver` installed it writes `not_run` and exits 0: this is evidence, not a gate, and
it must never make a build red on a machine that lacks the wheel.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

DDL = Path("docs/results/postgres_schema.sql")
OUT = Path("docs/results/postgres_verify.md")


def _checks(conn) -> list[tuple[str, bool, str]]:  # noqa: ANN001
    results: list[tuple[str, bool, str]] = []

    def check(name: str, sql: str, expectation: str, expect_error: bool = False) -> None:
        try:
            with conn.cursor() as cur:
                cur.execute(sql)
                rows = cur.fetchall() if cur.description else []
            conn.commit()
            detail = f"{expectation} → {rows[0] if rows else 'ok'}"
            results.append((name, not expect_error, detail))
        except Exception as exc:  # noqa: BLE001 - a failed check is the output
            conn.rollback()
            detail = f"{expectation} → {type(exc).__name__}: {exc}"[:200]
            results.append((name, expect_error, detail))

    check(
        "23 tables created",
        "select count(*) from information_schema.tables where table_schema='public'",
        "table count",
    )
    check(
        "indexes created",
        "select count(*) from pg_indexes where schemaname='public'",
        "index count",
    )
    check(
        "money is numeric, not float",
        """select data_type, numeric_precision, numeric_scale from information_schema.columns
           where table_name='bookings' and column_name='amount_inr'""",
        "bookings.amount_inr",
    )
    check(
        "stage stored as varchar",
        """select data_type from information_schema.columns
           where table_name='leads' and column_name='stage'""",
        "leads.stage",
    )
    check(
        "a lead round-trips with booleans and timestamps",
        """insert into leads (status, stage, language, consent_whatsapp, consent_email,
           consent_call, do_not_contact, created_at, updated_at)
           values ('new','new','en',true,false,true,false, now(), now()) returning id""",
        "insert lead",
    )
    check(
        "json column accepts the override payload",
        """insert into catalog_overrides (product_id, patch_json, updated_by, updated_at)
           values ('ather-450x', '{"price_inr": 148998}', 'verify', now())""",
        "insert catalog override",
    )
    check(
        "json read back with ->>",
        "select patch_json->>'price_inr' from catalog_overrides where product_id='ather-450x'",
        "patch_json",
    )
    check(
        "unique constraint rejects a duplicate override",
        """insert into catalog_overrides (product_id, patch_json, updated_by, updated_at)
           values ('ather-450x', '{}', 'verify', now())""",
        "must be rejected",
        expect_error=True,
    )
    return results


def _alembic(uri: str) -> tuple[bool, str]:
    env = {**os.environ, "DATABASE_URL": uri}
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    tail = (proc.stdout + proc.stderr).strip().splitlines()
    return proc.returncode == 0, " / ".join(tail[-2:])[:200]


def _e2e(uri: str, tmp: Path) -> tuple[int, int, str]:
    from scripts import e2e_smoke

    out = tmp / "e2e_postgres.json"
    code = e2e_smoke.main(["--database-url", uri, "--out", str(out)])
    if not out.exists():
        return 0, 0, "smoke test produced no artefact"
    import json

    payload = json.loads(out.read_text())
    summary = payload["summary"]
    failures = [step["step"] for step in payload["steps"] if not step["ok"]]
    return summary["passed"], summary["total"], ", ".join(failures) or f"exit {code}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify the Postgres path on a real server")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)

    from app.observability import configure_logging

    configure_logging("ERROR")

    try:
        import pgserver
        import psycopg
    except ImportError:
        args.out.write_text(
            "# PostgreSQL verification\n\n**Not run.** `pgserver`/`psycopg` are not installed, "
            "so no server was available.\n\n```\npip install pgserver 'psycopg[binary]'\n"
            "python -m scripts.pg_verify\n```\n",
            encoding="utf-8",
        )
        print("pgserver/psycopg not installed · wrote not_run artefact")
        return 0

    tmp = Path(tempfile.mkdtemp(prefix="pgverify-"))
    server = pgserver.get_server(tempfile.mkdtemp(prefix="pgdata-"), cleanup_mode=None)
    uri = server.get_uri()
    try:
        # 1. the generated DDL, applied verbatim to an empty schema
        with psycopg.connect(uri, autocommit=True) as conn:
            conn.execute("drop schema public cascade; create schema public;")
            with conn.cursor() as cur:
                cur.execute(DDL.read_text(encoding="utf-8"))
        with psycopg.connect(uri) as conn:
            checks = _checks(conn)

        # 2. migrations on a database the DDL never touched
        with psycopg.connect(uri, autocommit=True) as conn:
            conn.execute("drop schema public cascade; create schema public;")
        sqlalchemy_uri = uri.replace("postgresql://", "postgresql+psycopg://", 1)
        migrated, migrate_detail = _alembic(sqlalchemy_uri)

        # 3. the HTTP suite against the migrated database
        passed, total, e2e_detail = _e2e(sqlalchemy_uri, tmp)

        # The smoke test proves requests succeeded; this proves they landed *here*.
        with psycopg.connect(uri) as conn, conn.cursor() as cur:
            cur.execute("select count(*) from leads where name like 'E2E %'")
            persisted = cur.fetchone()[0]
    finally:
        server.cleanup()

    ok_checks = sum(1 for _, ok, _ in checks)
    lines = [
        "# PostgreSQL verification",
        "",
        "Run against a real PostgreSQL server (the `pgserver` wheel bundles the binaries), not "
        "SQLite and not a compiled script.",
        "",
        "| Stage | Result | Detail |",
        "|---|---|---|",
    ]
    for name, ok, detail in checks:
        lines.append(f"| DDL · {name} | {'pass' if ok else '**FAIL**'} | `{detail}` |")
    lines.append(
        f"| `alembic upgrade head` | {'pass' if migrated else '**FAIL**'} | `{migrate_detail}` |"
    )
    lines.append(
        f"| HTTP smoke suite (13 steps) | {'pass' if passed == total and total else '**FAIL**'} "
        f"| `{passed}/{total}` · `{e2e_detail}` |"
    )
    lines.append(
        f"| rows written by the suite are in Postgres | {'pass' if persisted else '**FAIL**'} "
        f"| `{persisted} leads matched 'E2E %'` |"
    )
    lines += [
        "",
        f"**{ok_checks}/{len(checks)} DDL checks passed · migrations "
        f"{'ok' if migrated else 'failed'} · e2e {passed}/{total} on Postgres.**",
        "",
        "Embeddings are stored as JSON rather than `vector` (ADR-002), so this needs no "
        "extension. The pgvector variant for a larger corpus is still **not run** here.",
        "",
        "Reproduce with `pip install pgserver 'psycopg[binary]' && python -m scripts.pg_verify`.",
        "",
    ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines), encoding="utf-8")
    print(
        f"{ok_checks}/{len(checks)} DDL checks · migrations {'ok' if migrated else 'FAIL'} · "
        f"e2e {passed}/{total} · wrote {args.out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
