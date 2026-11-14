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
        "net_edge": "0.0350",
        "required_threshold": "0.005",
        "settlement_supported": True,
        "decision": "DIAGNOSTIC_ONLY",
    }
    values.update(overrides)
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
        ({"net_edge": "0"}, "does not clear"),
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
