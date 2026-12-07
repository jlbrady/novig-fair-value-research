"""Multi-venue live mirror of ssd-paper-ev-best (built, not live). No network: every venue is
a fake. Pins best-+EV selection across enabled venues, the pre-send fallback, the shared risk
book, and the send/confirm/disarm rules on Novig and ProphetX."""

from __future__ import annotations

from datetime import timedelta
from decimal import ROUND_CEILING, Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from nfr.live import control, multi_venue
from nfr.live import novig_trader as nv
from nfr.live import prophetx_trader as px
from nfr.live.executor import Executor
from nfr.live.venue import VenueError, VenueRefusal
from nfr.paper_best import BEST_STRATEGY_ID
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow, EventRow, LiveOrderRow, MarketRow
from nfr.venues.fees import load_venue_fees
from tests.live.conftest import ENABLED, NOW, FakeTrader, arm, armed, seed_signal

D = Decimal
FEES = load_venue_fees()
OUTCOME = "3f2504e0-4f89-11d3-9a0c-0305e82c3301"
OTHER = "9b2c1e44-0000-4000-8000-000000000001"
ALL = {**ENABLED, "LIVE_VENUES": "kalshi,novig,prophetx"}


async def no_sleep(_s):
    return None


def option(venue, ask, robust, *, fee="0.0", liquidity="1000", american=None, age="5", **kw):
    return multi_venue.VenueOption(
        venue=venue,
        ticker=kw.get("ticker", "KXNBAGAME-26DEC05BOSNYK-BOS" if venue == "kalshi" else "m-1"),
        outcome_id=kw.get("outcome_id", OUTCOME if venue == "novig" else "strike-1"),
        selection="HOME",
        yes_side="HOME",
        ask=D(ask),
        ask_american=american,
        robust_fair=D(robust),
        paper_fee_per_contract=D(fee),
        liquidity=D(liquidity),
        game_key="KXNBA:26DEC05BOSNYK",
        quote_age_seconds=D(age),
    )


# -- pure selection --------------------------------------------------------------------------


def test_each_venue_is_priced_at_the_live_one_dollar_size():
    kalshi = multi_venue.live_size(option("kalshi", "0.49", "0.53", fee="0.0175"), FEES["kalshi"])
    assert kalshi.reason is None and kalshi.contracts == 2 and kalshi.stake == D("0.98")
    novig = multi_venue.live_size(option("novig", "0.485", "0.53"), FEES["novig"])
    assert novig.reason is None and novig.contracts == 2 and novig.stake == D("0.970")
    # 0.03 x 0.485 x 0.515 x 2 = $0.0149865, rounded up to $0.01499 for the order.
    assert novig.fee_per_contract == D("0.007495")
    prophetx = multi_venue.live_size(
        option("prophetx", "0.48780488", "0.53", american="105"), FEES["prophetx"]
    )
    assert prophetx.reason is None and prophetx.stake == D("1.00")
    # A win nets $1.05; 2% = 2.1c, charged as 2c, only on a win (q = 0.53).
    assert prophetx.fee_per_contract == pytest.approx(D("0.53") * D("0.02") / prophetx.contracts)


@pytest.mark.production_stake
def test_each_venue_is_priced_at_the_production_ten_dollar_size():
    kalshi = multi_venue.live_size(option("kalshi", "0.49", "0.53", fee="0.0175"), FEES["kalshi"])
    assert kalshi.reason is None and kalshi.contracts == 20 and kalshi.stake == D("9.80")
    novig = multi_venue.live_size(option("novig", "0.485", "0.53"), FEES["novig"])
    assert novig.reason is None and novig.contracts == 20 and novig.stake == D("9.700")
    prophetx = multi_venue.live_size(
        option("prophetx", "0.48780488", "0.53", american="105"), FEES["prophetx"]
    )
    assert prophetx.reason is None and prophetx.stake == D("10.00")


def test_the_best_expected_profit_at_the_live_size_wins_among_enabled_venues():
    options = [
        option("kalshi", "0.49", "0.53", fee="0.0175"),
        option("novig", "0.485", "0.53"),
        option("prophetx", "0.48780488", "0.53", american="105"),
    ]
    ranked, considered = multi_venue.choose(options, frozenset(ALL["LIVE_VENUES"].split(",")), FEES)
    assert ranked[0].option.venue == "prophetx"
    assert len(considered) == 3
    ranked, considered = multi_venue.choose(options, frozenset({"kalshi", "novig"}), FEES)
    assert [s.option.venue for s in ranked] == ["novig", "kalshi"]
    assert "not enabled for real money" in considered[2].reason


@pytest.mark.parametrize(
    ("opt", "reason"),
    [
        (option("novig", "0.487", "0.53"), "not on Novig's grid"),
        (option("novig", "0.485", "0.53", outcome_id="mkt-1"), "outcome id"),
        (option("prophetx", "0.5", "0.53", american="105"), "does not match"),
        (option("prophetx", "0.48780488", "0.53", american="105", age="45"), "quote age"),
        (option("novig", "0.485", "0.49"), "not positive"),
        (option("novig", "0.485", "0.53", liquidity="1"), "displayed size"),
        (option("kalshi", "0.49", "0.505", fee="0.0175"), "not positive"),
        # 0.511 - 0.49 - 0.0175 = 0.35c: positive but under the 0.5c minimum (owner, 2026-12-07)
        (option("kalshi", "0.49", "0.511", fee="0.0175"), "below the 0.5c minimum"),
    ],
)
def test_options_that_do_not_qualify_live_say_why(opt, reason):
    size = multi_venue.live_size(opt, FEES[opt.venue])
    assert size.reason and reason in size.reason
    assert multi_venue.rank([size]) == []


def test_alternatives_for_another_outcome_are_never_options():
    summary = {
        "qualified": True,
        "venue": "novig",
        "ask": "0.4",
        "ev_per_contract": "0.02",
        "fee_per_contract": "0.007",
        "ticker": "m",
        "side": "AWAY",
        "outcome_id": OUTCOME,
    }
    assert multi_venue.option_from_summary(summary, selection="HOME", yes_side="HOME") is None
    summary["side"] = "HOME"
    got = multi_venue.option_from_summary(summary, selection="HOME", yes_side="HOME")
    assert got.robust_fair == D("0.427")
    assert (
        multi_venue.option_from_summary(
            {**summary, "qualified": False}, selection="HOME", yes_side="HOME"
        )
        is None
    )


# -- the engine ------------------------------------------------------------------------------


def novig_model_fee(price, qty):
    """0.03 x P(1-P) x contracts, rounded up to $0.00001 (Novig's schedule)."""

    contracts = Decimal(qty) / 100
    raw = Decimal("0.03") * Decimal(price) * (1 - Decimal(price)) * contracts
    return raw.quantize(Decimal("0.00001"), rounding=ROUND_CEILING)


