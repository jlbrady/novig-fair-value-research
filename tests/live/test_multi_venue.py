"""Multi-venue live mirror of ssd-paper-ev-best (built, not live). No network: every venue is
a fake. Pins best-+EV selection across enabled venues, the pre-send fallback, the shared risk
book, and the send/confirm/disarm rules on Novig and ProphetX."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from nfr.live import control, multi_venue
from nfr.live import novig_trader as nv
from nfr.live import prophetx_trader as px
from nfr.live.executor import Executor
from nfr.live.venue import VenueError, VenueRefusal
from nfr.paper_best import BEST_STRATEGY_ID
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow, LiveOrderRow, MarketRow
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


class FakeNovig:
    def __init__(self):
        self.created, self.books, self.answers, self.states = [], {}, [], []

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

    async def order(self, order_id):
        state = self.states.pop(0) if self.states else {"status": "FILLED", "remaining": 0}
        if isinstance(state, Exception):
            raise state
        qty = self.created[-1]["qty"]
        return nv.parse_order(
            {"orderId": order_id, "qty": qty, "price": self.created[-1]["price"], **state}
        )


class FakeProphetX:
    def __init__(self):
        self.created, self.states = [], []

    async def create_order(self, order):
        self.created.append(order.body())
        return px.parse_order({"data": {"order": {"order_id": "px-1", "status": "inactive"}}})

    async def order(self, order_id):
        state = (
            self.states.pop(0)
            if self.states
            else {"status": "open", "filled_quantity": 1, "open_quantity": 0}
        )
        if isinstance(state, Exception):
            raise state
        return px.parse_order({"data": {"order_id": order_id, **state}})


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
        trade.entry_alternatives = list(alternatives)
    return trade_id


def engine(url, *, environ=ALL, kalshi=None, novig=None, prophetx=None):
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
