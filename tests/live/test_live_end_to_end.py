"""End to end: the real paper strategy opens a trade, the executor mirrors it, both settle.

This is the path production runs: ``process_scan_rows`` (runner) writes the paper trade; the
executor (separate process) picks it up, sends one order, reconciles fills and settles from
the venue result. Paper and live P&L are computed independently from the same market result.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from nfr.live.executor import Executor
from nfr.paper_demo import contract_side_for, process_scan_rows, settle_open_paper_trades
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow, LiveOrderRow
from tests.live.conftest import ENABLED, FakeTrader, arm
from tests.test_paper_demo import qualifying_row

SCAN = datetime(2026, 9, 18, 12, 5, tzinfo=UTC)  # qualifying_row's clock
GAME_START = datetime(2026, 10, 1, 23, 5, tzinfo=UTC)


class Markets:
    """The paper settlement client: a market read, like KalshiClient.market."""

    def __init__(self, market):
        self.payload = market

    async def market(self, ticker):
        return {"market": self.payload}


@pytest.mark.parametrize(("result", "paper_won"), [("yes", True), ("no", False)])
async def test_paper_and_live_from_one_signal(live_store, result, paper_won):
    # 1. The runner's paper step opens a trade (and keeps doing so whatever live does).
    paper = process_scan_rows([qualifying_row()], now=SCAN, database_url=live_store)
    assert paper["opened"] == 1
    # The store stamps created_at with the wall clock; move it to the scan's clock.
    with db.session_scope(live_store) as session:
        session.execute(update(DemoTradeRow).values(created_at=SCAN + timedelta(seconds=2)))
        trade = session.scalars(select(DemoTradeRow)).one()
        paper_trade_id = trade.demo_trade_id

    # 2. The owner armed before the signal; the executor sees it a few seconds later.
    arm(live_store, at=SCAN - timedelta(minutes=1))
    trader = FakeTrader()
    executor = Executor(trader=trader, database_url=live_store, environ=dict(ENABLED))
    summary = await executor.cycle(SCAN + timedelta(seconds=6))
    assert summary["status"] == "armed" and len(trader.created) == 1
    sent = trader.created[0]
    assert sent.ticker == qualifying_row()["kalshi_ticker"]
    assert sent.contract_side == "yes" and sent.contract_price == Decimal("0.5000")
    assert sent.count == 2  # $1 trial size at 0.50

    # 3. Fills confirm the real cost.
    with db.session_scope(live_store) as session:
        live = session.scalars(select(LiveOrderRow)).one()
        assert live.demo_trade_id == paper_trade_id
        order_id, ticker = live.venue_order_id, live.venue_ticker
    trader.fills_by_order[order_id] = [
        {
            "fill_id": "f1",
            "count_fp": "2.00",
            "yes_price_dollars": "0.4900",
            "no_price_dollars": "0.5100",
            "fee_cost": "0.04",
        }
    ]
    trader.position_list = [{"ticker": ticker, "position_fp": "2.00"}]
    await executor.cycle(SCAN + timedelta(seconds=11))

    # 4. The game finalizes; both records settle from the same venue result.
    market = {"status": "finalized", "result": result, "settlement_ts": "2026-10-02T02:00:00Z"}
    trader.markets[ticker] = market
    after = datetime(2026, 10, 2, 3, tzinfo=UTC)
    await executor.cycle(after)
    await settle_open_paper_trades(Markets(market), database_url=live_store, now=after)

    with db.session_scope(live_store) as session:
        live = session.scalars(select(LiveOrderRow)).one()
        paper_trade = session.scalars(select(DemoTradeRow)).one()
    assert live.position_status == "settled"
    assert paper_trade.status == ("won" if paper_won else "lost")
    if paper_won:
        assert live.net_pnl == Decimal(2) - Decimal("0.98") - Decimal("0.04")
    else:
        assert live.net_pnl == -(Decimal("0.98") + Decimal("0.04"))
    # Paper P&L is unchanged by the live execution (assumed fill at the observed ask).
    assert paper_trade.net_pnl == (Decimal("9.6") if paper_won else Decimal("-10.4"))


async def test_paper_keeps_trading_while_live_is_off(live_store):
    trader = FakeTrader()
    executor = Executor(trader=trader, database_url=live_store, environ=dict(ENABLED))
    paper = process_scan_rows([qualifying_row()], now=SCAN, database_url=live_store)
    await executor.cycle(SCAN + timedelta(seconds=3))
    assert paper["opened"] == 1 and trader.created == []


SELECTIONS = ["HOME", "AWAY", "OVER", "UNDER", "DRAW", "NOT_HOME", "NOT_AWAY", "NOT_DRAW", "X"]
YES_SIDES = ["HOME", "AWAY", "OVER", "UNDER", "DRAW", None, ""]


@pytest.mark.parametrize("yes_side", YES_SIDES)
@pytest.mark.parametrize("selection", SELECTIONS)
async def test_paper_settlement_and_live_orders_agree_on_every_side(
    selection, yes_side, monkeypatch
):
    """Regression: the side the executor buys is the side paper settlement pays out on."""

    from nfr.paper_demo import _apply_market_result
    from nfr.services import trading

    class NoRows:
        def get(self, *_):
            return None

    calls = {}
    monkeypatch.setattr(trading, "settle_demo_trade", lambda _id, **kw: calls.update(settle=kw))
    monkeypatch.setattr(
        trading, "mark_demo_trade_unresolved", lambda _id, **kw: calls.update(unresolved=kw)
    )
    _apply_market_result(
        NoRows(),
        "T",
        {"status": "finalized", "result": "yes", "settlement_ts": "2026-10-02T02:00:00Z"},
        [
            {
                "trade_id": "t",
                "ticker": "T",
                "selection": selection,
                "yes_side": yes_side,
                "started_at": GAME_START,
            }
        ],
        GAME_START + timedelta(hours=5),
    )
    side = contract_side_for(selection, yes_side)
    if side is None:
        assert "unresolved" in calls and "settle" not in calls
    else:
        # Market resolved YES: holding YES pays 1, holding NO pays 0.
        expected = Decimal(1) if side == "yes" else Decimal(0)
        assert calls["settle"]["settlement_price"] == expected