class FakeNovig:
    def __init__(self, auto_position=True, fee_factor=Decimal(1)):
        self.created, self.books, self.answers, self.states = [], {}, [], []
        self.held, self.markets, self.auto_position = {}, {}, auto_position
        self.fill_records, self.listed, self.history = [], {}, {}
        self.fee_factor = fee_factor

    async def orderbook(self, market_id):
        return self.books.get(
            market_id, {"orders": {OUTCOME: [], OTHER: [{"price": "0.6", "qty": 100000}]}}
        )

    async def create_order(self, order):
        self.created.append(order.body())
        answer = self.answers.pop(0) if self.answers else "nv-1"
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def order(self, order_id, *, urgent=False):
        state = self.states.pop(0) if self.states else {"status": "FILLED", "remaining": 0}
        if isinstance(state, Exception):
            raise state
        qty = self.created[-1]["qty"]
        parsed = nv.parse_order(
            {"orderId": order_id, "qty": qty, "price": self.created[-1]["price"], **state}
        )
        filled = parsed.qty - parsed.remaining
        if parsed.terminal and self.auto_position:
            self.held[OUTCOME] = self.held.get(OUTCOME, 0) + filled
        if (
            parsed.terminal
            and filled
            and not any(f["orderId"] == order_id for f in self.fill_records)
        ):
            price = Decimal(self.created[-1]["price"])
            self.fill_records.append(
                {
                    "orderId": order_id,
                    "clientId": self.created[-1]["clientId"],
                    "qty": filled,
                    "cost": str(price * filled / 100),
                    "fee": str(novig_model_fee(price, filled) * self.fee_factor),
                }
            )
        return parsed

    async def fills(self, *, order_id=None, outcome_id=None):
        return [f for f in self.fill_records if order_id in (None, f["orderId"])]

    async def orders(self, outcome_id, status):
        return [o for o in self.listed.get(outcome_id, []) if o["status"] == status]

    async def position_history(self, market_id):
        return self.history.get(market_id, [])

    async def positions(self):
        return [{"outcomeId": k, "qty": v, "cost": "0"} for k, v in self.held.items()]

    async def settled_market(self, market_id):
        if market_id not in self.markets:
            raise VenueError("not found", status=404)
        return self.markets[market_id]


class FakeProphetX:
    def __init__(self):
        self.created, self.states, self.history = [], [], []
        self.fail_create = None
        self.funds = Decimal(20)

    async def balance(self, *, urgent=False):
        if isinstance(self.funds, Exception):
            raise self.funds
        return self.funds

    async def create_order(self, order):
        self.created.append(order.body())
        if self.fail_create is not None:
            raise self.fail_create
        return px.parse_order({"data": {"order": {"order_id": "px-1", "status": "inactive"}}})

    async def order_history(self, created_from):
        return list(self.history)

    async def order(self, order_id, *, urgent=False):
        state = (
            self.states.pop(0)
            if self.states
            else {"status": "open", "filled_quantity": 1, "open_quantity": 0}
        )
        if isinstance(state, Exception):
            raise state
        return px.parse_order({"data": {"order_id": order_id, **state}}, strict=True)


def seed_best(
    url, *, venue="novig", ask="0.485", ev="0.0375", fee="0.0075", alternatives=(), created_at=None
):
    kwargs = {"created_at": created_at} if created_at else {}
    trade_id = seed_signal(
        url, strategy_id=BEST_STRATEGY_ID, price=ask, expected=ev, fee=fee, **kwargs
    )
    with db.session_scope(url) as session:
        trade = session.get(DemoTradeRow, trade_id)
        kalshi_ticker = session.get(MarketRow, trade.market_id).venue_ticker
        trade.venue = venue
        trade.venue_ref = {
            "ticker": {"novig": "nv-market-1", "prophetx": "ev:1:2"}.get(venue, kalshi_ticker),
            "outcome_id": OUTCOME if venue == "novig" else "strike-1",
            "ask_american": "105" if venue == "prophetx" else None,
            "venue_quote_age_seconds": "4",
            "settlement_ref_ticker": None,
        }
        # The paper market is a moneyline (conftest): alternatives default to the same bet.
        trade.entry_alternatives = [{"market_type": "MONEY", **a} for a in alternatives]
    return trade_id


def set_books(url, *on):
    with db.session_scope(url) as session:
        for book in control.BOOKS:
            control.set_book(session, book, book in on, actor="test")


def engine(url, *, environ=ALL, kalshi=None, novig=None, prophetx=None, books=control.BOOKS):
    set_books(url, *books)
    base = Executor(trader=kalshi or FakeTrader(), database_url=url, environ=environ)
    return multi_venue.MultiVenueExecutor(
        kalshi=base,
        fees_by_venue=FEES,
        novig=novig,
        prophetx=prophetx,
        environ=environ,
        sleep=no_sleep,
    )


async def run(eng, url):
    with db.session_scope(url) as session:
        state = control.read_control(session)
    summary = {}
    await eng.trade(state, NOW, summary)
    return summary


def live_rows(url):
    with db.session_scope(url) as session:
        return [
            {
                "venue": r.venue,
                "status": r.status,
                "filled": r.filled_count,
                "error": r.error,
                "ticker": r.venue_ticker,
                "outcome": r.venue_outcome_id,
            }
            for r in session.scalars(select(LiveOrderRow)).all()
        ]


async def test_novig_signal_is_sent_as_one_ioc_order_and_confirmed(live_store):
    arm(live_store)
    seed_best(live_store)
    novig = FakeNovig()
    summary = await run(engine(live_store, novig=novig), live_store)
    assert novig.created == [
        {
            "outcomeId": OUTCOME,
            "price": "0.485",
            "qty": 200,
            "tif": "IOC",
            "clientId": novig.created[0]["clientId"],
        }
    ]
    assert summary["orders"][0]["venue"] == "novig"
    [row] = live_rows(live_store)
    assert row["venue"] == "novig" and row["status"] == "filled" and row["filled"] == 2
    assert row["outcome"] == OUTCOME and armed(live_store)


async def test_a_disabled_venue_falls_to_the_best_enabled_alternative(live_store):
    arm(live_store)
    kalshi = FakeTrader()
    alt = {
        "qualified": True,
        "venue": "kalshi",
        "ask": "0.49",
        "ev_per_contract": "0.0225",
        "fee_per_contract": "0.0175",
        "ticker": "KXNBAGAME-26DEC05ALT-HOM",
        "side": "HOME",
        "yes_side": "HOME",
        "liquidity": "500",
    }
    seed_best(live_store, alternatives=[alt])
    novig = FakeNovig()
    summary = await run(
        engine(live_store, environ={**ENABLED}, kalshi=kalshi, novig=novig), live_store
    )
    assert novig.created == [] and len(kalshi.created) == 1
    assert kalshi.created[0].ticker == "KXNBAGAME-26DEC05ALT-HOM"
    assert summary["orders"][0]["venue"] == "kalshi"
    [row] = live_rows(live_store)
    assert row["venue"] == "kalshi" and row["status"] == "filled"


