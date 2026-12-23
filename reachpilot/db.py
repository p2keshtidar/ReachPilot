from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from reachpilot import models  # noqa: F401  (registers tables)


def init_db(url: str) -> Engine:
    """Create the engine and all tables. In-memory SQLite shares one connection across threads."""
    if url in ("sqlite://", "sqlite:///:memory:"):
        engine = create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    elif url.startswith("sqlite"):
        engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 15})

        @event.listens_for(engine, "connect")
        def _pragmas(dbapi_conn, _record) -> None:  # concurrent reads while a campaign runs
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=15000")
            cur.close()
    else:
        engine = create_engine(url)
    SQLModel.metadata.create_all(engine)
    _add_new_columns(engine)
    return engine


def _add_new_columns(engine: Engine) -> None:
    """Databases from earlier versions keep their data; only missing text columns are added."""
    with engine.begin() as conn:
        if engine.dialect.name == "sqlite" and "concept" not in {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(campaign)")}:
            conn.exec_driver_sql("ALTER TABLE campaign ADD COLUMN concept VARCHAR NOT NULL DEFAULT ''")


def get_session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine) as session:
        yield session
