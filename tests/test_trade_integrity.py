"""Paper-trade integrity flags (owner, 2026-12-08): invalid trades are flagged, never deleted,
and count in no view."""

from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from nfr.paper_best import process_best
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow, EventRow, MarketRow
from nfr.services import trade_integrity
from nfr.services.closing_line import trade_report
from nfr.services.performance import summary as performance_summary
from nfr.services.record import record_scan
from tests.test_paper_research import NOW, SCAN, quote
from tests.venues.test_best_venue import venue_fees


@pytest.fixture
def store(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'integrity.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    db.init_db(url)
    rows = [quote("0.5000", "0.5600", SCAN, league="MLB")]
    outcomes = record_scan(rows).model_dump(mode="json")["outcomes"]
    opened = process_best(rows, outcomes, now=NOW, database_url=url, fees_by_venue=venue_fees())
    assert opened["opened"] == 1
    return url


def mutate(url, change):
    with db.session_scope(url) as session:
        trade = session.scalars(select(DemoTradeRow)).one()
        change(
            trade, session.get(MarketRow, trade.market_id), session.get(EventRow, trade.event_id)
        )


def wrong_league(trade, market, event):
    trade.venue_ref = {**(trade.venue_ref or {}), "game_keys": ["KXNBA:26SEP18WASNYK"]}


def after_start(trade, market, event):
    trade.entry_observed_at = event.scheduled_start


def stale_quote(trade, market, event):
    trade.entry_quote_age_seconds = Decimal("120.5")


def implausible(trade, market, event):
    trade.entry_fair_probability, trade.entry_price = Decimal("0.50"), Decimal("0.30")


def bad_settlement(trade, market, event):
    trade.status, trade.settlement_price = "won", Decimal(0)
    trade.payout, trade.net_pnl = Decimal(0), Decimal(-10)


def kalshi_ticker_of_another_league(trade, market, event):
    trade.venue = "kalshi"
    market.venue_ticker = "KXNBASPREAD-26SEP18WASNYK-WAS11"


@pytest.mark.parametrize(
    ("change", "flag"),
    [
        (wrong_league, "wrong_game_mapping"),
        (kalshi_ticker_of_another_league, "wrong_game_mapping"),
        (after_start, "entered_after_start"),
        (stale_quote, "stale_reference_quote"),
        (implausible, "implausible_entry_price"),
        (bad_settlement, "settlement_inconsistent"),
    ],
)
def test_each_check_flags_its_case_and_the_trade_leaves_every_view(store, change, flag):
    assert trade_integrity.audit(database_url=store)["flagged"] == 0  # the real entry is valid
    mutate(store, change)
    dry = trade_integrity.audit(database_url=store)
    assert dry["by_flag"] == {flag: 1} and not dry["applied"]
    with db.session_scope(store) as session:  # a dry run writes nothing
        assert session.scalars(select(DemoTradeRow)).one().entry_audit is None

    assert trade_integrity.audit(apply=True, database_url=store)["flagged"] == 1
    with db.session_scope(store) as session:  # flagged, never deleted
        assert session.scalars(select(DemoTradeRow)).one().entry_audit == flag
    report = trade_report(environment="all", venue="all", now=NOW + timedelta(days=30))
    assert report["items"] == [] and report["summary"]["candidates"] == 0
    assert report["flagged_summary"]["candidates"] == 1
    assert report["by_entry_audit"][flag]["candidates"] == 1
    assert performance_summary(environment="all", venue="all")["total_trades"] == 0
    assert trade_integrity.audit(database_url=store)["checked"] == 0  # flags are kept as they are