async def test_price_moved_on_the_best_venue_tries_the_next_and_never_chases(live_store):
    arm(live_store)
    alt = {
        "qualified": True,
        "venue": "kalshi",
        "ask": "0.49",
        "ev_per_contract": "0.0225",
        "fee_per_contract": "0.0175",
        "ticker": "KXNBAGAME-26DEC05ALT-HOM",
        "side": "HOME",
        "yes_side": "HOME",
        "liquidity": "500",
    }
    seed_best(live_store, alternatives=[alt])
    novig = FakeNovig()
    novig.books["nv-market-1"] = {"orders": {OUTCOME: [], OTHER: [{"price": "0.50", "qty": 900}]}}
    kalshi = FakeTrader()
    summary = await run(engine(live_store, kalshi=kalshi, novig=novig), live_store)
    assert novig.created == [] and len(kalshi.created) == 1
    assert "novig" in summary["orders"][0]["price_moved"][0]


async def test_nothing_is_sent_when_no_venue_qualifies(live_store):
    arm(live_store)
    seed_best(live_store)
    novig = FakeNovig()
    novig.books["nv-market-1"] = {"orders": {OUTCOME: [], OTHER: [{"price": "0.40", "qty": 900}]}}
    summary = await run(engine(live_store, novig=novig), live_store)
    assert novig.created == []
    assert "price moved on every qualifying venue" in summary["skipped"][0]["reason"]
    assert live_rows(live_store)[0]["status"] == "skipped"
    # what each book showed is kept on the record, not only in the cycle summary
    assert "novig: best ask" in live_rows(live_store)[0]["error"]


@pytest.mark.parametrize(
    ("answer", "status", "still_armed"),
    [
        (VenueRefusal("x", status=422, code="INSUFFICIENT_BALANCE"), "rejected", True),
        (VenueError("timeout"), "unknown", False),
        (VenueRefusal("x", status=403, code="SCOPE_INSUFFICIENT"), "rejected", False),
    ],
)
async def test_novig_refusals_record_and_ambiguity_disarms(live_store, answer, status, still_armed):
    arm(live_store)
    seed_best(live_store)
    novig = FakeNovig()
    novig.answers = [answer]
    await run(engine(live_store, novig=novig), live_store)
    assert live_rows(live_store)[0]["status"] == status
    assert armed(live_store) is still_armed


async def test_an_unconfirmed_novig_order_blocks_the_next_signal_until_read(live_store):
    arm(live_store)
    seed_best(live_store)
    novig = FakeNovig()
    novig.states = [VenueError("lag", status=404)] * multi_venue.NOVIG_CONFIRM_POLLS
    eng = engine(live_store, novig=novig)
    await run(eng, live_store)
    assert live_rows(live_store)[0]["status"] == "acknowledged"
    seed_best(live_store)
    summary = await run(eng, live_store)
    assert summary.get("deferred") == 1 and len(novig.created) == 1
    novig.states = [{"status": "CANCELED", "remaining": 200}]
    assert await eng.reconcile(NOW) == 1
    assert live_rows(live_store)[0]["status"] == "no_fill"


async def test_prophetx_fill_or_kill_is_read_until_final(live_store):
    arm(live_store)
    seed_best(live_store, venue="prophetx", ask="0.48780488", ev="0.0322", fee="0.01")
    prophetx = FakeProphetX()
    prophetx.states = [
        VenueError("lag", status=404),
        {"status": "inactive"},
        {
            "status": "open",
            "filled_quantity": 1,
            "open_quantity": 0,
            "matching_status": "fully_matched",
            "quantity": 1,
        },
    ]
    await run(engine(live_store, prophetx=prophetx), live_store)
    assert prophetx.created == [
        {
            "strike_id": "strike-1",
            "price": 105,
            "quantity": 1.0,
            "external_id": prophetx.created[0]["external_id"],
            "order_strategy": "fillOrKill",
        }
    ]
    [row] = live_rows(live_store)
    assert row["venue"] == "prophetx" and row["status"] == "filled"
    assert row["filled"] == pytest.approx(D("2.05"), abs=D("0.0001"))


async def test_prophetx_invalid_at_activation_is_no_fill(live_store):
    arm(live_store)
    seed_best(live_store, venue="prophetx", ask="0.48780488", ev="0.0322", fee="0.01")
    prophetx = FakeProphetX()
    prophetx.states = [{"status": "invalid", "filled_quantity": 0, "open_quantity": 0}]
    await run(engine(live_store, prophetx=prophetx), live_store)
    assert live_rows(live_store)[0]["status"] == "no_fill" and armed(live_store)


async def test_one_position_per_game_holds_across_venues(live_store):
    arm(live_store)
    first = seed_best(live_store)
    with db.session_scope(live_store) as session:
        game = session.get(DemoTradeRow, first).event_id
    novig = FakeNovig()
    eng = engine(live_store, novig=novig)
    await run(eng, live_store)
    # The same game again (same Kalshi game key via the settlement reference), another venue.
    with db.session_scope(live_store) as session:
        row = session.scalars(select(LiveOrderRow)).one()
        row.game_key = "KXNBA:SAME"
    second = seed_best(live_store)
    with db.session_scope(live_store) as session:
        trade = session.get(DemoTradeRow, second)
        trade.venue_ref = {**trade.venue_ref, "settlement_ref_ticker": "KXNBAGAME-SAME-HOM"}
    summary = await run(eng, live_store)
    assert len(novig.created) == 1 and game
    assert "limit 1 per game" in summary["skipped"][0]["reason"]


async def test_disarmed_mid_cycle_sends_nothing(live_store):
    arm(live_store)
    seed_best(live_store)
    novig = FakeNovig()
    eng = engine(live_store, novig=novig)
    with db.session_scope(live_store) as session:
        state = control.read_control(session)
        control.disarm(session, actor="owner", reason="test", now=NOW - timedelta(seconds=1))
    summary = {}
    await eng.trade(state, NOW, summary)
    assert novig.created == []


async def test_the_kalshi_executor_never_touches_other_venues_rows(live_store):
    arm(live_store)
    seed_best(live_store)
    await run(engine(live_store, novig=FakeNovig()), live_store)
    kalshi = FakeTrader()
    base = Executor(trader=kalshi, database_url=live_store, environ=ENABLED)
    await base.reconcile(NOW)
    await base.settle(NOW + timedelta(hours=4))
    assert not [r for r in kalshi.reads if r[0] in {"fills", "orders", "market"}]


