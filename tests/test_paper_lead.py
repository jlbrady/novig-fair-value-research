"""Research strategy ssd-paper-lead (owner, 2026-12-07): best-venue entries only when Pinnacle
moved toward the side while the book stayed put. Paper only; never mirrored by real money."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from nfr import paper_best
from nfr.paper_best import BEST_STRATEGY_ID, process_best
from nfr.paper_lead import LEAD, LEAD_STRATEGY_ID
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow
from nfr.services.record import record_scan
from tests.venues.test_best_venue import venue, venue_fees

THEN = "2026-09-18T11:55:00+00:00"  # 5 min before the scan
SCAN = "2026-09-18T12:00:00+00:00"
NOW = datetime(2026, 9, 18, 12, 0, 30, tzinfo=UTC)


@pytest.fixture
def store(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'lead.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    db.init_db(url)
    return url


def quote(ask, fair, at):
    return venue(
        "novig",
        ask,
        robust_fair_probability=fair,
        received_at=at,
        latest_quote_received_at=at,
        ingested_at=at,
    )


def scan(rows, store, variant=LEAD):
    summary = record_scan(rows).model_dump(mode="json")
    return process_best(
        rows,
        summary["outcomes"],
        now=NOW,
        database_url=store,
        fees_by_venue=venue_fees(),
        variant=variant,
    )


def trades(store, strategy_id=LEAD_STRATEGY_ID):
    with db.session_scope(store) as session:
        return list(
            session.scalars(select(DemoTradeRow).where(DemoTradeRow.strategy_id == strategy_id))
        )


def test_opens_when_pinnacle_moved_toward_the_side_and_the_book_stayed(store):
    record_scan([quote("0.5000", "0.5400", THEN)])
    result = scan([quote("0.5000", "0.5600", SCAN)], store)
    assert result["strategy_id"] == LEAD_STRATEGY_ID and result["opened"] == 1
    [trade] = trades(store)
    gate = trade.venue_ref["gate"]
    assert gate["fair_move"] == "0.0200" and gate["book_move"] == "0.0000"
    assert gate["reference_at"].startswith("2026-09-18T11:55")


def test_refuses_when_the_book_moved_first(store):
    record_scan([quote("0.5300", "0.5600", THEN)])
    result = scan([quote("0.5000", "0.5600", SCAN)], store)
    assert result["opened"] == 0 and trades(store) == []
    assert "book moved first" in result["decisions"][0]["reason"]


def test_refuses_a_pinnacle_move_under_half_a_cent(store):
    record_scan([quote("0.5000", "0.5580", THEN)])
    result = scan([quote("0.5000", "0.5600", SCAN)], store)
    assert result["opened"] == 0
    assert "the gap did not open on a Pinnacle move" in result["decisions"][0]["reason"]


def test_refuses_without_an_earlier_quote(store):
    result = scan([quote("0.5000", "0.5600", SCAN)], store)
    assert result["opened"] == 0
    assert "3-15 min earlier" in result["decisions"][0]["reason"]


def test_runs_alongside_best_venue_with_its_own_positions(store):
    record_scan([quote("0.5300", "0.5600", THEN)])  # book-led: best-venue takes it, lead not
    rows = [quote("0.5000", "0.5600", SCAN)]
    summary = record_scan(rows).model_dump(mode="json")
    best = process_best(
        rows, summary["outcomes"], now=NOW, database_url=store, fees_by_venue=venue_fees()
    )
    lead = process_best(
        rows,
        summary["outcomes"],
        now=NOW,
        database_url=store,
        fees_by_venue=venue_fees(),
        variant=LEAD,
    )
    assert best["opened"] == 1 and lead["opened"] == 0
    assert len(trades(store, BEST_STRATEGY_ID)) == 1 and trades(store) == []


def test_novig_and_prophetx_positions_settle_with_best_venue():
    assert LEAD_STRATEGY_ID in paper_best.FAMILY_STRATEGY_IDS


def test_real_money_copies_only_best_venue():
    from nfr.live import multi_venue

    assert multi_venue.BEST_STRATEGY_ID == BEST_STRATEGY_ID != LEAD_STRATEGY_ID


def test_the_mirror_setting_can_never_select_the_research_strategy():
    from nfr.safety import LIVE_MIRROR_VARIABLE, live_mirror_strategy

    assert live_mirror_strategy({LIVE_MIRROR_VARIABLE: LEAD_STRATEGY_ID}) != LEAD_STRATEGY_ID
