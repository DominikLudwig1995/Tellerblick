"""Engine and schema. PostgreSQL in production, a SQLite file when nothing is configured."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import Connection, Engine, event, inspect, text
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, create_engine

from app import models  # noqa: F401  (registers the tables)

# Any constant works, it only has to be the same in every instance.
_SCHEMA_LOCK = 726_311_402


def make_engine(url: str) -> Engine:
    if not url.startswith("sqlite"):
        return create_engine(url, pool_pre_ping=True, pool_recycle=1800, pool_size=5, max_overflow=5)
    options: dict[str, object] = {"connect_args": {"check_same_thread": False}}
    path = url.removeprefix("sqlite://").removeprefix("/")
    if path in ("", ":memory:"):
        options["poolclass"] = StaticPool
    else:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url, **options)

    @event.listens_for(engine, "connect")
    def _foreign_keys(connection, _record) -> None:  # type: ignore[no-untyped-def]
        connection.execute("PRAGMA foreign_keys=ON")

    return engine


def add_missing_columns(conn: Connection) -> list[str]:
    """create_all() never changes an existing table: add columns that a newer version brought along."""
    added = []
    inspector = inspect(conn)
    quote = conn.dialect.identifier_preparer.quote
    for table in SQLModel.metadata.sorted_tables:
        existing = {c["name"] for c in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in existing:
                continue
            kind = column.type.compile(conn.dialect)
            conn.execute(text(f"ALTER TABLE {quote(table.name)} ADD COLUMN {quote(column.name)} {kind}"))
            added.append(f"{table.name}.{column.name}")
    return added


def init_db(engine: Engine) -> None:
    with engine.begin() as conn:
        if conn.dialect.name == "postgresql":  # pragma: no cover  (two instances may start at the same time)
            conn.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": _SCHEMA_LOCK})
        SQLModel.metadata.create_all(conn)
        add_missing_columns(conn)