# -- fill confirmation and settlement ---------------------------------------------------------


async def test_a_novig_fill_missing_from_the_position_disarms(live_store):
    arm(live_store)
    seed_best(live_store)
    novig = FakeNovig(auto_position=False)
    await run(engine(live_store, novig=novig), live_store)
    [row] = live_rows(live_store)
    assert row["status"] == "filled" and "Novig position holds 0" in row["error"]
    assert not armed(live_store)


def market(grade, status="SETTLED"):
    return {
        "status": status,
        "outcomes": [
            {"outcomeId": OUTCOME, "status": grade},
            {"outcomeId": OTHER, "status": "LOSS"},
        ],
    }


@pytest.mark.parametrize(
    ("record", "state", "result", "payout"),
    [
        (market("WIN"), "settled", "win", D(2)),
        (market("LOSS"), "settled", "loss", D(0)),
        (market("PUSH"), "settled", "push", D("0.97")),
        (market("0.430"), "settled", "fmv:0.430", D("0.860")),
        (market("TBD", "CLOSED"), "pending", None, None),
        (market("WIN", "CLOSED"), "pending", None, None),
        (market("HALF"), "unresolved", None, None),
        ({"status": "SETTLED", "outcomes": []}, "unresolved", None, None),
    ],
)
def test_novig_grades(record, state, result, payout):
    got = multi_venue.novig_settlement(record, OUTCOME, D(2), D("0.97"))
    assert (got.state, got.result, got.payout) == (state, result, payout)


def px_state(status, winning=None, fee=None):
    data = {"order_id": "o", "status": status, "filled_quantity": 1, "open_quantity": 0}
    if winning:
        data["winning_status"] = winning
    if fee is not None:
        data["fee"] = fee
    return px.parse_order({"data": data})


@pytest.mark.parametrize(
    ("state", "result", "payout", "fees"),
    [
        (px_state("closed", "profit", fee=0.02), "win", D("2.05"), D("0.02")),
        (px_state("settled", "profit"), "win", D("2.05"), D("0.02")),  # schedule: 2% x 1.05
        (px_state("manually_settled", "manually_lost"), "loss", D(0), D(0)),
        (px_state("closed", "loss"), "loss", D(0), D(0)),
        (px_state("closed", "push"), "push", D("1.00"), D(0)),
        (px_state("closed", "no_result"), "no_result", D("1.00"), D(0)),
        (px_state("void"), "void", D("1.00"), D(0)),
    ],
)
def test_prophetx_results(state, result, payout, fees):
    got = multi_venue.prophetx_settlement(state, D("2.05"), D("1.00"), FEES["prophetx"])
    assert (got.state, got.result, got.payout, got.fees) == ("settled", result, payout, fees)


@pytest.mark.parametrize(
    "state", [px_state("open", "tbd"), px_state("closed", "tbd"), px_state("open")]
)
def test_prophetx_unsettled_is_pending(state):
    assert multi_venue.prophetx_settlement(state, D(2), D(1), FEES["prophetx"]).state == "pending"


async def test_settled_positions_realize_pnl_for_the_shared_daily_limit(live_store):
    from nfr.live.executor import realized_pnl_today

    arm(live_store)
    seed_best(live_store)
    novig = FakeNovig()
    eng = engine(live_store, novig=novig)
    await run(eng, live_store)
    later = NOW + timedelta(hours=4)
    assert await eng.settle(later) == 0  # no record yet (404): stays open
    novig.markets["nv-market-1"] = market("LOSS")
    assert await eng.settle(later) == 1
    with db.session_scope(live_store) as session:
        row = session.scalars(select(LiveOrderRow)).one()
        assert row.position_status == "settled" and row.market_result == "loss"
        assert row.fees > 0 and row.net_pnl == -(D("0.970") + row.fees)
        assert realized_pnl_today(session, later) == row.net_pnl


async def test_prophetx_win_settles_with_the_venue_commission(live_store):
    arm(live_store)
    seed_best(live_store, venue="prophetx", ask="0.48780488", ev="0.0322", fee="0.01")
    prophetx = FakeProphetX()
    eng = engine(live_store, prophetx=prophetx)
    await run(eng, live_store)
    prophetx.states = [
        {
            "status": "closed",
            "winning_status": "profit",
            "fee": 0.02,
            "filled_quantity": 1,
            "open_quantity": 0,
        }
    ]
    assert await eng.settle(NOW + timedelta(hours=4)) == 1
    with db.session_scope(live_store) as session:
        row = session.scalars(select(LiveOrderRow)).one()
        assert row.market_result == "win" and row.fees == D("0.02")
        assert row.net_pnl == pytest.approx(D("1.03"), abs=D("0.0001"))


async def test_a_position_the_venue_never_settles_stays_open_and_is_flagged_once(live_store):
    arm(live_store)
    seed_best(live_store)
    novig = FakeNovig()
    eng = engine(live_store, novig=novig)
    await run(eng, live_store)
    novig.markets["nv-market-1"] = market("TBD", "CLOSED")
    late = NOW + timedelta(hours=60)
    assert await eng.settle(late) == 1
    assert await eng.settle(late) == 0
    with db.session_scope(live_store) as session:
        row = session.scalars(select(LiveOrderRow)).one()
        assert row.position_status == "open" and "48 h" in row.error


# -- wiring -------------------------------------------------------------------------------------


def test_the_mirror_switch_is_kalshi_unless_exactly_the_best_strategy():
    from nfr import safety

    assert safety.live_mirror_strategy({}) == "ssd-paper-ev"
    assert safety.live_mirror_strategy({"LIVE_MIRROR_STRATEGY": "ssd-paper-ev-best"}) == (
        "ssd-paper-ev-best"
    )
    for value in ("best", "SSD-PAPER-EV-BEST", "ssd-paper-ev-best2", "1"):
        assert safety.live_mirror_strategy({"LIVE_MIRROR_STRATEGY": value}) == "ssd-paper-ev"


def test_the_novig_trading_key_loader_reports_why_it_is_absent(tmp_path):
    signer, problem = nv.load_novig_trade_signer({})
    assert signer is None and "not configured" in problem
    signer, problem = nv.load_novig_trade_signer(
        {"NOVIG_TRADE_KEY_ID": "k", "NOVIG_TRADE_KEY_PATH": str(tmp_path / "absent-key")}
    )
    assert signer is None and "not found" in problem


