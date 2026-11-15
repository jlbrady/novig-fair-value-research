"""Prospective maker paper strategy ``ssd-paper-maker``: frozen maker-sim-v0 semantics."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from nfr.paper_demo import PAPER_STRATEGY_ID, settle_open_paper_trades
from nfr.paper_maker import (
    MAKER_STRATEGY_ID,
    choose_bid,
    fill_evidence,
    order_fee_per_contract,
    process_maker_cycle,
    side_snapshot,
)
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow, PaperOrderRow
from nfr.services import record
from tests.test_paper_demo import NOW, FinalizedClient, qualifying_row


@pytest.fixture(autouse=True)
def active_strategy(monkeypatch):
    """The 1.0.0 lifecycle tests run with the (now retired) strategy switched back on."""
    monkeypatch.setattr("nfr.paper_maker.MAKER_ACTIVE", True)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'maker.db'}")
    db.init_db()
    return tmp_path


def row_at(moment, **overrides):
    return qualifying_row(
        received_at=moment.isoformat(),
        latest_quote_received_at=(moment - timedelta(seconds=5)).isoformat(),
        **overrides,
    )


def market(row, *, volume="100", last="0.5000", yes_ask="0.5000", no_ask="0.5200"):
    return {
        "ticker": row["kalshi_ticker"],
        "yes_bid_dollars": "0.4800",
        "yes_ask_dollars": yes_ask,
        "no_bid_dollars": "0.5000",
        "no_ask_dollars": no_ask,
        "yes_ask_size_fp": "500",
        "yes_bid_size_fp": "300",
        "last_price_dollars": last,
        "volume_fp": volume,
    }


def cycle(rows, markets, now):
    summary = record.record_scan(rows).model_dump(mode="json")
    return process_maker_cycle(rows, markets, scan_summary=summary, now=now)


def orders():
    with db.session_scope() as session:
        return [
            {
                "status": o.status,
                "price": o.price,
                "reason": o.close_reason,
                "trade": o.demo_trade_id,
            }
            for o in session.scalars(select(PaperOrderRow)).all()
        ]


# --- pure rules --------------------------------------------------------------------------


def test_fee_and_bid_match_the_offline_simulation_across_a_price_grid():
    from research import maker_simulation as sim

    for cents in range(1, 100):
        price = D(cents) / 100
        assert order_fee_per_contract(price) == sim.order_fee_per_contract(
            price, sim.MAKER_COEFFICIENT
        )
    for fair in ("0.12", "0.37", "0.5", "0.74", "0.93"):
        for ask in ("0.10", "0.36", "0.52", "0.80", "0.95"):
            assert choose_bid(D(fair), D(ask)) == sim.choose_bid(D(fair), D(ask), sim.MARGINS[1])


def test_no_side_snapshot_uses_no_ask_yes_bid_size_and_inverted_last():
    snap = side_snapshot(
        {
            "no_ask_dollars": "0.47",
            "yes_bid_size_fp": "30",
            "last_price_dollars": "0.55",
            "volume_fp": "9",
        },
        "no",
    )
    assert snap == {"volume": D(9), "last": D("0.45"), "ask": D("0.47"), "ask_size": D(30)}
    assert side_snapshot({"last_price_dollars": "0", "volume_fp": "0"}, "yes")["last"] is None


def test_fill_needs_new_volume_with_a_print_below_or_an_ask_through_the_bid():
    snap = {"volume": D(110), "last": D("0.48"), "ask": D("0.52"), "ask_size": None}
    assert fill_evidence(D("0.49"), D(100), snap) == "print_below_bid"
    assert fill_evidence(D("0.48"), D(100), snap) is None  # print AT the bid: queue unknown
    assert fill_evidence(D("0.49"), D(110), snap) is None  # no new volume
    assert fill_evidence(D("0.53"), D(110), snap) == "ask_through_bid"


# --- lifecycle through the store --------------------------------------------------------


def test_order_is_placed_below_the_ask_then_filled_into_a_maker_paper_trade(store):
    first = row_at(NOW)
    placed = cycle([first], [market(first)], NOW)
    assert placed["placed"] == 1 and placed["resting"] == 1
    [order] = orders()
    # fair 0.56, ask 0.50: highest cent below the ask with 0.56 - b - fee > 0.005
    assert order["price"] == D("0.49") and order["status"] == "resting"

    later = NOW + timedelta(seconds=60)
    second = row_at(later)
    filled = cycle([second], [market(second, volume="130", last="0.4700")], later)

    assert filled["filled"] == 1
    [order] = orders()
    assert order["status"] == "filled" and order["trade"]
    with db.session_scope() as session:
        trade = session.scalars(select(DemoTradeRow)).one()
        assert trade.strategy_id == MAKER_STRATEGY_ID
        assert trade.entry_price == D("0.49")
        assert trade.entry_fee_per_contract == order_fee_per_contract(D("0.49"))
        assert trade.quantity == D("10.00") / D("0.49")
        assert trade.execution_assumption == "simulated_maker_fill_print_through_bid"


def test_cancel_when_profit_at_the_order_price_falls_to_the_margin_and_never_requote(store):
    cycle([row_at(NOW)], [market(row_at(NOW))], NOW)
    later = NOW + timedelta(seconds=60)
    # fair 0.495: 0.495 - 0.49 - 0.0044 <= 0.005 -> cancel
    weak = row_at(later, fair_probability="0.4950")
    assert cycle([weak], [market(weak)], later)["cancelled"] == 1
    again = NOW + timedelta(seconds=120)
    strong = row_at(again, fair_probability="0.6000")
    result = cycle([strong], [market(strong)], again)
    assert result["placed"] == 0  # one order per side for the strategy's life
    assert [o["status"] for o in orders()] == ["cancelled"]


def test_ineligible_rows_neither_confirm_nor_cancel_and_start_expires(store):
    cycle([row_at(NOW)], [market(row_at(NOW))], NOW)
    later = NOW + timedelta(seconds=60)
    stale = row_at(later, fair_valid=False, fair_probability="0.3000")
    result = cycle([stale], [market(stale)], later)
    assert result["cancelled"] == 0 and result["ineligible_rows"] == 1
    assert orders()[0]["status"] == "resting"

    start = datetime.fromisoformat(row_at(NOW)["scheduled_start"])
    after = start + timedelta(minutes=1)
    expired = process_maker_cycle([], [], scan_summary={"outcomes": []}, now=after)
    assert expired["expired"] == 1
    assert orders()[0]["status"] == "expired"


@pytest.mark.asyncio
async def test_maker_fills_settle_with_the_taker_ledger_and_stay_out_of_opportunities(store):
    from nfr.api.app import create_app
    from nfr.services import performance

    first = row_at(NOW)
    cycle([first], [market(first)], NOW)
    later = NOW + timedelta(seconds=60)
    second = row_at(later)
    cycle([second], [market(second, volume="130", last="0.4700")], later)

    client = TestClient(create_app())
    listed = client.get("/api/v1/opportunities", params={"environment": "all"}).json()
    assert all(item["model_id"] != MAKER_STRATEGY_ID for item in listed["items"])
    report = client.get("/api/v1/paper/maker/orders").json()
    assert report["counts_by_status"] == {"filled": 1} and report["fill_rate"] == 1

    summary = performance.summary()
    assert [row["strategy_id"] for row in summary["breakdown_by_strategy"]] == [MAKER_STRATEGY_ID]

    result = await settle_open_paper_trades(
        FinalizedClient(result="yes"),
        now=datetime(2026, 10, 2, 3, tzinfo=UTC),
        strategy_ids=(PAPER_STRATEGY_ID, MAKER_STRATEGY_ID),
    )
    assert result["settled"] == 1
    with db.session_scope() as session:
        trade = session.scalars(select(DemoTradeRow)).one()
        assert trade.status == "won"
        # 10/0.49 contracts pay $1 each, less the $10 stake and the maker fee
        expected = D("10.00") / D("0.49") - D("10.00") - trade.entry_fees_total
        assert abs(trade.net_pnl - expected) < D("0.000001")


def test_retired_strategy_cancels_resting_orders_and_places_or_fills_nothing(store, monkeypatch):
    from nfr.paper_maker import MAKER_RETIREMENT_REASON

    first = row_at(NOW)
    cycle([first], [market(first)], NOW)
    monkeypatch.setattr("nfr.paper_maker.MAKER_ACTIVE", False)
    later = NOW + timedelta(seconds=60)
    second = row_at(later)
    # a print through the bid would have been a fill; retired, it is not
    result = cycle([second], [market(second, volume="130", last="0.4700")], later)
    assert result["active"] is False and result["retired_cancelled"] == 1
    [order] = orders()
    assert order["status"] == "cancelled" and order["reason"] == MAKER_RETIREMENT_REASON
    assert order["trade"] is None
    assert (
        cycle([second], [market(second)], later + timedelta(seconds=60))["retired_cancelled"] == 0
    )


def test_stale_fills_are_flagged_and_retirement_is_reported_by_the_api(store, monkeypatch):
    import importlib

    from nfr.api.app import create_app

    flagger = importlib.import_module("scripts.flag_stale_maker_fills")
    first = row_at(NOW)
    cycle([first], [market(first)], NOW)
    # no confirmation for 10 minutes, then a print through the bid: a stale fill
    later = NOW + timedelta(minutes=10)
    cycle([], [market(first, volume="130", last="0.4700")], later)
    results = flagger.audit(apply=True)
    assert [r["verdict"] for r in results] == ["stale"]
    assert results[0]["unconfirmed_seconds_at_fill"] == 600
    with db.session_scope() as session:
        assert session.scalars(select(DemoTradeRow)).one().entry_audit == "stale_reference_fill"

    second = row_at(NOW, kalshi_ticker="KX-OTHER")
    cycle([second], [market(second)], NOW + timedelta(minutes=11))
    monkeypatch.setattr("nfr.paper_maker.MAKER_ACTIVE", False)
    cycle([], [], NOW + timedelta(minutes=12))
    report = TestClient(create_app()).get("/api/v1/paper/maker/orders").json()
    assert report["active"] is False and report["retired_cancelled"] == 1
    assert report["counts_by_status"] == {"filled": 1, "cancelled": 1}
    assert report["fill_rate"] == 1  # the retirement cancel is not a market outcome
