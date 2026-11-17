"""Invariants of the application services (spec section 8, items 1-9 and 13)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from nfr.persistence import db
from nfr.persistence.models import MarketRow, ObservationRow, OpportunityRow
from nfr.services import performance, record, trading


def scan_row(index: int = 0, **overrides) -> dict:
    """A distinguishable row: a different ``index`` is a different event *and* market.

    Market identity deliberately excludes the venue ticker (spec section 3), so two rows that
    differ only by ticker collapse to one market — tests that need separate markets vary the
    event instead.
    """
    day = 1 + index % 27
    row = {
        "sport": "baseball",
        "league": "MLB",
        "scheduled_start": f"2026-10-{day:02d}T23:05:00+00:00",
        "home_team": f"Home Nine {index}",
        "away_team": f"Away Nine {index}",
        "period": "FULL_GAME",
        "market_type": "MONEY",
        "strike": None,
        "is_live": False,
        "kalshi_ticker": f"KXMLBGAME-26OCT{day:02d}2305HOM{index}AWY{index}-HOM",
        "kalshi_event_ticker": f"KXMLBGAME-26OCT{day:02d}2305HOM{index}AWY{index}",
        "series_ticker": "KXMLBGAME",
        "yes_side": "HOME",
        "side": "HOME",
        "received_at": "2026-09-18T12:00:00+00:00",
        "ask": "0.5000",
        "fair_probability": "0.5600",
        "fair_valid": True,
        "fair_reason": "fresh two-sided source",
        "uncertainty": "0.02",
        "source_age_seconds": "12.5",
        "fee_per_contract": "0.0200",
        "fee_multiplier": "1",
        "allowance": "0.045",
        "raw_edge": "0.0600",
        "net_edge": "-0.0050",
        "decision": "DIAGNOSTIC_ONLY",
        "research_decision": "NO_RESEARCH_CANDIDATE",
        "ask_size_contracts": "500",
    }
    row.update(overrides)
    return row


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'services.db'}")
    db.init_db()
    return tmp_path


def opportunity_id_for(ticker: str) -> str:
    with db.session_scope() as session:
        market = session.scalars(select(MarketRow).where(MarketRow.venue_ticker == ticker)).one()
        return (
            session.scalars(
                select(OpportunityRow).where(OpportunityRow.market_id == market.market_id)
            )
            .one()
            .opportunity_id
        )


def test_repeated_scan_does_not_duplicate_any_logical_record(store):
    rows = [scan_row(0), scan_row(0, side="AWAY")]

    first = record.record_scan(rows)
    second = record.record_scan(rows)

    # both contract sides hang off the same Kalshi market, so one market carries two opportunities
    assert first.recorded == 2 and first.events == 1 and first.markets == 1
    assert first.opportunities == 2 and first.opportunities_created == 2
    assert second.duplicates == 2 and second.recorded == 0
    assert second.opportunities_created == 0
    with db.session_scope() as session:
        assert session.scalar(select(func.count()).select_from(ObservationRow)) == 2


def test_one_opportunity_accumulates_observations_and_history_is_preserved(store):
    record.record_scan([scan_row(received_at="2026-09-18T12:00:00+00:00", ask="0.5000")])
    record.record_scan([scan_row(received_at="2026-09-18T12:01:00+00:00", ask="0.5200")])
    # a later poll that is no longer positive must attach, not create a second opportunity
    record.record_scan(
        [
            scan_row(
                received_at="2026-09-18T12:02:00+00:00",
                ask="0.5800",
                fair_probability="0.5700",
                raw_edge="-0.0100",
            )
        ]
    )

    with db.session_scope() as session:
        opportunities = session.scalars(select(OpportunityRow)).all()
        observations = session.scalars(
            select(ObservationRow).order_by(ObservationRow.observed_at)
        ).all()
    assert len(opportunities) == 1
    assert [row.market_price for row in observations] == [
        Decimal("0.5000"),
        Decimal("0.5200"),
        Decimal("0.5800"),
    ]
    assert all(row.opportunity_id == opportunities[0].opportunity_id for row in observations)
    assert opportunities[0].first_detected_at < opportunities[0].last_detected_at


def test_a_never_positive_row_is_a_census_observation_without_an_opportunity(store):
    summary = record.record_scan(
        [scan_row(raw_edge="-0.0500", fair_probability="0.4000", ask="0.4500")]
    )

    assert summary.recorded == 1 and summary.opportunities_created == 0
    with db.session_scope() as session:
        observation = session.scalars(select(ObservationRow)).one()
        assert observation.opportunity_id is None
        assert observation.market_id
        assert session.scalar(select(func.count()).select_from(OpportunityRow)) == 0


def test_an_invalid_reference_never_creates_an_opportunity(store):
    # Bug hunt H6: a one-sided Pinnacle pair leaves the fair at a placeholder 0.5, which
    # looks like a 20c edge against a 0.30 ask. It is a census observation, not an opportunity.
    summary = record.record_scan(
        [scan_row(raw_edge="0.2000", fair_probability="0.5000", ask="0.3000", fair_valid=False)]
    )

    assert summary.recorded == 1 and summary.opportunities_created == 0
    with db.session_scope() as session:
        assert session.scalar(select(func.count()).select_from(OpportunityRow)) == 0


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"home_team": None}, "MISSING_PARTICIPANTS"),
        ({"kalshi_ticker": None}, "MISSING_VENUE_TICKER"),
        ({"scheduled_start": "2026-10-01T23:05:00"}, "MISSING_OR_NAIVE_SCHEDULED_START"),
        ({"side": "MIDFIELD"}, "UNKNOWN_SELECTION"),
        ({"ask": None}, "NO_EXECUTABLE_PRICE"),
        ({"market_type": "MYSTERY"}, "UNKNOWN_MARKET_TYPE"),
        # a present but naive receipt time must fail closed, not silently become "now"
        ({"received_at": "2026-09-18T12:00:00"}, "MISSING_OR_NAIVE_RECEIVED_AT"),
    ],
)
def test_unidentifiable_rows_fail_closed(store, overrides, reason):
    summary = record.record_scan([scan_row(**overrides)])

    assert summary.rejected == 1
    assert summary.rejections[0]["reason"] == reason
    with db.session_scope() as session:
        assert session.scalar(select(func.count()).select_from(ObservationRow)) == 0
        assert session.scalar(select(func.count()).select_from(OpportunityRow)) == 0


def test_probability_edge_is_normalised_and_price_is_the_implied_probability(store):
    record.record_scan([scan_row(ask="0.4400", fair_probability="0.4735")])

    with db.session_scope() as session:
        observation = session.scalars(select(ObservationRow)).one()
    assert observation.market_price == Decimal("0.4400")
    assert observation.market_implied_probability == observation.market_price
    assert observation.probability_edge == Decimal("0.0335")
    assert observation.expected_return == Decimal("-0.0050")


def test_naive_timestamps_are_refused_at_the_service_boundary(store):
    record.record_scan([scan_row()])
    with pytest.raises(ValueError):
        # deliberately naive: the service must refuse it rather than assume a timezone
        record.expire_silent_opportunities(datetime(2026, 9, 18, 12, 0, 0), 60)  # noqa: DTZ001


def test_demo_trades_are_explicit_and_settle_with_exact_arithmetic(store):
    record.record_scan([scan_row()])
    with db.session_scope() as session:
        opportunity = session.scalars(select(OpportunityRow)).one()
        assert session.scalar(select(func.count()).select_from(OpportunityRow)) == 1
        from nfr.persistence.models import DemoTradeRow

        assert session.scalar(select(func.count()).select_from(DemoTradeRow)) == 0

    trade = trading.open_demo_trade(
        opportunity.opportunity_id,
        stake=Decimal("100.00"),
        strategy_id="unit-test",
        strategy_version="v1",
    )
    assert trade.quantity == Decimal("200.000000000000000000000000000")
    assert trade.entry_fair_probability == Decimal("0.5600")
    assert trade.entry_probability_edge == Decimal("0.0600")
    assert trade.entry_expected_return == Decimal("-0.0050")

    settled = trading.settle_demo_trade(trade.demo_trade_id, result="won")
    fee = Decimal("0.0200") * Decimal(200)
    assert settled.payout == Decimal(200)
    assert settled.gross_pnl == Decimal(100)
    assert settled.net_pnl == Decimal(100) - fee
    assert settled.return_fraction == settled.net_pnl / Decimal(100)
    assert settled.status == "won"
    assert settled.is_simulated is True

    for result, expected in (("lost", Decimal(-100) - fee), ("push", -fee), ("void", -fee)):
        row = scan_row(
            len(result),
            side="AWAY",
            ask="0.5000",
            raw_edge="0.0600",
        )
        record.record_scan([row])
        opened = trading.open_demo_trade(
            opportunity_id_for(row["kalshi_ticker"]),
            stake=Decimal("100.00"),
            strategy_id="unit-test",
            strategy_version="v1",
        )
        closed = trading.settle_demo_trade(opened.demo_trade_id, result=result)
        assert closed.net_pnl == expected


def test_close_uses_an_explicit_exit_price(store):
    record.record_scan([scan_row()])
    with db.session_scope() as session:
        opportunity = session.scalars(select(OpportunityRow)).one()
    trade = trading.open_demo_trade(
        opportunity.opportunity_id,
        stake=Decimal("50.00"),
        strategy_id="unit-test",
        strategy_version="v1",
    )
    closed = trading.close_demo_trade(trade.demo_trade_id, exit_price=Decimal("0.6000"))

    assert closed.status == "closed"
    assert closed.settlement_price == Decimal("0.6000")
    assert closed.gross_pnl == Decimal(100) * Decimal("0.6000") - Decimal("50.00")


def test_performance_summary_and_series_are_derived_from_settled_trades(store):
    record.record_scan(
        [
            scan_row(0),
            scan_row(1),
            scan_row(2),
        ]
    )
    with db.session_scope() as session:
        opportunities = session.scalars(select(OpportunityRow)).all()
    ids = [row.opportunity_id for row in opportunities]
    first = trading.open_demo_trade(
        ids[0], stake=Decimal(100), strategy_id="unit-test", strategy_version="v1"
    )
    second = trading.open_demo_trade(
        ids[1], stake=Decimal(100), strategy_id="unit-test", strategy_version="v1"
    )
    trading.open_demo_trade(  # stays open and must not appear in realized numbers
        ids[2], stake=Decimal(100), strategy_id="unit-test", strategy_version="v1"
    )
    trading.settle_demo_trade(
        first.demo_trade_id, result="won", closed_at=datetime(2026, 9, 19, tzinfo=UTC)
    )
    trading.settle_demo_trade(
        second.demo_trade_id, result="lost", closed_at=datetime(2026, 9, 20, tzinfo=UTC)
    )

    summary = performance.summary(environment="live")
    fee = Decimal("0.0200") * Decimal(200)
    assert summary["total_trades"] == 3
    assert summary["open_trades"] == 1
    assert summary["closed_trades"] == 2
    assert summary["wins"] == 1 and summary["losses"] == 1
    assert Decimal(summary["total_staked"]) == Decimal(200)
    assert Decimal(summary["realized_net_pnl"]) == Decimal(100) - fee - Decimal(100) - fee

    points = performance.series(environment="live")
    assert [point["bucket_start"] for point in points] == sorted(
        point["bucket_start"] for point in points
    )
    assert Decimal(points[-1]["cumulative_realized_net_pnl"]) == Decimal(
        summary["realized_net_pnl"]
    )
    assert points[-1]["trades_closed"] == 1


def test_synthetic_rows_are_separable_from_live_research(store):
    record.record_scan([scan_row(data_environment="synthetic")])
    record.record_scan([scan_row(1)])

    assert performance.summary(environment="live")["total_trades"] == 0
    with db.session_scope() as session:
        environments = {
            row.data_environment for row in session.scalars(select(ObservationRow)).all()
        }
    assert environments == {"live", "synthetic"}


def test_expire_silent_opportunities_transitions_without_deleting(store):
    # Keep the event unstarted relative to the real ingestion clock. Using a fixed 2026 date
    # made this test fail once wall-clock time passed the event.
    record.record_scan(
        [
            scan_row(
                received_at="2026-09-18T12:00:00+00:00",
                scheduled_start="2099-10-01T23:05:00+00:00",
            )
        ]
    )
    changed = record.expire_silent_opportunities(
        datetime(2026, 9, 18, 12, 30, tzinfo=UTC), max_silence_seconds=600
    )

    assert changed == 1
    with db.session_scope() as session:
        opportunity = session.scalars(select(OpportunityRow)).one()
        assert opportunity.current_status == "expired"
        assert session.scalar(select(func.count()).select_from(ObservationRow)) == 1


def test_an_event_that_already_started_is_marked_event_started(store):
    past = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    record.record_scan([scan_row(scheduled_start=past)])

    with db.session_scope() as session:
        assert session.scalars(select(OpportunityRow)).one().current_status == "event_started"


def test_sweep_moves_a_recently_observed_active_opportunity_once_its_event_starts(store):
    start = datetime.now(UTC) + timedelta(minutes=5)
    record.record_scan([scan_row(scheduled_start=start.isoformat())])
    with db.session_scope() as session:
        assert session.scalars(select(OpportunityRow)).one().current_status == "active"

    # observed moments ago, so not silent, but the event has started
    changed = record.expire_silent_opportunities(
        start + timedelta(minutes=1), max_silence_seconds=3600
    )
    assert changed == 1
    with db.session_scope() as session:
        assert session.scalars(select(OpportunityRow)).one().current_status == "event_started"


def test_day_buckets_are_eastern_calendar_days():
    # Bug hunt M9: a 9 pm ET settlement (02:00 UTC next day) belongs to that ET day, and the
    # bucket starts at Eastern midnight so the dashboard's ET label names the right day.
    from nfr.services.performance import _bucket_end, _bucket_start

    start = _bucket_start(datetime(2026, 11, 17, 2, 0, tzinfo=UTC), "day")
    assert start == datetime(2026, 11, 16, 5, 0, tzinfo=UTC)
    assert _bucket_end(start, "day") == datetime(2026, 11, 17, 5, 0, tzinfo=UTC)
    # daylight saving ends 2026-11-01: that ET day is 25 hours long
    fall = _bucket_start(datetime(2026, 11, 1, 12, 0, tzinfo=UTC), "day")
    assert fall == datetime(2026, 11, 1, 4, 0, tzinfo=UTC)
    assert _bucket_end(fall, "day") == datetime(2026, 11, 2, 5, 0, tzinfo=UTC)