async def test_a_wired_executor_cycle_trades_through_the_multi_venue_engine(live_store):
    arm(live_store)
    seed_best(live_store)
    set_books(live_store, *control.BOOKS)
    kalshi = FakeTrader()
    base = Executor(trader=kalshi, database_url=live_store, environ=ALL)
    novig = FakeNovig()
    base.multi = multi_venue.MultiVenueExecutor(
        kalshi=base,
        fees_by_venue=FEES,
        novig=novig,
        environ=ALL,
        sleep=no_sleep,
        problems={"prophetx": "no key"},
    )
    summary = await base.cycle(NOW)
    assert summary["status"] == "armed" and len(novig.created) == 1 and kalshi.created == []
    with db.session_scope(live_store) as session:
        beat = control.read_heartbeat(session)
    assert beat["mirror_strategy"] == "ssd-paper-ev-best"
    assert beat["multi_venue"]["venues_enabled"] == ["kalshi", "novig"]
    assert beat["multi_venue"]["venue_problems"] == {"prophetx": "no key"}


async def test_without_the_switch_the_executor_ignores_best_venue_signals(live_store):
    arm(live_store)
    seed_best(live_store)
    kalshi = FakeTrader()
    base = Executor(trader=kalshi, database_url=live_store, environ=ALL)
    summary = await base.cycle(NOW)
    assert summary["status"] == "armed" and kalshi.created == [] and live_rows(live_store) == []
    with db.session_scope(live_store) as session:
        beat = control.read_heartbeat(session)
    assert beat["mirror_strategy"] == "ssd-paper-ev" and beat["multi_venue"] is None


# -- go-live: unclear orders, charged fees, Novig location pause, re-grades -----------------


def _row(url):
    with db.session_scope(url) as session:
        row = session.scalars(select(LiveOrderRow)).one()
        session.expunge(row)
        return row


async def test_a_lost_novig_answer_is_found_by_client_id_and_confirmed(live_store):
    arm(live_store)
    trade_id = seed_best(live_store)
    novig = FakeNovig()
    novig.answers = [VenueError("timeout")]
    eng = engine(live_store, novig=novig)
    await run(eng, live_store)
    assert _row(live_store).status == "unknown" and not armed(live_store)
    # The order did reach Novig: it lists it (with our clientId) as FILLED.
    novig.listed[OUTCOME] = [
        {"orderId": "nv-9", "clientId": nv.client_id_for(trade_id), "status": "FILLED"}
    ]
    assert await eng.reconcile(NOW + timedelta(seconds=5)) == 1
    row = _row(live_store)
    assert row.venue_order_id == "nv-9" and row.status == "filled"
    assert row.position_status == "open" and row.filled_count == 2
    assert not armed(live_store)  # the owner turns real money back on


async def test_a_lost_novig_answer_never_listed_is_no_fill_only_after_the_window(live_store):
    arm(live_store)
    seed_best(live_store)
    novig = FakeNovig()
    novig.answers = [VenueError("timeout")]
    eng = engine(live_store, novig=novig)
    await run(eng, live_store)
    assert await eng.reconcile(NOW + timedelta(seconds=60)) == 0
    assert _row(live_store).status == "unknown"  # still blocking: Novig may not list it yet
    assert await eng.reconcile(NOW + timedelta(seconds=121)) == 1
    row = _row(live_store)
    assert row.status == "no_fill" and row.position_status == "none"
    assert "not found at Novig after 120 s" in row.error


async def test_a_lost_novig_answer_with_a_fill_but_no_listing_is_still_found(live_store):
    arm(live_store)
    trade_id = seed_best(live_store)
    novig = FakeNovig()
    novig.answers = [VenueError("timeout")]
    eng = engine(live_store, novig=novig)
    await run(eng, live_store)
    novig.fill_records.append(
        {"orderId": "nv-7", "clientId": nv.client_id_for(trade_id), "qty": 200, "cost": "0.97"}
    )
    novig.created[-1] = {**novig.created[-1]}  # the fake reads qty/price from the last create
    assert await eng.reconcile(NOW + timedelta(seconds=200)) == 1
    assert _row(live_store).venue_order_id == "nv-7"


async def test_a_lost_prophetx_answer_is_found_by_external_id(live_store):
    arm(live_store)
    trade_id = seed_best(live_store, venue="prophetx", ask="0.48780488", ev="0.0322", fee="0.01")
    prophetx = FakeProphetX()
    prophetx.fail_create = VenueError("timeout")
    eng = engine(live_store, prophetx=prophetx)
    await run(eng, live_store)
    assert _row(live_store).status == "unknown"
    assert await eng.reconcile(NOW + timedelta(seconds=30)) == 0  # reporting copy lags
    prophetx.history = [{"order_id": "px-5", "external_id": px.external_id_for(trade_id)}]
    assert await eng.reconcile(NOW + timedelta(seconds=40)) == 1
    row = _row(live_store)
    assert row.venue_order_id == "px-5" and row.status == "filled"


async def test_novig_fill_is_recorded_at_the_charged_cost_and_fee(live_store):
    arm(live_store)
    seed_best(live_store)
    await run(engine(live_store, novig=FakeNovig()), live_store)
    row = _row(live_store)
    assert row.fill_cost == D("0.970") and row.fees == D("0.01499")
    assert row.venue_response["charged"]["fee"] == "0.01499"
    assert armed(live_store)


async def test_a_novig_fee_above_the_model_disarms(live_store):
    arm(live_store)
    seed_best(live_store)
    await run(engine(live_store, novig=FakeNovig(fee_factor=D(3))), live_store)
    row = _row(live_store)
    assert row.fees == D("0.04497") and "config/venue_fees.yaml" in row.error
    assert not armed(live_store)


async def test_a_novig_location_refusal_pauses_novig_only(live_store):
    arm(live_store)
    seed_best(live_store)
    novig = FakeNovig()
    novig.answers = [VenueRefusal("x", status=451, code="GEOLOCATION_OUT_OF_BOUNDARY")]
    eng = engine(live_store, novig=novig)
    await run(eng, live_store)
    assert _row(live_store).status == "rejected"
    assert "novig" not in eng.enabled(NOW) and "kalshi" in eng.enabled(NOW)
    status = eng.venue_status(NOW)["novig"]
    assert status["trading"] is False and "open the Novig app" in status["problem"]
    assert "novig" in eng.enabled(NOW + multi_venue.VENUE_PAUSE + timedelta(seconds=1))


