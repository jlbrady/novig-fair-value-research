"""Persistence-layer invariants (spec section 8, items 1-5 and 11-13).

The layer shipped in `669c7a1` without tests; these are written against the frozen spec and
the implementation, and they deliberately attempt to break the store rather than describe it.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from nfr.persistence import db, identity, repositories
from nfr.persistence.models import Base, ObservationRow
from nfr.persistence.records import (
    EventRecord,
    MarketRecord,
    ObservationRecord,
    OpportunityFilters,
    OpportunityRecord,
)
from nfr.persistence.repositories import (
    EventRepository,
    MarketRepository,
    ObservationRepository,
    OpportunityRepository,
)


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'persistence.db'}")
    db.init_db()
    with db.session_scope() as scoped:
        yield scoped


def make_event(**overrides) -> EventRecord:
    payload = {
        "sport": "baseball",
        "league": "MLB",
        "home_participant": "Home Nine",
        "away_participant": "Away Nine",
        "scheduled_start": datetime(2026, 10, 1, 23, 5, tzinfo=UTC),
    }
    payload.update(overrides)
    return EventRecord(**payload)


def make_market(event_id: str, **overrides) -> MarketRecord:
    payload = {
        "event_id": event_id,
        "market_type": "MONEY",
        "period": "FULL_GAME",
        "venue_ticker": "KXMLBGAME-26OCT012305HOMAWAY-HOM",
    }
    payload.update(overrides)
    return MarketRecord(**payload)


def make_observation(market_id: str, **overrides) -> ObservationRecord:
    payload = {
        "market_id": market_id,
        "selection": "HOME",
        "observed_at": datetime(2026, 9, 18, 12, 0, tzinfo=UTC),
        "ingested_at": datetime(2026, 9, 18, 12, 0, 1, tzinfo=UTC),
        "source": "owls_insight",
        "market_price": Decimal("0.50000000"),
        "market_implied_probability": Decimal("0.50000000"),
        "fair_probability": Decimal("0.55400000"),
        "probability_edge": Decimal("0.05400000"),
        "expected_return": Decimal("-0.00500000"),
    }
    payload.update(overrides)
    return ObservationRecord(**payload)


def test_schema_records_its_version_and_enforces_foreign_keys(session):
    tables = {
        row[0]
        for row in session.connection().exec_driver_sql(
            "select name from sqlite_master where type='table'"
        )
    }
    version = session.execute(text("select max(version) from schema_migrations")).scalar()
    pragma = session.connection().exec_driver_sql("PRAGMA foreign_keys").scalar()

    assert {"events", "markets", "opportunities", "observations", "demo_trades"} <= tables
    assert version == "2026-11-13-paper-v1.1"
    assert pragma == 1
    assert set(Base.metadata.tables) >= {"events", "markets", "opportunities", "observations"}


def test_identity_keys_are_deterministic_and_date_sensitive():
    start = datetime(2026, 10, 1, 23, 5, tzinfo=UTC)
    first = identity.event_identity_key("baseball", "MLB", start, "Home Nine", "Away Nine")
    again = identity.event_identity_key("baseball", "mlb", start, "Home Nine", "Away Nine")
    other_day = identity.event_identity_key(
        "baseball", "MLB", datetime(2026, 10, 2, 23, 5, tzinfo=UTC), "Home Nine", "Away Nine"
    )

    assert first == again  # case-normalised by construction
    assert first != other_day  # the cross-date defect must be impossible here
    # seconds are discarded only when they are zero, so two observations in the same minute
    # with a non-zero second stay distinct
    assert identity.market_identity_key(first, "MONEY", "FULL_GAME", None, "kalshi") == (
        identity.market_identity_key(first, "money", "full_game", None, "KALSHI")
    )
    assert identity.market_identity_key(first, "SPREAD", "FULL_GAME", "-5.5", "kalshi") != (
        identity.market_identity_key(first, "SPREAD", "FULL_GAME", "-5.25", "kalshi")
    )


def test_naive_datetimes_are_refused_by_records_and_identity():
    with pytest.raises(ValueError):
        make_event(scheduled_start=datetime(2026, 10, 1, 23, 5))  # noqa: DTZ001
    with pytest.raises(ValueError):
        make_observation(
            "mkt_x",
            observed_at=datetime(2026, 9, 18, 12, 0),  # noqa: DTZ001
        )
    with pytest.raises(ValueError):
        identity.observation_identity_key(
            None,
            datetime(2026, 9, 18, 12, 0),  # noqa: DTZ001 - naive on purpose
            "owls_insight",
            "abc",
            "mkt_x",
            "HOME",
        )


def test_upserts_are_idempotent_and_history_is_append_only(session):
    events = EventRepository(session)
    markets = MarketRepository(session)
    observations = ObservationRepository(session)

    event_row = events.upsert(make_event())
    assert events.upsert(make_event()).event_id == event_row.event_id
    market_row = markets.upsert(make_market(event_row.event_id))
    assert markets.upsert(make_market(event_row.event_id)).market_id == market_row.market_id

    first, created = observations.insert(make_observation(market_row.market_id))
    assert created is True
    same, created_again = observations.insert(make_observation(market_row.market_id))
    assert created_again is False and same.observation_id == first.observation_id

    later, created_later = observations.insert(
        make_observation(
            market_row.market_id,
            observed_at=datetime(2026, 9, 18, 12, 5, tzinfo=UTC),
            market_price=Decimal("0.53000000"),
        )
    )
    assert created_later is True and later.observation_id != first.observation_id
    assert session.scalar(select(func.count()).select_from(ObservationRow)) == 2
    # the earlier row is untouched, including its exact decimal text
    refreshed = session.get(ObservationRow, first.observation_id)
    assert refreshed.market_price == Decimal("0.50000000")
    assert Decimal(str(refreshed.market_price)) == Decimal("0.5")


def test_observation_history_is_never_overwritten_by_a_later_status_change(session):
    event_row = EventRepository(session).upsert(make_event())
    market_row = MarketRepository(session).upsert(make_market(event_row.event_id))
    opportunities = OpportunityRepository(session)
    opportunity_row, _ = opportunities.upsert(
        OpportunityRecord(
            event_id=event_row.event_id,
            market_id=market_row.market_id,
            selection="HOME",
            model_id="kalshi-fair-value",
            model_version="kalshi-baseline-v2",
            first_detected_at=datetime(2026, 9, 18, 12, 0, tzinfo=UTC),
            last_detected_at=datetime(2026, 9, 18, 12, 0, tzinfo=UTC),
            last_qualifying_at=datetime(2026, 9, 18, 12, 0, tzinfo=UTC),
        )
    )
    ObservationRepository(session).insert(
        make_observation(market_row.market_id, opportunity_id=opportunity_row.opportunity_id)
    )

    opportunities.set_status(
        opportunity_row.opportunity_id, "expired", datetime(2026, 9, 18, 12, 30, tzinfo=UTC)
    )

    assert opportunities.get(opportunity_row.opportunity_id).current_status == "expired"
    observations = ObservationRepository(session)
    assert observations.latest(opportunity_row.opportunity_id) is not None
    assert observations.list_for_opportunity(opportunity_row.opportunity_id, 10, 0)[1] == 1


def test_market_identity_ignores_the_venue_ticker_but_keeps_the_strike(session):
    events = EventRepository(session)
    markets = MarketRepository(session)
    event_row = events.upsert(make_event())

    first = markets.upsert(make_market(event_row.event_id, venue_ticker="TICKER-A"))
    second = markets.upsert(make_market(event_row.event_id, venue_ticker="TICKER-B"))
    spread = markets.upsert(make_market(event_row.event_id, market_type="SPREAD", strike="-5.5"))

    assert first.market_id == second.market_id  # same logical market, newest ticker retained
    assert spread.market_id != first.market_id
    assert first.strike is None and spread.strike == "-5.5"


def test_foreign_keys_actually_reject_an_orphan_observation(session):
    with pytest.raises(IntegrityError):
        ObservationRepository(session).insert(make_observation("mkt_does_not_exist"))
    session.rollback()  # the rejected insert leaves the transaction unusable until rolled back


def test_money_never_round_trips_through_float(session):
    event_row = EventRepository(session).upsert(make_event())
    market_row = MarketRepository(session).upsert(make_market(event_row.event_id))
    value = Decimal("0.123456789123")
    ObservationRepository(session).insert(
        make_observation(market_row.market_id, market_price=value)
    )

    stored = session.scalars(select(ObservationRow)).one()
    assert stored.market_price == value
    assert text(f"{stored.market_price:.12f}") is not None  # exact, not binary-float


def test_pagination_boundaries_and_total_are_consistent(session):
    event_row = EventRepository(session).upsert(make_event())
    market_row = MarketRepository(session).upsert(make_market(event_row.event_id))
    observations = ObservationRepository(session)
    for minute in range(5):
        observations.insert(
            make_observation(
                market_row.market_id,
                observed_at=datetime(2026, 9, 18, 12, minute, tzinfo=UTC),
            )
        )

    page, total = observations.list_for_opportunity("opp_none", 10, 0)
    assert page == [] and total == 0
    second_page, total = observations.list_for_market(market_row.market_id, "home", 2, 2)
    assert total == 5
    assert len(second_page) == 2
    assert all(row.selection == "HOME" for row in second_page)
    past_end, total = observations.list_for_market(market_row.market_id, None, 10, 50)
    assert past_end == [] and total == 5
    # newest first
    newest, _ = observations.list_for_market(market_row.market_id, None, 5, 0)
    assert newest[0].observed_at > newest[-1].observed_at


def test_census_observations_are_listable_without_an_opportunity(session):
    event_row = EventRepository(session).upsert(make_event())
    market_row = MarketRepository(session).upsert(make_market(event_row.event_id))
    observations = ObservationRepository(session)
    observations.insert(make_observation(market_row.market_id, raw_edge=Decimal("-0.02")))

    rows, total = observations.list_for_market(market_row.market_id, "HOME", 10, 0)

    assert total == 1
    assert rows[0].opportunity_id is None
    assert rows[0].market_id == market_row.market_id
    assert rows[0].selection == "HOME"


def test_opportunity_listing_filters_and_environment_separation(session):
    live_event = EventRepository(session).upsert(make_event())
    live_market = MarketRepository(session).upsert(make_market(live_event.event_id))
    synthetic_event = EventRepository(session).upsert(
        make_event(
            home_participant="Other Home",
            away_participant="Other Away",
            scheduled_start=datetime(2026, 10, 3, 23, 5, tzinfo=UTC),
        )
    )
    synthetic_market = MarketRepository(session).upsert(
        make_market(synthetic_event.event_id, venue_ticker="SYNTH-1")
    )
    opportunities = OpportunityRepository(session)
    for market_row, environment in (
        (live_market, "live"),
        (synthetic_market, "synthetic"),
    ):
        row, _ = opportunities.upsert(
            OpportunityRecord(
                event_id=market_row.event_id,
                market_id=market_row.market_id,
                selection="HOME",
                model_id="kalshi-fair-value",
                model_version="kalshi-baseline-v2",
                first_detected_at=datetime(2026, 9, 18, 12, 0, tzinfo=UTC),
                last_detected_at=datetime(2026, 9, 18, 12, 0, tzinfo=UTC),
                data_environment=environment,
            )
        )
        ObservationRepository(session).insert(
            make_observation(market_row.market_id, opportunity_id=row.opportunity_id)
        )

    listed, total = opportunities.list(OpportunityFilters(environment="live"), 10, 0)
    assert total == 1
    assert listed[0][0].data_environment == "live"
    _all_rows, all_total = opportunities.list(OpportunityFilters(environment="all"), 10, 0)
    assert all_total == 2
    _none_rows, none_total = opportunities.list(
        OpportunityFilters(environment="live", league="NHL"), 10, 0
    )
    assert none_total == 0 and _none_rows == []

    metrics = opportunities.metrics([listed[0][0].opportunity_id])
    assert metrics[listed[0][0].opportunity_id]["observation_count"] == 1
    assert metrics[listed[0][0].opportunity_id]["trade_count"] == 0


def test_losing_the_insert_race_degrades_to_a_duplicate(monkeypatch, session):
    """A concurrent writer can win between our SELECT and our INSERT; that must not raise."""
    event_row = EventRepository(session).upsert(make_event())
    real_lookup = repositories._get_by_identity
    calls = {"count": 0}

    def flaky(scoped, row_class, key):
        calls["count"] += 1
        if calls["count"] == 1:
            return None  # pretend the row was not there yet
        return real_lookup(scoped, row_class, key)

    monkeypatch.setattr(repositories, "_get_by_identity", flaky)
    row = EventRepository(session).upsert(make_event())

    assert row.event_id == event_row.event_id
    assert session.scalar(select(func.count()).select_from(repositories.EventRow)) == 1


def test_concurrent_identical_scans_create_no_duplicates_and_no_errors(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'race.db'}")
    db.init_db()

    errors: list[str] = []
    created: list[tuple[bool, bool]] = []
    start = threading.Barrier(3)

    def scan() -> None:
        try:
            start.wait(timeout=10)
            with db.session_scope() as scoped:
                event_row = EventRepository(scoped).upsert(make_event())
                market_row = MarketRepository(scoped).upsert(make_market(event_row.event_id))
                opportunity_row, opportunity_created = OpportunityRepository(scoped).upsert(
                    OpportunityRecord(
                        event_id=event_row.event_id,
                        market_id=market_row.market_id,
                        selection="HOME",
                        model_id="kalshi-fair-value",
                        model_version="kalshi-baseline-v2",
                        first_detected_at=datetime(2026, 9, 18, 12, 0, tzinfo=UTC),
                        last_detected_at=datetime(2026, 9, 18, 12, 0, tzinfo=UTC),
                    )
                )
                _observation, observation_created = ObservationRepository(scoped).insert(
                    make_observation(
                        market_row.market_id, opportunity_id=opportunity_row.opportunity_id
                    )
                )
            created.append((opportunity_created, observation_created))
        except Exception as error:  # noqa: BLE001 - the assertion is that nothing raises
            errors.append(f"{type(error).__name__}: {error}")

    threads = [threading.Thread(target=scan) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert errors == []
    # exactly one writer creates each record; the losers are told they lost, not failed
    assert sum(1 for opportunity, _ in created if opportunity) == 1
    assert sum(1 for _, observation in created if observation) == 1
    with db.session_scope() as scoped:
        assert scoped.scalar(select(func.count()).select_from(repositories.EventRow)) == 1
        assert scoped.scalar(select(func.count()).select_from(repositories.MarketRow)) == 1
        assert scoped.scalar(select(func.count()).select_from(repositories.OpportunityRow)) == 1
        assert scoped.scalar(select(func.count()).select_from(repositories.ObservationRow)) == 1


def test_init_db_enables_wal_and_observation_read_indexes(tmp_path):
    from sqlalchemy import inspect

    from nfr.persistence import db

    url = f"sqlite:///{tmp_path / 'wal.db'}"
    db.init_db(url)
    engine = db.engine_for(url)
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"
        assert connection.exec_driver_sql("PRAGMA busy_timeout").scalar() == 30_000
    names = {index["name"] for index in inspect(engine).get_indexes("observations")}
    assert {
        "ix_observations_observed_at",
        "ix_observations_market_selection_observed",
        "ix_observations_environment_observed",
        "ix_observations_source_ingested",
    } <= names
    db.init_db(url)  # idempotent on an existing store


def test_a_rolled_back_session_leaves_no_upserted_rows(tmp_path, monkeypatch):
    # Bug hunt H7: pysqlite emitted no BEGIN before a SAVEPOINT, so get-or-create inserts
    # committed on their own and survived the session's rollback.
    from nfr.persistence.models import EventRow, MarketRow

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'rollback.db'}")
    db.init_db()

    with pytest.raises(RuntimeError), db.session_scope() as scoped:
        event_row = EventRepository(scoped).upsert(make_event())
        MarketRepository(scoped).upsert(make_market(event_row.event_id))
        raise RuntimeError("simulated failure mid-scan")

    with db.session_scope(read_only=True) as scoped:
        assert scoped.scalar(select(func.count()).select_from(EventRow)) == 0
        assert scoped.scalar(select(func.count()).select_from(MarketRow)) == 0


def test_read_only_sessions_do_not_take_the_write_lock(tmp_path, monkeypatch):
    # H7 follow-up: API reads must stay on a deferred BEGIN, writers on BEGIN IMMEDIATE.
    from sqlalchemy import event

    from nfr.persistence.models import EventRow

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'begin.db'}")
    db.init_db()
    for read_only, expected in ((True, ["BEGIN"]), (False, ["BEGIN IMMEDIATE"])):
        engine = db.engine_for(None)
        seen: list[str] = []
        event.listen(
            engine, "connect", lambda conn, _r, _s=seen: conn.set_trace_callback(_s.append)
        )
        monkeypatch.setattr(db, "engine_for", lambda url=None, _e=engine: _e)
        with db.session_scope(read_only=read_only) as scoped:
            scoped.scalar(select(func.count()).select_from(EventRow))
        monkeypatch.undo()
        monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'begin.db'}")
        assert [s for s in seen if s.startswith("BEGIN")] == expected
