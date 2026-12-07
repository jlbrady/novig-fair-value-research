"""Focused isolated tests for the official paper strategy; no network or live outcome."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from nfr.paper_demo import (
    PAPER_EXECUTION_ASSUMPTION,
    PAPER_STRATEGY_ID,
    PAPER_STRATEGY_VERSION,
    assess_row,
    process_scan_rows,
    settle_open_paper_trades,
)
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow
from tests.test_services import scan_row

NOW = datetime(2026, 9, 18, 12, 5, tzinfo=UTC)


@pytest.fixture
def paper_store(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'paper.db'}")
    db.init_db()
    return tmp_path


def qualifying_row(**overrides):
    values = {
        "received_at": "2026-09-18T12:00:00+00:00",
        "latest_quote_received_at": "2026-09-18T11:59:55+00:00",
        "scored_after_receipt": True,
        "fair_valid": True,
        "source_age_seconds": "5",
        "fair_probability": "0.5600",
        "fee_per_contract": "0.0200",
        "allowance": "0.005",
        "raw_edge": "0.0600",
        "net_edge": "0.0400",
        "required_threshold": "0",
        "scoring_version": "v3-robust-devig",
        "settlement_supported": True,
        "decision": "DIAGNOSTIC_ONLY",
    }
    values.update(overrides)
    values.setdefault("robust_fair_probability", values.get("fair_probability", "0.5600"))
    return scan_row(**values)


def test_paper_strategy_uses_fixed_stake_and_an_assumed_taker_fill(paper_store):
    result = process_scan_rows([qualifying_row()], now=NOW)

    assert result["opened"] == 1 and result["rejected"] == 0
    with db.session_scope() as session:
        trade = session.scalars(select(DemoTradeRow)).one()
        assert trade.strategy_id == PAPER_STRATEGY_ID
        assert trade.strategy_version == PAPER_STRATEGY_VERSION
        assert trade.stake == Decimal("10.00")
        assert trade.quantity == Decimal(20)
        assert trade.entry_price == Decimal("0.5000")
        assert trade.entry_fees_total == Decimal("0.4000")
        assert trade.execution_assumption == PAPER_EXECUTION_ASSUMPTION
        assert trade.entry_source == "owls_insight"
        assert trade.entry_observed_at == datetime(2026, 9, 18, 11, 59, 55, tzinfo=UTC)
        assert trade.entry_quote_age_seconds == Decimal(5)
        assert trade.settlement_status == "pending"
        assert trade.paper_key
        assert trade.is_simulated is True


def test_repeated_scans_and_restart_do_not_duplicate_a_paper_entry(paper_store):
    first = process_scan_rows([qualifying_row()], now=NOW)
    second = process_scan_rows([qualifying_row()], now=NOW + timedelta(minutes=5))

    # Simulate a restarted process reopening the same durable database.
    db.init_db()
    third = process_scan_rows([qualifying_row()], now=NOW + timedelta(minutes=10))

    assert first["opened"] == 1
    assert second["duplicates"] == 1 and second["opened"] == 0
    assert third["duplicates"] == 1 and third["opened"] == 0
    with db.session_scope() as session:
        assert len(session.scalars(select(DemoTradeRow)).all()) == 1


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"fair_valid": False}, "source reference is not valid"),
        ({"scored_after_receipt": False}, "not scored after receipt"),
        ({"source_age_seconds": "121"}, "exceeds 120"),
        ({"ask": None}, "no executable ask"),
        ({"ask_size_contracts": "19"}, "does not cover"),
        ({"fee_per_contract": None}, "fee evidence"),
        ({"fair_probability": "0.5200"}, "not above zero"),
        ({"scoring_version": None}, "scored under v1"),
        ({"is_live": True}, "in-play"),
        ({"scheduled_start": "2026-09-18T11:00:00+00:00"}, "not in the future"),
        ({"data_environment": "synthetic"}, "synthetic"),
        ({"settlement_supported": False}, "settlement unsupported"),
    ],
)
def test_stale_unavailable_or_incomplete_rows_never_open(paper_store, overrides, reason):
    outcome = assess_row(qualifying_row(**overrides), now=NOW)

    assert outcome.qualified is False
    assert reason in outcome.reason
    result = process_scan_rows([qualifying_row(**overrides)], now=NOW)
    assert result["opened"] == 0
    with db.session_scope() as session:
        assert session.scalars(select(DemoTradeRow)).all() == []


class FinalizedClient:
    def __init__(self, result="yes", status="finalized"):
        self.result = result
        self.status = status
        self.calls = []

    async def market(self, ticker):
        self.calls.append(ticker)
        return {
            "market": {
                "ticker": ticker,
                "status": self.status,
                "result": self.result,
                "settlement_ts": "2026-10-02T02:00:00Z",
            }
        }


@pytest.mark.asyncio
async def test_finalized_kalshi_result_settles_the_selected_contract(paper_store):
    process_scan_rows([qualifying_row()], now=NOW)
    client = FinalizedClient(result="yes")

    result = await settle_open_paper_trades(
        client,
        now=datetime(2026, 10, 2, 3, tzinfo=UTC),
    )

    assert result["settled"] == 1 and result["errors"] == 0
    with db.session_scope() as session:
        trade = session.scalars(select(DemoTradeRow)).one()
        assert trade.status == "won"
        assert trade.settlement_status == "resolved"
        assert trade.settlement_source == "kalshi_market_result"
        assert trade.settlement_price == Decimal(1)
        assert trade.net_pnl == Decimal("9.6")
        assert trade.return_fraction == Decimal("0.96")


@pytest.mark.asyncio
async def test_closed_market_without_result_stays_unresolved_and_never_invents_pnl(paper_store):
    process_scan_rows([qualifying_row()], now=NOW)
    client = FinalizedClient(result="", status="closed")

    result = await settle_open_paper_trades(
        client,
        now=datetime(2026, 10, 4, 3, tzinfo=UTC),
    )

    assert result["unresolved"] == 1
    with db.session_scope() as session:
        trade = session.scalars(select(DemoTradeRow)).one()
        assert trade.status == "open"
        assert trade.settlement_status == "unresolved"
        assert trade.net_pnl is None
        assert "without an authoritative" in trade.settlement_note


@pytest.mark.asyncio
async def test_active_market_remains_pending(paper_store):
    process_scan_rows([qualifying_row()], now=NOW)
    client = FinalizedClient(result="", status="active")

    result = await settle_open_paper_trades(
        client,
        now=datetime(2026, 10, 4, 3, tzinfo=UTC),
    )

    assert result["pending"] == 1
    with db.session_scope() as session:
        trade = session.scalars(select(DemoTradeRow)).one()
        assert trade.status == "open"
        assert trade.settlement_status == "pending"
        assert trade.net_pnl is None


def _totals_line(strike, ticker_suffix):
    return qualifying_row(
        market_type="TOTAL",
        strike=strike,
        side="OVER",
        yes_side="OVER",
        kalshi_ticker=f"KXMLBTOTAL-26OCT01HOM0AWY0-{ticker_suffix}",
    )


def test_a_start_time_change_does_not_reopen_the_same_game(paper_store):
    # Bug hunt H5: a provider start-time correction mints a new event identity; the cap must
    # still see the open position through the venue game ticker.
    first = process_scan_rows([qualifying_row()], now=NOW)
    moved = _totals_line("8.5", "8") | {
        "scheduled_start": "2026-10-01T23:15:00+00:00",
        "kalshi_ticker": "KXMLBTOTAL-26OCT012305HOM0AWY0-8",
    }
    second = process_scan_rows([moved], now=NOW + timedelta(minutes=1))

    assert first["opened"] == 1 and second["opened"] == 0
    assert second["decisions"][0]["reason"].startswith("correlated exposure")


def test_correlated_lines_on_one_event_open_a_single_position(paper_store):
    # Production saw four fee-clearing alternate totals on one game at once. They are one
    # correlated bet: only the first may open, the rest are rejected with an explicit reason.
    rows = [qualifying_row(), _totals_line("8.5", "8"), _totals_line("9.5", "9")]

    result = process_scan_rows(rows, now=NOW)

    assert result["opened"] == 1
    rejected = [d for d in result["decisions"] if d["outcome"] == "rejected"]
    assert len(rejected) == 2
    assert all(d["reason"].startswith("correlated exposure") for d in rejected)
    with db.session_scope() as session:
        assert len(session.scalars(select(DemoTradeRow)).all()) == 1


def test_held_position_is_a_duplicate_not_a_correlated_rejection(paper_store):
    process_scan_rows([qualifying_row()], now=NOW)

    again = process_scan_rows(
        [qualifying_row(), _totals_line("8.5", "8")], now=NOW + timedelta(minutes=1)
    )

    outcomes = [d["outcome"] for d in again["decisions"]]
    assert outcomes == ["duplicate", "rejected"]


def test_separate_events_are_not_limited_by_the_event_cap(paper_store):
    result = process_scan_rows([qualifying_row(), qualifying_row(index=1)], now=NOW)

    assert result["opened"] == 2


def test_event_cap_reason_is_reported_by_assess_row():
    decision = assess_row(qualifying_row(), now=NOW, event_open_positions=1)

    assert decision.qualified is False
    assert "correlated exposure" in decision.reason


def test_best_line_on_an_event_wins_the_single_slot(paper_store):
    # The lower-EV moneyline is listed first; the higher-EV total must take the event slot.
    weaker = qualifying_row(fair_probability="0.5300", line_source="main")
    stronger = qualifying_row(
        market_type="TOTAL",
        strike="8.5",
        side="OVER",
        yes_side="OVER",
        kalshi_ticker="KXMLBTOTAL-26OCT01HOM0AWY0-8",
        fair_probability="0.5600",
        line_source="alternate",
    )

    result = process_scan_rows([weaker, stronger], now=NOW)

    assert [d["outcome"] for d in result["decisions"]] == ["rejected", "opened"]
    with db.session_scope() as session:
        trade = session.scalars(select(DemoTradeRow)).one()
        assert trade.entry_line_source == "alternate"
        assert trade.entry_observation_id
        # strict expected profit per contract: 0.56 - 0.50 - 0.02
        assert trade.entry_expected_return == Decimal("0.04")


def test_the_minimum_edge_is_half_a_cent_per_contract_after_the_fee():
    # Owner, 2026-12-07 (2.6.0): at least 0.5c (was any amount above zero). The census
    # allowance diagnostic plays no part.
    def row(fair):
        return qualifying_row(
            fair_probability=fair, net_edge="-0.04", allowance_adjusted_edge="-0.04"
        )

    tiny = assess_row(row("0.5201"), now=NOW)  # 0.5201 - 0.50 - 0.02 = 0.0001
    assert tiny.qualified is False and "below the 0.5c minimum" in tiny.reason
    assert assess_row(row("0.5249"), now=NOW).qualified is False  # 0.49c
    assert assess_row(row("0.5250"), now=NOW).qualified is True  # exactly 0.5c


def test_adverse_drift_haircut_when_configured_rejects_smaller_edges(monkeypatch):
    # 0.5240 - 0.50 - 0.02 = +0.004 qualifies with no haircut but not with a 0.5c haircut.
    from nfr import paper_demo

    monkeypatch.setattr(paper_demo, "PAPER_MIN_NET_EDGE", Decimal(0))
    assert assess_row(qualifying_row(fair_probability="0.5240"), now=NOW).qualified is True
    monkeypatch.setattr(paper_demo, "PAPER_ADVERSE_DRIFT", Decimal("0.005"))
    decision = assess_row(qualifying_row(fair_probability="0.5240"), now=NOW)

    assert decision.qualified is False
    assert "adverse-drift haircut is not above zero" in decision.reason


def test_performance_splits_line_sources_and_separates_expected_from_realized(paper_store):
    from nfr.services import performance

    process_scan_rows(
        [
            qualifying_row(line_source="main"),
            qualifying_row(index=1, line_source="alternate"),
        ],
        now=NOW,
    )

    summary = performance.summary(strategy_id=PAPER_STRATEGY_ID)

    assert [row["entry_audit"] for row in summary["breakdown_by_entry_audit"]] == ["clean"]
    assert [
        (row["strategy_version"], row["total_trades"])
        for row in summary["breakdown_by_strategy_version"]
    ] == [(PAPER_STRATEGY_VERSION, 2)]
    assert {row["line_source"] for row in summary["breakdown_by_line_source"]} == {
        "main",
        "alternate",
    }
    assert Decimal(summary["open_staked"]) == Decimal("20.00")
    # 2 trades x 20 contracts x 0.04 expected profit; realized stays zero until settlement.
    assert Decimal(summary["open_expected_net_pnl"]) == Decimal("1.6")
    assert Decimal(summary["realized_net_pnl"]) == 0


def test_existing_store_gains_trade_provenance_columns_on_restart(tmp_path, monkeypatch):
    from sqlalchemy import create_engine, inspect, text

    url = f"sqlite:///{tmp_path / 'old.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    db.init_db()
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE demo_trades DROP COLUMN entry_line_source"))
        connection.execute(text("ALTER TABLE demo_trades DROP COLUMN entry_observation_id"))

    db.init_db()
    db.init_db()  # idempotent

    columns = {column["name"] for column in inspect(create_engine(url)).get_columns("demo_trades")}
    assert {"entry_line_source", "entry_observation_id"} <= columns


@pytest.mark.asyncio
async def test_settlement_reads_rotate_so_no_open_position_starves(paper_store, tmp_path):
    # Three started positions, two reads per cycle, every game still in progress. Before the
    # fix the first two tickers were re-read forever and the third was never polled.
    process_scan_rows([qualifying_row(index=i) for i in range(3)], now=NOW)
    client = FinalizedClient(result="", status="active")
    cursor = tmp_path / "settlement-cursor.json"
    later = datetime(2026, 10, 10, tzinfo=UTC)

    first = await settle_open_paper_trades(client, now=later, max_markets=2, cursor_path=cursor)
    polled_first = list(client.calls)
    await settle_open_paper_trades(client, now=later, max_markets=2, cursor_path=cursor)

    assert first["pending"] == 2
    assert len(set(client.calls)) == 3
    # Earliest start is read first.
    assert polled_first[0].startswith("KXMLBGAME-26OCT01")


class ScalarClient(FinalizedClient):
    def __init__(self, value):
        super().__init__(result="scalar", status="finalized")
        self.value = value

    async def market(self, ticker):
        payload = await super().market(ticker)
        payload["market"]["settlement_value"] = self.value
        return payload


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "side, expected_price",
    [("HOME", Decimal("0.82")), ("AWAY", Decimal("0.18"))],
)
async def test_scalar_settlement_pays_the_recorded_fraction(paper_store, side, expected_price):
    # Real Kalshi history: a WTA retirement settled KXWTAMATCH-26JUL14PUTJEA-PUT at 0.82.
    process_scan_rows([qualifying_row(side=side)], now=NOW)

    result = await settle_open_paper_trades(
        ScalarClient("0.8200"), now=datetime(2026, 10, 2, 3, tzinfo=UTC)
    )

    assert result["settled"] == 1
    with db.session_scope() as session:
        trade = session.scalars(select(DemoTradeRow)).one()
        assert trade.status == "closed"
        assert trade.settlement_status == "resolved"
        assert trade.settlement_price == expected_price
        # 20 contracts x price - $10 stake - 20 x $0.02 fee
        assert trade.net_pnl == Decimal(20) * expected_price - Decimal("10.4")
        assert "scalar" in trade.settlement_note


@pytest.mark.asyncio
async def test_out_of_range_scalar_value_is_never_guessed(paper_store):
    process_scan_rows([qualifying_row()], now=NOW)

    result = await settle_open_paper_trades(
        ScalarClient("82"), now=datetime(2026, 10, 2, 3, tzinfo=UTC)
    )

    assert result["settled"] == 0
    with db.session_scope() as session:
        trade = session.scalars(select(DemoTradeRow)).one()
        assert trade.status == "open" and trade.net_pnl is None


def test_an_unresolved_position_does_not_hold_the_open_cap(paper_store, monkeypatch):
    # Bug hunt M3: a market that closes without a result is marked unresolved after 48 h and
    # stays "open"; it must not block new entries once enough of them accumulate.
    import asyncio

    import nfr.paper_demo as paper

    monkeypatch.setattr(paper, "PAPER_MAX_OPEN", 1)
    assert process_scan_rows([qualifying_row()], now=NOW)["opened"] == 1
    settled = asyncio.run(
        settle_open_paper_trades(
            FinalizedClient(result="", status="closed"), now=datetime(2026, 10, 4, 3, tzinfo=UTC)
        )
    )
    assert settled["unresolved"] == 1
    later = qualifying_row(
        index=10,
        received_at="2026-10-05T11:59:59+00:00",
        latest_quote_received_at="2026-10-05T11:59:55+00:00",
        scheduled_start="2026-10-20T23:05:00+00:00",
        kalshi_ticker="KXMLBGAME-26OCT202305HOMXAWYX-HOM",
        kalshi_event_ticker="KXMLBGAME-26OCT202305HOMXAWYX",
    )
    assert process_scan_rows([later], now=datetime(2026, 10, 5, 12, tzinfo=UTC))["opened"] == 1