async def test_a_regraded_novig_market_is_recorded_as_a_correction(live_store):
    from nfr.live.executor import realized_pnl_today

    arm(live_store)
    seed_best(live_store)
    novig = FakeNovig()
    eng = engine(live_store, novig=novig)
    await run(eng, live_store)
    settled_at = NOW + timedelta(hours=4)
    novig.markets["nv-market-1"] = market("WIN")
    assert await eng.settle(settled_at) == 1
    won = _row(live_store)
    assert won.market_result == "win" and won.net_pnl > 0
    # Re-read within 6 h: not due. The venue re-grades it a LOSS the next day.
    novig.markets["nv-market-1"] = market("LOSS")
    assert await eng.recheck_settled(settled_at + timedelta(hours=1)) == 0
    later = settled_at + timedelta(days=1)
    assert await eng.recheck_settled(later) == 1
    row = _row(live_store)
    assert row.market_result == "loss" and row.payout == 0
    assert row.net_pnl == -(D("0.970") + row.fees)
    # The position keeps its settlement day; the swing counts on the day of the re-grade.
    assert row.settled_at.replace(tzinfo=None) == settled_at.replace(tzinfo=None)
    [correction] = row.venue_response["corrections"]
    assert correction["from"]["result"] == "win" and correction["to"]["result"] == "loss"
    assert "re-graded by the venue" in row.error
    swing = row.net_pnl - won.net_pnl  # e.g. +0.80 -> -1.00 counts -1.80, not -1.00
    assert swing < row.net_pnl < 0
    with db.session_scope(live_store) as session:
        assert realized_pnl_today(session, later) == swing
        assert realized_pnl_today(session, later + timedelta(days=1)) == 0
    # Unchanged on the next re-check; nothing after 7 days.
    assert await eng.recheck_settled(later + timedelta(hours=7)) == 0
    novig.markets["nv-market-1"] = market("WIN")
    assert await eng.recheck_settled(later + timedelta(days=8)) == 0


# -- book switches (owner request 2026-12-03) ------------------------------------------------


def test_books_default_to_kalshi_fail_safe_when_unreadable_and_are_audited(live_store):
    from nfr.persistence.models import LiveStateRow

    with db.session_scope(live_store) as session:
        assert control.read_books(session) == {"kalshi"}
        assert control.set_book(session, "novig", True, actor="website") == {"kalshi", "novig"}
        assert control.set_book(session, "kalshi", False, actor="website") == {"novig"}
        with pytest.raises(ValueError):
            control.set_book(session, "draftkings", True, actor="website")
        actions = [(e["action"], e["note"]) for e in control.recent_events(session)[:2]]
        assert actions == [("book_off", "kalshi"), ("book_on", "novig")]
        session.get(LiveStateRow, control.BOOKS_KEY).value = {"on": "everything"}
    with db.session_scope(live_store) as session:
        assert control.read_books(session) == frozenset()


async def test_arming_and_disarming_never_change_the_books(live_store):
    set_books(live_store, "novig")
    arm(live_store)
    with db.session_scope(live_store) as session:
        control.disarm(session, actor="website", reason="x")
        assert control.read_books(session) == {"novig"}


async def test_only_switched_on_books_compete_for_the_signal(live_store):
    arm(live_store)
    kalshi_alt = {
        "qualified": True,
        "venue": "kalshi",
        "ask": "0.49",
        "ev_per_contract": "0.0225",
        "fee_per_contract": "0.0175",
        "ticker": "KXNBAGAME-26DEC05ALT-HOM",
        "side": "HOME",
        "yes_side": "HOME",
        "liquidity": "500",
    }
    seed_best(live_store, alternatives=[kalshi_alt])
    novig, kalshi = FakeNovig(), FakeTrader()
    # Novig pays more, but only Kalshi is switched on: Kalshi gets it.
    summary = await run(
        engine(live_store, novig=novig, kalshi=kalshi, books=("kalshi",)), live_store
    )
    assert novig.created == [] and len(kalshi.created) == 1
    assert summary["orders"][0]["venue"] == "kalshi"


async def test_no_book_switched_on_sends_nothing(live_store):
    arm(live_store)
    seed_best(live_store)
    novig = FakeNovig()
    summary = await run(engine(live_store, novig=novig, books=()), live_store)
    assert novig.created == []
    assert "no enabled venue" in summary["skipped"][0]["reason"]


async def test_a_book_switched_off_mid_cycle_gets_nothing(live_store):
    arm(live_store)
    seed_best(live_store)
    novig = FakeNovig()
    eng = engine(live_store, novig=novig)
    original = eng.book_check

    async def switch_off_then_check(size):
        set_books(live_store, "kalshi", "prophetx")  # owner turns Novig off meanwhile
        return await original(size)

    eng.book_check = switch_off_then_check
    summary = await run(eng, live_store)
    assert novig.created == []
    assert "novig book was switched off" in summary["skipped"][0]["reason"]


async def test_kalshi_only_executor_respects_the_kalshi_switch(live_store):
    arm(live_store)
    seed_signal(live_store)
    kalshi = FakeTrader()
    base = Executor(trader=kalshi, database_url=live_store, environ=ENABLED)
    set_books(live_store, "novig")
    summary = await base.cycle(NOW)
    assert kalshi.created == [] and summary["books"] == "the Kalshi book is switched off"
    set_books(live_store, "kalshi")
    await base.cycle(NOW)
    assert len(kalshi.created) == 1


# -- review fixes (2026-12-03) ----------------------------------------------------------------


def _summary(**over):
    base = {
        "qualified": True,
        "venue": "novig",
        "ask": "0.48",
        "ev_per_contract": "0.03",
        "fee_per_contract": "0.007",
        "ticker": "nv-market-1",
        "side": "UNDER",
        "market_type": "TOTAL",
        "strike": "221.5",
        "outcome_id": OUTCOME,
    }
    return {**base, **over}


@pytest.mark.parametrize(
    ("over", "same"),
    [
        ({}, True),
        ({"strike": "221.50"}, True),  # the same line, written differently
        ({"strike": "219.5"}, False),  # Under 219.5 is not Under 221.5
        ({"market_type": "SPREAD"}, False),
        ({"market_type": "MONEY", "strike": None}, False),
        ({"side": "OVER"}, False),
    ],
)
def test_an_alternative_must_be_the_same_bet(over, same):
    option = multi_venue.option_from_summary(
        _summary(**over), selection="UNDER", yes_side=None, market_type="TOTAL", strike="221.5"
    )
    assert (option is not None) is same


def test_a_moneyline_never_takes_a_spread_with_the_same_side():
    spread = _summary(side="HOME", market_type="SPREAD", strike="-3.5")
    assert (
        multi_venue.option_from_summary(
            spread, selection="HOME", yes_side="HOME", market_type="MONEY", strike=None
        )
        is None
    )
    money = _summary(side="HOME", market_type="MONEY", strike=None)
    assert multi_venue.option_from_summary(
        money, selection="HOME", yes_side="HOME", market_type="MONEY", strike=None
    )


def _prophetx_alt(**over):
    return {
        "qualified": True,
        "venue": "prophetx",
        "ask": "0.48780488",
        "ask_american": "105",
        "ev_per_contract": "0.05",
        "fee_per_contract": "0.01",
        "ticker": "ev:1:2",
        "side": "HOME",
        "outcome_id": "strike-1",
        "venue_quote_age_seconds": "4",
        **over,
    }


