"""Shared fixtures for the real-money tests. Nothing here reaches a network: every venue call
goes to ``FakeTrader`` (executor tests) or an ``httpx.MockTransport`` (client tests)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import count

import pytest

from nfr.live import control
from nfr.live.venue import VenueError
from nfr.paper_demo import PAPER_STRATEGY_ID, PAPER_STRATEGY_VERSION
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow, EventRow, MarketRow, OpportunityRow

NOW = datetime(2026, 12, 5, 18, 0, tzinfo=UTC)
ENABLED = {"LIVE_EXECUTION_ENABLED": "1"}
_ids = count(1)


@pytest.fixture(autouse=True)
def trial_stake(request, monkeypatch):
    """Most real-money tests were written for the $1 trial and their arithmetic (contract
    counts, costs, fees) assumes it, so they run at $1. Tests marked ``production_stake`` run at
    the real ``LIVE_STAKE`` ($10 since 2026-12-04) and pin that value and its sizing."""

    if request.node.get_closest_marker("production_stake") is None:
        from nfr.live import limits

        monkeypatch.setattr(limits, "LIVE_STAKE", Decimal("1.00"))


@pytest.fixture
def live_store(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'live.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    db.init_db(url)
    return url


def seed_signal(
    url: str,
    *,
    created_at: datetime = NOW - timedelta(seconds=3),
    opened_at: datetime | None = None,
    start: datetime = NOW + timedelta(hours=3),
    selection: str = "HOME",
    yes_side: str = "HOME",
    price: str = "0.5000",
    expected: str | None = "0.0300",
    fee: str | None = "0.0100",
    game: str | None = None,
    ticker: str | None = None,
    strategy_id: str = PAPER_STRATEGY_ID,
    status: str = "open",
    entry_audit: str | None = None,
    environment: str = "live",
) -> str:
    """One paper trade (with its event, market and opportunity) as the runner would write it."""

    n = next(_ids)
    game = game or f"26DEC05G{n:04d}"
    ticker = ticker if ticker is not None else f"KXNBAGAME-{game}-HOM"
    with db.session_scope(url) as session:
        session.add(
            EventRow(
                event_id=f"evt_{n}",
                identity_key=f"evt:{n}",
                sport="basketball",
                league="NBA",
                home_participant=f"Home {n}",
                away_participant=f"Away {n}",
                scheduled_start=start,
                data_environment=environment,
            )
        )
        session.flush()
        session.add(
            MarketRow(
                market_id=f"mkt_{n}",
                identity_key=f"mkt:{n}",
                event_id=f"evt_{n}",
                market_type="MONEY",
                venue_ticker=ticker,
                yes_side=yes_side,
                data_environment=environment,
            )
        )
        session.flush()
        session.add(
            OpportunityRow(
                opportunity_id=f"opp_{n}",
                identity_key=f"opp:{n}",
                event_id=f"evt_{n}",
                market_id=f"mkt_{n}",
                selection=selection,
                model_id="m",
                model_version="v",
                first_detected_at=created_at,
                last_detected_at=created_at,
                data_environment=environment,
            )
        )
        session.flush()
        session.add(
            DemoTradeRow(
                demo_trade_id=f"trd_{n}",
                identity_key=f"trd:{n}",
                paper_key=f"paper:{n}",
                opportunity_id=f"opp_{n}",
                event_id=f"evt_{n}",
                market_id=f"mkt_{n}",
                selection=selection,
                strategy_id=strategy_id,
                strategy_version=PAPER_STRATEGY_VERSION,
                status=status,
                opened_at=opened_at or created_at,
                stake=Decimal(10),
                quantity=Decimal(10) / Decimal(price),
                entry_price=Decimal(price),
                entry_expected_return=None if expected is None else Decimal(expected),
                entry_fee_per_contract=None if fee is None else Decimal(fee),
                entry_audit=entry_audit,
                data_environment=environment,
                created_at=created_at,
            )
        )
    return f"trd_{n}"


def arm(url: str, at: datetime = NOW - timedelta(minutes=5)) -> None:
    with db.session_scope(url) as session:
        control.arm(session, actor="test-owner", now=at)


def armed(url: str) -> bool:
    with db.session_scope(url) as session:
        return control.read_control(session).armed


DEEP_BOOK = {"yes_dollars": [["0.9900", "100000.00"]], "no_dollars": [["0.9900", "100000.00"]]}


class FakeTrader:
    """Records every call. ``responses`` is consumed per create_order call: a dict is a 201
    body, a ``VenueError`` is raised."""

    def __init__(self, *, balance: str | None = "1000.00", auto_confirm: bool = True):
        # auto_confirm: like Kalshi, a filled order shows up in fills and positions (on the
        # right side), so the next cycle confirms it and trading continues.
        self.auto_confirm = auto_confirm
        self.created: list = []
        self.responses: list = []
        self.balance_value = None if balance is None else Decimal(balance)
        self.balance_error: VenueError | None = None
        # Per-shard balances (exchange_index -> dollars) and each market's shard. By default
        # everything is on shard 0, so tests that do not care about shards behave as before.
        self.shard_balances: dict[int, Decimal] | None = None
        self.market_shards: dict[str, int | None] = {}
        self.fills_by_order: dict[str, list[dict]] = {}
        self.orders_by_ticker: dict[str, list[dict]] = {}
        self.position_list: list[dict] = []
        self.markets: dict[str, dict] = {}
        self.reads: list[tuple] = []
        # Order books by ticker. By default a deep book on both sides (every contract on offer
        # at 0.01), so tests that do not care about the pre-send book check behave as before.
        self.books: dict[str, dict | Exception] = {}

    async def create_order(self, order):
        self.created.append(order)
        response = (
            self.responses.pop(0)
            if self.responses
            else {"order_id": f"ord-{len(self.created)}", "fill_count": str(order.count)}
        )
        if isinstance(response, Exception):
            raise response
        filled = Decimal(str(response.get("fill_count") or 0))
        if self.auto_confirm and filled > 0 and filled <= order.count:
            price = order.contract_price
            yes, no = (price, 1 - price) if order.contract_side == "yes" else (1 - price, price)
            self.fills_by_order[response["order_id"]] = [
                {
                    "fill_id": f"auto-{response['order_id']}",
                    "count_fp": str(filled),
                    "yes_price_dollars": str(yes),
                    "no_price_dollars": str(no),
                    "fee_cost": "0.10",
                }
            ]
            sign = 1 if order.contract_side == "yes" else -1
            self.position_list.append({"ticker": order.ticker, "position_fp": str(sign * filled)})
        return response

    async def balance(self, *, urgent=False):
        self.reads.append(("balance",))
        if self.balance_error:
            raise self.balance_error
        return self.balance_value

    async def balances(self):
        self.reads.append(("balances",))
        if self.balance_error:
            raise self.balance_error
        if self.shard_balances is not None:
            return self.balance_value, dict(self.shard_balances)
        return self.balance_value, (
            {0: self.balance_value} if self.balance_value is not None else {}
        )

    async def orderbook(self, ticker):
        self.reads.append(("orderbook", ticker))
        book = self.books.get(ticker, DEEP_BOOK)
        if isinstance(book, Exception):
            raise book
        return book

    async def market_exchange_index(self, ticker):
        self.reads.append(("shard", ticker))
        return self.market_shards.get(ticker, 0)

    async def fills(self, order_id):
        self.reads.append(("fills", order_id))
        return list(self.fills_by_order.get(order_id, []))

    async def orders_for_ticker(self, ticker):
        self.reads.append(("orders", ticker))
        return list(self.orders_by_ticker.get(ticker, []))

    async def positions(self):
        self.reads.append(("positions",))
        return list(self.position_list)

    async def market(self, ticker):
        self.reads.append(("market", ticker))
        if ticker not in self.markets:
            raise VenueError(f"GET /markets/{ticker}: HTTP 404", status=404)
        return {"market": self.markets[ticker]}


@pytest.fixture
def trader():
    return FakeTrader()
