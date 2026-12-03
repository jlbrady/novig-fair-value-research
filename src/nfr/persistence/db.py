"""Engine/session helpers. One DATABASE_URL; SQLite default, PostgreSQL by URL only."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from nfr.config import Settings
from nfr.persistence.models import Base


def default_database_url() -> str:
    return Settings().database_url


SQLITE_BUSY_TIMEOUT_MS = 30_000
READ_ONLY_OPTION = "nfr_read_only"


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
            # Wait for a competing writer (runner vs API vs maintenance) instead of failing
            # after the driver's default 5 s.
            cursor.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS}")
            cursor.close()
            # pysqlite emits no BEGIN before a SAVEPOINT, so each nested block committed on
            # its own and a session rollback undid only plain UPDATEs (bug hunt H7). Take
            # transaction control from the driver and begin explicitly (SQLAlchemy's
            # documented pysqlite recipe), so a failed scan or paper batch rolls back whole.
            dbapi_connection.isolation_level = None

        @event.listens_for(engine, "begin")
        def _begin(connection):  # pragma: no cover - driver hook
            # Writers take the write lock up front: a deferred transaction that reads and
            # then writes cannot upgrade while another writer holds the lock (WAL returns
            # SQLITE_BUSY at once, without the busy timeout). Read-only sessions (the API)
            # keep a deferred BEGIN so they never queue behind the runner.
            if connection.get_execution_options().get(READ_ONLY_OPTION):
                connection.exec_driver_sql("BEGIN")
            else:
                connection.exec_driver_sql("BEGIN IMMEDIATE")

    return engine


def session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    return sessionmaker(bind=engine or engine_for(), expire_on_commit=False, future=True)


@contextmanager
def session_scope(database_url: str | None = None, *, read_only: bool = False) -> Iterator[Session]:
    """One transaction. ``read_only`` sessions do not take SQLite's write lock."""

    engine = engine_for(database_url)
    if read_only:
        engine = engine.execution_options(**{READ_ONLY_OPTION: True})
    factory = session_factory(engine)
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
    _migrate_paper_trade_provenance(engine)
    _migrate_observation_read_path(engine)
    _migrate_live_order_venue(engine)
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
        connection.execute(
            text(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (:v, :t) "
                "ON CONFLICT(version) DO NOTHING"
            ),
            {"v": "2026-11-13-paper-v1.1", "t": "2026-11-13T00:00:00Z"},
        )


def _migrate_paper_trade_provenance(engine: Engine) -> None:
    """Apply the additive v1.1 trade-provenance migration to an existing store.

    ``create_all`` intentionally does not alter existing tables. The migration is additive and
    safe on both SQLite and PostgreSQL; legacy rows keep NULL provenance and default to a
    pending settlement state.
    """

    columns = {
        "paper_key": "VARCHAR(128)",
        "entry_source": "VARCHAR(32)",
        "entry_observed_at": "TEXT",
        "entry_quote_age_seconds": "TEXT",
        "entry_available_liquidity": "TEXT",
        "entry_fees_total": "TEXT",
        "execution_assumption": "VARCHAR(80)",
        "settlement_status": "VARCHAR(16) NOT NULL DEFAULT 'pending'",
        "settlement_source": "VARCHAR(64)",
        "settlement_observed_at": "TEXT",
        "settlement_note": "TEXT",
        "entry_line_source": "VARCHAR(16)",
        "entry_observation_id": "VARCHAR(64)",
        "entry_audit": "VARCHAR(48)",
        # Best-venue paper strategy (additive; NULL on earlier trades).
        "venue": "VARCHAR(16)",
        "fee_basis": "VARCHAR(48)",
        "venue_ref": "TEXT",
        "entry_alternatives": "TEXT",
    }
    existing = {column["name"] for column in inspect(engine).get_columns("demo_trades")}
    with engine.begin() as connection:
        for name, sql_type in columns.items():
            if name not in existing:
                connection.execute(text(f"ALTER TABLE demo_trades ADD COLUMN {name} {sql_type}"))
        connection.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_demo_trades_paper_key "
                "ON demo_trades (paper_key) WHERE paper_key IS NOT NULL"
            )
        )
        connection.execute(
            text(
                "UPDATE demo_trades SET settlement_status = 'resolved' "
                "WHERE status IN ('won', 'lost', 'push', 'void', 'closed') "
                "AND (settlement_status IS NULL OR settlement_status = 'pending')"
            )
        )


def _migrate_live_order_venue(engine: Engine) -> None:
    """Multi-venue live orders (2026-12-02): additive nullable columns; NULL = Kalshi."""

    tables = set(inspect(engine).get_table_names())
    if "live_orders" not in tables:
        return
    existing = {column["name"] for column in inspect(engine).get_columns("live_orders")}
    with engine.begin() as connection:
        for name, sql_type in {"venue": "VARCHAR(16)", "venue_outcome_id": "VARCHAR(96)"}.items():
            if name not in existing:
                connection.execute(text(f"ALTER TABLE live_orders ADD COLUMN {name} {sql_type}"))
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_live_orders_venue ON live_orders (venue)")
        )


def _migrate_observation_read_path(engine: Engine) -> None:
    """WAL journaling and observation indexes for the read API (2026-11-14).

    In the default rollback-journal mode every runner commit blocks all API reads, and the
    newest-first observation listing sorted ~500k rows with no index. WAL lets readers
    proceed during writes; the mode is persistent in the database file. Index creation on a
    large table takes a write lock for its duration, so run it while the runner is stopped.
    """

    statements = [
        "CREATE INDEX IF NOT EXISTS ix_observations_observed_at ON observations (observed_at)",
        (
            "CREATE INDEX IF NOT EXISTS ix_observations_market_selection_observed "
            "ON observations (market_id, selection, observed_at)"
        ),
        # The environment filter alone is unselective (almost every row is live), so the
        # planner used it and then sorted the table; this serves filter and order together.
        (
            "CREATE INDEX IF NOT EXISTS ix_observations_environment_observed "
            "ON observations (data_environment, observed_at)"
        ),
        # /health: latest ingest per source without scanning the table.
        (
            "CREATE INDEX IF NOT EXISTS ix_observations_source_ingested "
            "ON observations (source, ingested_at)"
        ),
    ]
    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))
    if engine.dialect.name == "sqlite" and ":memory:" not in str(engine.url):
        # Outside any transaction: the begin hook would otherwise wrap it in BEGIN, and SQLite
        # refuses to change the journal mode inside a transaction.
        raw = engine.raw_connection()
        try:
            raw.cursor().execute("PRAGMA journal_mode=WAL")
        finally:
            raw.close()


def drop_all(database_url: str | None = None) -> None:
    """Drop every table. Development and tests only; never call in production."""
    Base.metadata.drop_all(engine_for(database_url))