async def test_prophetx_can_win_as_an_alternative_when_its_quote_is_fresh(live_store):
    arm(live_store)
    seed_best(
        live_store,
        venue="kalshi",
        ask="0.50",
        ev="0.02",
        fee="0.0175",
        alternatives=[_prophetx_alt()],
    )
    prophetx = FakeProphetX()
    summary = await run(engine(live_store, prophetx=prophetx, books=("prophetx",)), live_store)
    assert len(prophetx.created) == 1 and summary["orders"][0]["venue"] == "prophetx"


async def test_a_prophetx_alternative_without_a_quote_age_is_not_traded(live_store):
    arm(live_store)
    alt = _prophetx_alt()
    del alt["venue_quote_age_seconds"]
    seed_best(live_store, venue="kalshi", ask="0.50", ev="0.02", fee="0.0175", alternatives=[alt])
    prophetx = FakeProphetX()
    await run(engine(live_store, prophetx=prophetx, books=("prophetx",)), live_store)
    assert prophetx.created == []


def test_paper_alternatives_record_the_venue_quote_age():
    from nfr.paper_best import Candidate

    data = Candidate(index=0, venue="prophetx", qualified=True, reason="").summary(
        {"venue_quote_age_seconds": "4", "side": "HOME"}
    )
    assert data["venue_quote_age_seconds"] == "4"


async def test_a_location_refusal_is_not_an_order_error_and_is_reported(live_store):
    arm(live_store)
    seed_best(live_store)
    novig = FakeNovig()
    novig.answers = [VenueRefusal("x", status=451, code="GEOLOCATION_OUT_OF_BOUNDARY")]
    eng = engine(live_store, novig=novig)
    eng.kalshi.consecutive_errors = 2  # one more counted error would disarm
    await run(eng, live_store)
    assert eng.kalshi.consecutive_errors == 2 and armed(live_store)
    status = eng.venue_status(NOW)["novig"]
    assert status["pause_kind"] == "location"
    assert status["location_failed_at"] == NOW.isoformat()
    later = eng.venue_status(NOW + multi_venue.VENUE_PAUSE + timedelta(seconds=1))["novig"]
    assert later["pause_kind"] is None and later["location_failed_at"] == NOW.isoformat()


async def test_a_prophetx_balance_short_of_the_stake_skips(live_store):
    arm(live_store)
    seed_best(live_store, venue="prophetx", ask="0.48780488", ev="0.0322", fee="0.01")
    prophetx = FakeProphetX()
    prophetx.funds = Decimal("0.40")
    summary = await run(engine(live_store, prophetx=prophetx), live_store)
    assert prophetx.created == []
    assert "balance" in summary["skipped"][0]["reason"]


async def test_novig_insufficient_balance_pauses_novig_and_is_not_an_error(live_store):
    arm(live_store)
    seed_best(live_store)
    novig = FakeNovig()
    novig.answers = [VenueRefusal("x", status=422, code="INSUFFICIENT_BALANCE")]
    eng = engine(live_store, novig=novig)
    eng.kalshi.consecutive_errors = 2
    await run(eng, live_store)
    assert eng.kalshi.consecutive_errors == 2 and armed(live_store)
    status = eng.venue_status(NOW)["novig"]
    assert status["pause_kind"] == "balance" and "add funds" in status["problem"]
    assert "novig" not in eng.enabled(NOW) and "kalshi" in eng.enabled(NOW)


async def test_an_order_that_cannot_be_built_is_a_skip_not_an_error(live_store):
    arm(live_store)
    seed_best(live_store)
    novig = FakeNovig()
    eng = engine(live_store, novig=novig)
    eng.kalshi.consecutive_errors = 2
    original = multi_venue.nv.NovigOrder.body

    def broken(self):
        raise ValueError("price off the grid")

    multi_venue.nv.NovigOrder.body = broken
    try:
        summary = await run(eng, live_store)
    finally:
        multi_venue.nv.NovigOrder.body = original
    assert novig.created == [] and "orders" not in summary
    assert "nothing sent" in summary["skipped"][0]["reason"]
    assert eng.kalshi.consecutive_errors == 2 and armed(live_store)
    assert _row(live_store).status == "skipped"


async def test_a_prophetx_read_crash_while_confirming_never_breaks_the_cycle(live_store):
    arm(live_store)
    seed_best(live_store, venue="prophetx", ask="0.48780488", ev="0.0322", fee="0.01")
    prophetx = FakeProphetX()
    prophetx.states = [RuntimeError("login exploded")]
    eng = engine(live_store, prophetx=prophetx)
    summary = await run(eng, live_store)
    assert summary["orders"][0]["status"] == "acknowledged"
    assert "login exploded" in eng.last_error


async def test_novig_and_prophetx_bookkeeping_runs_without_the_kalshi_key(live_store):
    calls = []

    class Multi:
        version, problems = "x", {}

        async def reconcile(self, now):
            calls.append("reconcile")
            return 0

        async def settle(self, now):
            calls.append("settle")
            return 0

        def enabled(self, now=None):
            return frozenset()

        def venue_status(self, now=None):
            return {}

    base = Executor(trader=None, database_url=live_store, environ=ALL)
    base.multi = Multi()
    await base.cycle(NOW)
    assert calls == ["reconcile", "settle"]


async def test_the_kalshi_only_executor_honours_live_venues(live_store):
    arm(live_store)
    seed_signal(live_store)
    kalshi = FakeTrader()
    base = Executor(trader=kalshi, database_url=live_store, environ={**ENABLED, "LIVE_VENUES": ""})
    summary = await base.cycle(NOW)
    assert kalshi.created == [] and "LIVE_VENUES" in summary["books"]


async def test_a_failing_lookup_is_noted_on_the_unclear_order(live_store):
    arm(live_store)
    seed_best(live_store)
    novig = FakeNovig()
    novig.answers = [VenueError("timeout", status=None)]
    eng = engine(live_store, novig=novig)
    await run(eng, live_store)
    assert _row(live_store).status == "unknown"

    async def refused(*_a, **_k):
        raise VenueError("GET /v3/orders: HTTP 401", status=401)

    novig.orders = refused
    await eng.reconcile(NOW + timedelta(seconds=10))
    await eng.reconcile(NOW + timedelta(seconds=20))
    row = _row(live_store)
    assert row.status == "unknown" and row.error.count("lookup failing") == 1


