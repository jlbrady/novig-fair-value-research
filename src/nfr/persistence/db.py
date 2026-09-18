"""Engine/session helpers. One DATABASE_URL; SQLite default, PostgreSQL by URL only."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from nfr.config import Settings
from nfr.persistence.models import Base


def default_database_url() -> str:
    return Settings().database_url


def engine_for(database_url: str | None = None) -> Engine:
    url = database_url or default_database_url()
    if url.startswith("sqlite:///") and not url.endswith(":memory:"):
        path = Path(url.removeprefix("sqlite:///"))
        path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url, future=True)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def _foreign_keys(dbapi_connection, _record):  # pragma: no cover - driver hook
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    return sessionmaker(bind=engine or engine_for(), expire_on_commit=False, future=True)


@contextmanager
def session_scope(database_url: str | None = None) -> Iterator[Session]:
    factory = session_factory(engine_for(database_url))
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_db(database_url: str | None = None) -> None:
    """Create the schema and record the schema version."""
    engine = engine_for(database_url)
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version VARCHAR(64) PRIMARY KEY, applied_at VARCHAR(40) NOT NULL)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (:v, :t) "
                "ON CONFLICT(version) DO NOTHING"
            ),
            {"v": "2026-09-18-v1", "t": "2026-09-18T00:00:00Z"},
        )


def drop_all(database_url: str | None = None) -> None:
    """Drop every table. Development and tests only; never call in production."""
    Base.metadata.drop_all(engine_for(database_url))
