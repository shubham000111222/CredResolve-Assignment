"""Schema bootstrapping: the quickstart must survive its own second command.

`make seed` builds the schema with `create_all()`; `make up` then runs `alembic upgrade
head`. Without a recorded revision the upgrade dies with "table audit_log already
exists", which is exactly what happened on a clean clone before this fix. These tests pin
both halves: `create_all()` records head, and a database that already has tables but no
history can be brought up to head afterwards.
"""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.db.session import alembic_head, create_all, get_engine, stamp_head

ROOT = Path(__file__).resolve().parents[2]


def _alembic_config() -> Config:
    return Config(str(ROOT / "alembic.ini"))


def _recorded_revision() -> str | None:
    with get_engine().connect() as conn:
        return conn.execute(text("SELECT version_num FROM alembic_version")).scalar()


def test_create_all_records_the_head_revision() -> None:
    create_all()

    assert _recorded_revision() == alembic_head()


def test_upgrade_after_create_all_is_a_noop() -> None:
    create_all()

    command.upgrade(_alembic_config(), "head")  # raises OperationalError before the fix

    assert _recorded_revision() == alembic_head()


def test_a_database_with_tables_but_no_history_can_be_stamped() -> None:
    # The fixture seeds the schema with create_all(); dropping the revision row recreates
    # the legacy case — tables present, migration history missing.
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM alembic_version"))
    assert _recorded_revision() is None

    assert stamp_head() == alembic_head()
    command.upgrade(_alembic_config(), "head")

    assert _recorded_revision() == alembic_head()


def test_an_existing_revision_is_not_overwritten() -> None:
    create_all()
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num = 'previous_revision'"))

    assert stamp_head() == "previous_revision"
    assert _recorded_revision() == "previous_revision"