async def test_a_started_prophetx_position_is_asked_about_at_most_every_five_minutes(live_store):
    # 2026-12-05: asked every 5 s cycle, these reads pushed the key into 429s.
    arm(live_store)
    seed_best(live_store, venue="prophetx", ask="0.48780488", ev="0.0322", fee="0.01")
    prophetx = FakeProphetX()
    eng = engine(live_store, prophetx=prophetx)
    calls: list[bool] = []
    real_order = prophetx.order

    async def order(order_id, *, urgent=False):
        calls.append(urgent)
        return await real_order(order_id, urgent=urgent)

    prophetx.order = order
    await run(eng, live_store)
    assert calls and all(calls)  # confirming the order just sent: ahead of routine reads
    calls.clear()
    start = NOW + timedelta(hours=4)
    for minutes in (0, 1, 2, 4.9):  # not graded yet ("open"): asked once
        assert await eng.settle(start + timedelta(minutes=minutes)) == 0
    assert calls == [False]
    prophetx.states = [
        {"status": "closed", "winning_status": "profit", "fee": 0.02,
         "filled_quantity": 1, "open_quantity": 0}
    ]  # fmt: skip
    assert await eng.settle(start + timedelta(minutes=5)) == 1
    # The settling read, then the existing re-grade check of a just-settled position.
    assert calls == [False, False, False]
    await eng.settle(start + timedelta(minutes=6))
    assert eng.prophetx_settle_checked == {}  # settled positions are forgotten next pass


# -- a book short of funds passes the bet to the next one (owner request 2026-12-07) -----------

KALSHI_ALT = {
    "qualified": True,
    "venue": "kalshi",
    "ask": "0.49",
    "ev_per_contract": "0.0225",
    "fee_per_contract": "0.0175",
    "ticker": "KXNBAGAME-26DEC05ALT-HOM",
    "side": "HOME",
    "yes_side": "HOME",
    "liquidity": "500",
}


def novig_watch(subaccount, read_at=NOW):
    return SimpleNamespace(
        books={"novig": {"subaccount": subaccount, "subaccount_read_at": read_at.isoformat()}}
    )


async def test_a_prophetx_short_of_funds_passes_the_bet_to_the_next_book(live_store):
    arm(live_store)
    seed_best(
        live_store,
        venue="prophetx",
        ask="0.48780488",
        ev="0.0322",
        fee="0.01",
        alternatives=[KALSHI_ALT],
    )
    prophetx, kalshi = FakeProphetX(), FakeTrader()
    prophetx.funds = Decimal("0.40")  # the test stake is $1
    summary = await run(engine(live_store, kalshi=kalshi, prophetx=prophetx), live_store)
    assert prophetx.created == [] and len(kalshi.created) == 1
    order = summary["orders"][0]
    assert order["venue"] == "kalshi" and "prophetx" in order["short_of_funds"][0]
    [row] = live_rows(live_store)
    assert row["venue"] == "kalshi" and row["status"] == "filled" and armed(live_store)


async def test_novig_short_by_its_last_subaccount_read_is_passed_over_unsent(live_store):
    arm(live_store)
    seed_best(live_store, alternatives=[KALSHI_ALT])
    novig, kalshi = FakeNovig(), FakeTrader()
    eng = engine(live_store, kalshi=kalshi, novig=novig)
    eng.kalshi.balance_watch = novig_watch("0.50", NOW - timedelta(seconds=40))
    summary = await run(eng, live_store)
    assert novig.created == [] and len(kalshi.created) == 1
    assert "Novig subaccount $0.50" in summary["orders"][0]["short_of_funds"][0]["novig"]
    assert "novig" in eng.enabled(NOW)  # nothing was refused: Novig is not paused


async def test_novig_stakes_sent_since_the_read_count_against_it(live_store):
    arm(live_store)
    eng = engine(live_store, novig=FakeNovig())
    eng.kalshi.balance_watch = novig_watch("15.00", NOW - timedelta(seconds=30))
    assert eng._novig_available(NOW) == Decimal("15.00")
    eng.novig_sent = [(NOW - timedelta(seconds=10), Decimal("10.07"))]
    assert eng._novig_available(NOW) == Decimal("4.93")
    # A fresh read already includes it.
    eng.kalshi.balance_watch = novig_watch("4.93", NOW)
    assert eng._novig_available(NOW) == Decimal("4.93") and eng.novig_sent == []


async def test_an_old_or_missing_novig_read_still_sends_to_novig(live_store):
    arm(live_store)
    seed_best(live_store, alternatives=[KALSHI_ALT])
    novig = FakeNovig()
    eng = engine(live_store, novig=novig)
    eng.kalshi.balance_watch = novig_watch("1.00", NOW - multi_venue.NOVIG_BALANCE_MAX_AGE * 2)
    await run(eng, live_store)
    assert len(novig.created) == 1 and eng.novig_sent[0][0] == NOW


async def test_every_book_short_of_funds_is_a_skip_that_says_so(live_store):
    arm(live_store)
    seed_best(live_store, alternatives=[KALSHI_ALT])
    novig, kalshi = FakeNovig(), FakeTrader(balance="0.20")
    eng = engine(live_store, kalshi=kalshi, novig=novig)
    eng.kalshi.balance_watch = novig_watch("0.00")
    summary = await run(eng, live_store)
    assert novig.created == [] and kalshi.created == []
    reason = summary["skipped"][0]["reason"]
    assert reason.startswith("no qualifying venue has the funds or the price")
    assert (
        "novig: Novig subaccount" in reason
        and "kalshi: Kalshi exchange shard 0 holds $0.20" in reason
    )
    assert live_rows(live_store)[0]["status"] == "skipped" and armed(live_store)


async def test_an_unreadable_balance_is_a_skip_not_a_fallback(live_store):
    arm(live_store)
    seed_best(
        live_store,
        venue="prophetx",
        ask="0.48780488",
        ev="0.0322",
        fee="0.01",
        alternatives=[KALSHI_ALT],
    )
    prophetx, kalshi = FakeProphetX(), FakeTrader()
    prophetx.funds = VenueError("timeout")
    summary = await run(engine(live_store, kalshi=kalshi, prophetx=prophetx), live_store)
    assert prophetx.created == [] and kalshi.created == []
    assert "could not read the ProphetX balance" in summary["skipped"][0]["reason"]


@pytest.mark.start_window
async def test_real_money_never_bets_an_event_more_than_three_days_ahead(live_store):
    arm(live_store)
    trade_id = seed_best(live_store)
    with db.session_scope(live_store) as session:
        trade = session.get(DemoTradeRow, trade_id)
        event = session.get(EventRow, trade.event_id)
        event.scheduled_start = NOW + timedelta(days=3, hours=1)
    novig = FakeNovig()
    summary = await run(engine(live_store, novig=novig), live_store)
    assert novig.created == []
    assert summary["skipped"][0]["reason"] == "event starts more than 3 days ahead"
