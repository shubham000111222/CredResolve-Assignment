"""Engine/session plumbing.

SQLite needs a couple of pragmas to behave like a real database in a demo
(foreign keys + WAL for concurrent reader/writer from the API and Streamlit).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.settings import ROOT_DIR, settings

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def ensure_database_directory(url: str) -> None:
    """Create the parent directory for a relative SQLite path.

    SQLite will not create missing directories, so a fresh checkout (where
    `data/runtime/` is git-ignored and absent) fails with "unable to open database
    file". Alembic builds its own engine, so it calls this too.
    """
    if url.startswith("sqlite:///./"):
        db_path = ROOT_DIR / url.replace("sqlite:///./", "")
        db_path.parent.mkdir(parents=True, exist_ok=True)


def get_engine() -> Engine:
    global _engine, _session_factory
    if _engine is None:
        url = settings().database_url
        ensure_database_directory(url)
        kwargs: dict = {"pool_pre_ping": True, "future": True}
        if url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False}
        else:
            kwargs["pool_size"] = 5
            kwargs["max_overflow"] = 10
        _engine = create_engine(url, **kwargs)
        if url.startswith("sqlite"):

            @event.listens_for(_engine, "connect")
            def _set_pragmas(dbapi_conn, _record):  # noqa: ANN001
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA foreign_keys=ON")
                cur.execute("PRAGMA journal_mode=WAL")
                cur.execute("PRAGMA busy_timeout=5000")
                cur.close()

        _session_factory = sessionmaker(bind=_engine, expire_on_commit=False, future=True)
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    if _session_factory is None:
        get_engine()
    assert _session_factory is not None
    return _session_factory


def SessionLocal() -> Session:  # noqa: N802 - familiar SQLAlchemy name
    return get_session_factory()()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Transactional scope: commit on success, rollback on error, always close."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_db() -> Iterator[Session]:
    """FastAPI dependency."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def reset_engine() -> None:
    """Used by tests to point at a fresh database."""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None


def alembic_head() -> str | None:
    """Head revision from the migration directory, or None if Alembic is unavailable."""
    try:
        from alembic.config import Config
        from alembic.script import ScriptDirectory

        script = ScriptDirectory.from_config(Config(str(ROOT_DIR / "alembic.ini")))
        return script.get_current_head()
    except Exception:  # pragma: no cover - alembic ships with the app, this is belt and braces
        return None


def stamp_head() -> str | None:
    """Record the current schema as being at Alembic head, if nothing is recorded yet.

    `create_all()` builds the tables directly, which leaves a database that has the schema
    but no `alembic_version` row. Every later `alembic upgrade head` then fails with "table
    already exists" — the quickstart (`make seed && make up`) would break on its second
    command. Stamping the head once makes migrations a no-op until the next revision lands.
    """
    head = alembic_head()
    if not head:
        return None
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS alembic_version "
                "(version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
            )
        )
        current = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
        if current is None:
            conn.execute(
                text("INSERT INTO alembic_version (version_num) VALUES (:rev)"), {"rev": head}
            )
        return current or head


def create_all() -> None:
    """Create the schema directly (tests/quickstart). Alembic is the prod path."""
    from app.db.models import Base  # local import to avoid a cycle

    Base.metadata.create_all(get_engine())
    stamp_head()


def db_file_path() -> Path | None:
    url = settings().database_url
    if url.startswith("sqlite:///./"):
        return ROOT_DIR / url.replace("sqlite:///./", "")
    return None
