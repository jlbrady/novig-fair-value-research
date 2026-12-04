"""Integration tests: the executor against a real SQLite store and a fake Kalshi.

Each test seeds paper trades exactly as the runner writes them and runs executor cycles.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from nfr.live import control, limits
from nfr.live.executor import Executor, client_order_id, settle_row
from nfr.live.venue import VenueError
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow, LiveOrderRow
from tests.live.conftest import ENABLED, NOW, FakeTrader, arm, armed, seed_signal

D = Decimal


def executor(url, trader, environ=ENABLED, **kw):
    return Executor(trader=trader, database_url=url, environ=dict(environ), **kw)


def orders(url):
    with db.session_scope(url) as session:
        return list(session.scalars(select(LiveOrderRow).order_by(LiveOrderRow.submitted_at)))


def heartbeat(url):
    with db.session_scope(url) as session:
        return control.read_heartbeat(session)


def realize(url, pnl, settled_at=NOW - timedelta(hours=1)):
    """A settled live position with the given net P&L (for daily-loss tests)."""

    trade = seed_signal(url, created_at=settled_at - timedelta(hours=5))
    with db.session_scope(url) as session:
        session.add(
            LiveOrderRow(
                live_order_id=f"live_{trade}",
                client_order_id=client_order_id(trade),
                demo_trade_id=trade,
                strategy_id="ssd-paper-ev",
                strategy_version="x",
                venue_ticker=f"T-{trade}",
                game_key=f"G:{trade}",
                event_id="evt_x",
                market_id="mkt_x",
                selection="HOME",
                contract_side="yes",
                book_side="bid",
                order_price=D("0.5"),
                contract_price=D("0.5"),
                requested_count=D(20),
                max_cost=D(10),
                scheduled_start=settled_at - timedelta(hours=3),
                signal_opened_at=settled_at - timedelta(hours=5),
                signal_age_seconds=D(1),
                status="filled",
                submitted_at=settled_at - timedelta(hours=5),
                filled_count=D(20),
                fill_cost=D(10),
                fees=D(0),
                fills_reconciled=True,
                position_status="settled",
                net_pnl=D(pnl),
                settled_at=settled_at,
            )
        )


# -- gates ----------------------------------------------------------------------------------


async def test_without_the_server_switch_nothing_is_sent(live_store, trader):
    arm(live_store)
    seed_signal(live_store)
    for env in ({}, {"LIVE_EXECUTION_ENABLED": "0"}, {"LIVE_EXECUTION_ENABLED": "true"}):
        summary = await executor(live_store, trader, env).cycle(NOW)
        assert summary["status"] == "disabled"
    assert trader.created == [] and orders(live_store) == []
    assert heartbeat(live_store)["server_switch"] is False


async def test_without_a_trade_key_nothing_is_sent(live_store):
    arm(live_store)
    seed_signal(live_store)
    summary = await executor(live_store, None, key_problem="trade key not configured").cycle(NOW)
    assert summary["status"] == "no_key"
    beat = heartbeat(live_store)
    assert beat["trade_key_loaded"] is False and "not configured" in beat["trade_key_problem"]


async def test_disarmed_by_default_nothing_is_sent(live_store, trader):
    seed_signal(live_store)
    summary = await executor(live_store, trader).cycle(NOW)
    assert summary["status"] == "disarmed"
    assert trader.created == [] and orders(live_store) == []


async def test_disarming_stops_new_orders_immediately(live_store, trader):
    arm(live_store)
    with db.session_scope(live_store) as session:
        control.disarm(session, actor="website", reason="stop", now=NOW - timedelta(seconds=1))
    seed_signal(live_store)
    assert (await executor(live_store, trader).cycle(NOW))["status"] == "disarmed"
    assert trader.created == []


# -- the happy path -------------------------------------------------------------------------


async def test_an_armed_executor_mirrors_a_fresh_yes_signal(live_store, trader):
    arm(live_store)
    trade = seed_signal(live_store, price="0.4300")
    summary = await executor(live_store, trader).cycle(NOW)

    assert summary["status"] == "armed" and len(summary["orders"]) == 1
    [sent] = trader.created
    body = sent.body()
    assert body["side"] == "bid" and body["price"] == "0.4300" and body["count"] == "2.00"
    assert body["client_order_id"] == client_order_id(trade)
    [row] = orders(live_store)
    assert row.demo_trade_id == trade
    assert row.status == "filled" and row.position_status == "open"
    assert row.filled_count == 2 and row.max_cost == D("0.86")
    assert row.fill_cost == D("0.86")  # conservative until reconciled
    assert row.max_cost <= limits.LIVE_STAKE
    assert row.fills_reconciled is False
    assert ("balances",) in trader.reads


@pytest.mark.production_stake
async def test_a_production_order_sends_what_ten_dollars_buys(live_store, trader):
    arm(live_store)
    seed_signal(live_store, price="0.4300")
    await executor(live_store, trader).cycle(NOW)

    [sent] = trader.created
    body = sent.body()
    assert body["side"] == "bid" and body["price"] == "0.4300" and body["count"] == "23.00"
    [row] = orders(live_store)
    assert row.status == "filled" and row.filled_count == 23
    assert row.max_cost == D("9.89") and row.max_cost <= D("10.00") == limits.LIVE_STAKE


async def test_a_no_selection_sells_yes_at_the_complement(live_store, trader):
    arm(live_store)
    seed_signal(live_store, selection="AWAY", yes_side="HOME", price="0.3800")
    await executor(live_store, trader).cycle(NOW)
    body = trader.created[0].body()
    assert body["side"] == "ask" and body["price"] == "0.6200" and body["count"] == "2.00"
    assert orders(live_store)[0].contract_side == "no"


@pytest.mark.parametrize(
    ("selection", "yes_side", "side"),
    [
        ("OVER", "OVER", "yes"),
        ("UNDER", "OVER", "no"),
        ("DRAW", "DRAW", "yes"),
        ("NOT_DRAW", "DRAW", "no"),
        ("NOT_HOME", "HOME", "no"),
        ("HOME", "HOME", "yes"),
    ],
)
async def test_every_market_shape_maps_to_the_right_contract(
    live_store, trader, selection, yes_side, side
):
    arm(live_store)
    seed_signal(live_store, selection=selection, yes_side=yes_side)
    await executor(live_store, trader).cycle(NOW)
    assert trader.created[0].contract_side == side


async def test_an_unmappable_selection_is_skipped_not_guessed(live_store, trader):
    arm(live_store)
    seed_signal(live_store, selection="AWAY", yes_side=None)
    await executor(live_store, trader).cycle(NOW)
    assert trader.created == []
    [row] = orders(live_store)
    assert row.status == "skipped" and "does not map" in row.error


async def test_a_signal_is_sent_once_however_many_cycles_run(live_store, trader):
    arm(live_store)
    seed_signal(live_store)
    run = executor(live_store, trader)
    for seconds in range(0, 25, 5):
        await run.cycle(NOW + timedelta(seconds=seconds))
    # A restarted executor process sees the same store.
    await executor(live_store, trader).cycle(NOW + timedelta(seconds=26))
    assert len(trader.created) == 1 and len(orders(live_store)) == 1


async def test_a_no_fill_holds_no_position(live_store, trader):
    arm(live_store)
    seed_signal(live_store)
    trader.responses = [{"order_id": "o1", "fill_count": "0.00", "remaining_count": "0.00"}]
    await executor(live_store, trader).cycle(NOW)
    [row] = orders(live_store)
    assert row.status == "no_fill" and row.position_status == "none"


async def test_a_partial_fill_is_recorded_as_partial(live_store, trader):
    arm(live_store)
    seed_signal(live_store, price="0.1000")  # $1 buys 10 contracts
    trader.responses = [{"order_id": "o1", "fill_count": "7.00"}]
    await executor(live_store, trader).cycle(NOW)
    [row] = orders(live_store)
    assert row.requested_count == 10
    assert row.status == "partial" and row.filled_count == 7 and row.position_status == "open"


# -- signal selection -----------------------------------------------------------------------


async def test_signals_from_before_arming_are_never_replayed(live_store, trader):
    seed_signal(live_store, created_at=NOW - timedelta(seconds=10))
    arm(live_store, at=NOW - timedelta(seconds=5))
    await executor(live_store, trader).cycle(NOW)
    assert trader.created == [] and orders(live_store) == []


async def test_stale_signals_are_never_executed_late(live_store, trader):
    arm(live_store, at=NOW - timedelta(hours=1))
    seed_signal(live_store, created_at=NOW - timedelta(seconds=31))
    await executor(live_store, trader).cycle(NOW)
    assert trader.created == []


async def test_an_old_scan_is_skipped_even_if_just_written(live_store, trader):
    arm(live_store)
    seed_signal(live_store, opened_at=NOW - timedelta(seconds=150))
    await executor(live_store, trader).cycle(NOW)
    assert trader.created == []
    assert "scan is 150s old" in orders(live_store)[0].error


async def test_a_started_event_is_skipped(live_store, trader):
    arm(live_store)
    seed_signal(live_store, start=NOW - timedelta(minutes=1))
    await executor(live_store, trader).cycle(NOW)
    assert trader.created == [] and orders(live_store)[0].error == "event has started"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"strategy_id": "ssd-paper-maker"},
        {"status": "won"},
        {"entry_audit": "withdrawn_reference_line"},
        {"environment": "synthetic"},
    ],
)
async def test_only_clean_open_live_taker_signals_are_mirrored(live_store, trader, kwargs):
    arm(live_store)
    seed_signal(live_store, **kwargs)
    await executor(live_store, trader).cycle(NOW)
    assert trader.created == [] and orders(live_store) == []


async def test_a_non_positive_paper_edge_is_skipped(live_store, trader):
    arm(live_store)
    seed_signal(live_store, expected="0")
    await executor(live_store, trader).cycle(NOW)
    assert trader.created == []


async def test_a_ticker_less_market_is_skipped(live_store, trader):
    arm(live_store)
    seed_signal(live_store, ticker="")
    await executor(live_store, trader).cycle(NOW)
    assert trader.created == [] and "no Kalshi ticker" in orders(live_store)[0].error


async def test_best_expected_profit_goes_first(live_store, trader):
    arm(live_store)
    low = seed_signal(live_store, expected="0.01")
    high = seed_signal(live_store, expected="0.09")
    run = executor(live_store, trader)
    await run.cycle(NOW)
    await run.cycle(NOW + timedelta(seconds=5))
    sent = [o.client_order_id for o in trader.created]
    assert sent == [client_order_id(high), client_order_id(low)]


# -- hard limits ----------------------------------------------------------------------------


async def test_one_position_per_game(live_store, trader):
    arm(live_store)
    seed_signal(live_store, game="26DEC05LALBOS", ticker="KXNBAGAME-26DEC05LALBOS-LAL")
    seed_signal(live_store, game="26DEC05LALBOS", ticker="KXNBASPREAD-26DEC05LALBOS-LAL5")
    run = executor(live_store, trader)
    await run.cycle(NOW)
    await run.cycle(NOW + timedelta(seconds=5))
    assert len(trader.created) == 1
    skipped = [row for row in orders(live_store) if row.status == "skipped"]
    assert len(skipped) == 1 and "already holding" in skipped[0].error


async def test_the_open_position_cap(live_store, trader, monkeypatch):
    monkeypatch.setattr(limits, "LIVE_MAX_OPEN_POSITIONS", 2)
    arm(live_store)
    for _ in range(3):
        seed_signal(live_store)
    run = executor(live_store, trader)
    for step in range(4):
        await run.cycle(NOW + timedelta(seconds=step * 5))
    assert len(trader.created) == 2
    skipped = next(r for r in orders(live_store) if r.status == "skipped")
    assert "open positions" in skipped.error


async def test_fifty_real_open_positions_block_the_fifty_first(live_store, trader):
    arm(live_store, at=NOW - timedelta(hours=2))
    run = executor(live_store, trader)
    for step in range(52):
        at = NOW + timedelta(seconds=step * 5)
        seed_signal(live_store, created_at=at - timedelta(seconds=1))
        await run.cycle(at)
    assert len(trader.created) == 50
    rows = orders(live_store)
    assert sum(r.position_status == "open" for r in rows) == 50
    skipped = [r for r in rows if r.status == "skipped"]
    assert skipped and all("50 open positions" in r.error for r in skipped)
    assert armed(live_store)


async def test_daily_loss_limit_blocks_and_yesterday_does_not_count(live_store, trader):
    arm(live_store)
    realize(live_store, "-99.50")
    realize(live_store, "-500", settled_at=NOW - timedelta(days=1))
    seed_signal(live_store)
    await executor(live_store, trader).cycle(NOW)
    assert trader.created == []
    skipped = [r for r in orders(live_store) if r.status == "skipped"]
    assert "daily limit" in skipped[0].error


async def test_daily_loss_resets_at_midnight_utc(live_store, trader):
    arm(live_store, at=NOW - timedelta(days=2))
    realize(live_store, "-100", settled_at=NOW.replace(hour=0, minute=0) - timedelta(seconds=1))
    seed_signal(live_store)
    await executor(live_store, trader).cycle(NOW)
    assert len(trader.created) == 1


async def test_the_daily_limit_nets_wins_and_losses_within_the_day(live_store, trader):
    arm(live_store)
    realize(live_store, "+300")
    realize(live_store, "-95")
    seed_signal(live_store)
    await executor(live_store, trader).cycle(NOW)
    # The limit judges the day's net realized P&L (+205 here), not each losing trade.
    assert len(trader.created) == 1


async def test_insufficient_balance_blocks(live_store):
    trader = FakeTrader(balance="0.40")
    arm(live_store)
    seed_signal(live_store)
    await executor(live_store, trader).cycle(NOW)
    assert trader.created == [] and "holds $0.40" in orders(live_store)[0].error


async def test_no_balance_read_means_no_orders(live_store, trader):
    trader.balance_error = VenueError("GET /portfolio/balance: HTTP 500", status=500)
    arm(live_store)
    seed_signal(live_store)
    await executor(live_store, trader).cycle(NOW)
    assert trader.created == [] and orders(live_store) == []


async def test_one_order_in_flight_until_its_fills_are_confirmed(live_store, trader):
    arm(live_store)
    for _ in range(3):
        seed_signal(live_store)
    run = executor(live_store, trader)
    first = await run.cycle(NOW)
    assert len(trader.created) == 1 and len(first["orders"]) == 1
    # The other two signals wait (no row written), then go one per confirmed cycle.
    assert len(orders(live_store)) == 1
    await run.cycle(NOW + timedelta(seconds=5))
    await run.cycle(NOW + timedelta(seconds=10))
    assert len(trader.created) == 3
    assert all(row.fills_reconciled for row in orders(live_store)[:2])


async def test_unconfirmed_fills_hold_every_further_order(live_store):
    trader = FakeTrader(auto_confirm=False)
    arm(live_store)
    seed_signal(live_store)
    seed_signal(live_store)
    run = executor(live_store, trader)
    await run.cycle(NOW)
    summary = await run.cycle(NOW + timedelta(seconds=5))
    assert len(trader.created) == 1 and summary["deferred"] == 1


async def test_fills_never_confirmed_disarm(live_store):
    trader = FakeTrader(auto_confirm=False)
    arm(live_store)
    seed_signal(live_store)
    run = executor(live_store, trader)
    await run.cycle(NOW)
    await run.cycle(NOW + timedelta(seconds=60))
    assert armed(live_store)
    await run.cycle(NOW + timedelta(seconds=limits.LIVE_FILL_CONFIRM_SECONDS + 1))
    assert not armed(live_store)
    await run.cycle(NOW + timedelta(seconds=limits.LIVE_FILL_CONFIRM_SECONDS + 6))
    with db.session_scope(live_store) as session:
        auto = [e for e in control.recent_events(session) if e["action"] == "auto_disarm"]
    assert len(auto) == 1  # reported once, not every cycle


async def test_missed_iocs_do_not_hold_the_queue(live_store, trader):
    arm(live_store)
    for _ in range(7):
        seed_signal(live_store)
    trader.responses = [{"order_id": f"miss-{i}", "fill_count": "0.00"} for i in range(7)]
    await executor(live_store, trader).cycle(NOW)
    assert len(trader.created) == limits.LIVE_MAX_ORDERS_PER_CYCLE


async def test_a_disarm_between_orders_stops_the_rest(live_store, trader):
    arm(live_store)
    for _ in range(3):
        seed_signal(live_store)
    original = trader.create_order

    async def disarm_after_first(order):
        result = await original(order)
        with db.session_scope(live_store) as session:
            control.disarm(session, actor="website", reason="owner stop", now=NOW)
        return result

    trader.create_order = disarm_after_first
    run = executor(live_store, trader)
    await run.cycle(NOW)
    await run.cycle(NOW + timedelta(seconds=5))
    assert len(trader.created) == 1


# -- anomalies disarm -----------------------------------------------------------------------


async def test_an_unconfirmed_submission_disarms_and_is_never_resent(live_store, trader):
    arm(live_store)
    seed_signal(live_store)
    seed_signal(live_store)
    trader.responses = [VenueError("order submission failed: ReadTimeout")]
    run = executor(live_store, trader)
    await run.cycle(NOW)
    assert len(trader.created) == 1 and not armed(live_store)
    unknown = [r for r in orders(live_store) if r.status == "unknown"]
    assert len(unknown) == 1
    await run.cycle(NOW + timedelta(seconds=5))
    assert len(trader.created) == 1


async def test_unknown_orders_count_against_the_limits(live_store, trader, monkeypatch):
    monkeypatch.setattr(limits, "LIVE_MAX_OPEN_POSITIONS", 1)
    arm(live_store)
    seed_signal(live_store)
    trader.responses = [VenueError("timeout")]
    await executor(live_store, trader).cycle(NOW)
    with db.session_scope(live_store) as session:
        from nfr.live.executor import risk_snapshot

        assert risk_snapshot(session, NOW).open_positions == 1


@pytest.mark.parametrize("status", [401, 403])
async def test_a_refused_key_disarms(live_store, trader, status):
    arm(live_store)
    seed_signal(live_store)
    trader.responses = [VenueError("unauthorized", status=status)]
    await executor(live_store, trader).cycle(NOW)
    assert not armed(live_store)
    assert orders(live_store)[0].status == "rejected"


async def test_a_refused_key_on_the_balance_read_disarms(live_store, trader):
    trader.balance_error = VenueError("unauthorized", status=401)
    arm(live_store)
    seed_signal(live_store)
    await executor(live_store, trader).cycle(NOW)
    assert not armed(live_store) and trader.created == []


async def test_three_rejections_in_a_row_disarm(live_store, trader):
    arm(live_store)
    for _ in range(4):
        seed_signal(live_store)
    trader.responses = [VenueError("bad", status=400) for _ in range(4)]
    await executor(live_store, trader).cycle(NOW)
    assert len(trader.created) == 3
    assert not armed(live_store)
    with db.session_scope(live_store) as session:
        assert control.recent_events(session)[0]["action"] == "auto_disarm"


async def test_a_success_resets_the_rejection_streak(live_store, trader):
    arm(live_store)
    for _ in range(5):
        seed_signal(live_store)
    trader.responses = [
        VenueError("bad", status=400),
        VenueError("bad", status=400),
        {"order_id": "ok", "fill_count": "1"},
        VenueError("bad", status=400),
        VenueError("bad", status=400),
    ]
    run = executor(live_store, trader)
    await run.cycle(NOW)
    assert len(trader.created) == 3  # the fill waits for confirmation
    await run.cycle(NOW + timedelta(seconds=5))
    assert armed(live_store) and len(trader.created) == 5


async def test_an_overfill_disarms(live_store, trader):
    arm(live_store)
    seed_signal(live_store)
    seed_signal(live_store)
    trader.responses = [{"order_id": "o1", "fill_count": "999.00"}]
    await executor(live_store, trader).cycle(NOW)
    assert not armed(live_store) and len(trader.created) == 1


# -- reconciliation -------------------------------------------------------------------------


def fill(order_id, count, yes, no, fee="0.07"):
    return {
        "fill_id": f"f-{order_id}-{count}",
        "order_id": order_id,
        "count_fp": count,
        "yes_price_dollars": yes,
        "no_price_dollars": no,
        "fee_cost": fee,
    }


async def test_fills_replace_the_conservative_cost_with_the_real_one(live_store, trader):
    arm(live_store)
    seed_signal(live_store, price="0.5000")
    run = executor(live_store, trader)
    await run.cycle(NOW)
    [row] = orders(live_store)
    trader.fills_by_order[row.venue_order_id] = [
        fill(row.venue_order_id, "1.00", "0.4800", "0.5200", "0.01"),
        fill(row.venue_order_id, "1.00", "0.5000", "0.5000", "0.01"),
    ]
    trader.position_list = [{"ticker": row.venue_ticker, "position_fp": "2.00"}]
    await run.cycle(NOW + timedelta(seconds=5))
    [row] = orders(live_store)
    assert row.fills_reconciled and row.filled_count == 2
    assert row.fill_cost == D("0.98") and row.fees == D("0.02")
    assert armed(live_store)


async def test_no_side_costs_use_the_no_price(live_store, trader):
    arm(live_store)
    seed_signal(live_store, selection="AWAY", price="0.4000")
    run = executor(live_store, trader)
    await run.cycle(NOW)
    [row] = orders(live_store)
    trader.fills_by_order[row.venue_order_id] = [
        fill(row.venue_order_id, "2.00", "0.6100", "0.3900")
    ]
    trader.position_list = [{"ticker": row.venue_ticker, "position_fp": "-2.00"}]
    await run.cycle(NOW + timedelta(seconds=5))
    [row] = orders(live_store)
    assert row.fill_cost == D("0.78") and armed(live_store)


async def test_a_position_on_the_wrong_side_disarms(live_store, trader):
    arm(live_store)
    seed_signal(live_store, selection="AWAY", price="0.4000")
    run = executor(live_store, trader)
    await run.cycle(NOW)
    [row] = orders(live_store)
    trader.fills_by_order[row.venue_order_id] = [
        fill(row.venue_order_id, "2.00", "0.6000", "0.4000")
    ]
    trader.position_list = [{"ticker": row.venue_ticker, "position_fp": "2.00"}]  # YES!
    await run.cycle(NOW + timedelta(seconds=5))
    assert not armed(live_store)
    assert "wrong way" in orders(live_store)[0].error


async def test_fills_costing_more_than_the_cap_disarm(live_store, trader):
    arm(live_store)
    seed_signal(live_store, price="0.5000")
    run = executor(live_store, trader)
    await run.cycle(NOW)
    [row] = orders(live_store)
    trader.fills_by_order[row.venue_order_id] = [
        fill(row.venue_order_id, "2.00", "0.5500", "0.4500")
    ]
    await run.cycle(NOW + timedelta(seconds=5))
    assert not armed(live_store) and "above the order's cap" in orders(live_store)[0].error


async def test_lagging_fills_are_retried_next_cycle(live_store):
    trader = FakeTrader(auto_confirm=False)
    arm(live_store)
    seed_signal(live_store)
    run = executor(live_store, trader)
    await run.cycle(NOW)
    await run.cycle(NOW + timedelta(seconds=5))
    assert orders(live_store)[0].fills_reconciled is False


async def test_an_unknown_order_found_at_the_venue_is_resolved(live_store, trader):
    arm(live_store)
    seed_signal(live_store)
    trader.responses = [VenueError("timeout")]
    run = executor(live_store, trader)
    await run.cycle(NOW)
    [row] = orders(live_store)
    trader.orders_by_ticker[row.venue_ticker] = [
        {"order_id": "late-1", "client_order_id": row.client_order_id}
    ]
    trader.fills_by_order["late-1"] = [fill("late-1", "2.00", "0.5000", "0.5000")]
    trader.position_list = [{"ticker": row.venue_ticker, "position_fp": "2.00"}]
    await run.cycle(NOW + timedelta(seconds=5))
    [row] = orders(live_store)
    assert row.status == "filled" and row.venue_order_id == "late-1"
    assert row.position_status == "open" and row.fills_reconciled
    assert not armed(live_store)  # still waits for the owner


async def test_an_unknown_order_never_found_becomes_no_fill(live_store, trader):
    arm(live_store)
    seed_signal(live_store)
    trader.responses = [VenueError("timeout")]
    run = executor(live_store, trader)
    await run.cycle(NOW)
    await run.cycle(NOW + timedelta(seconds=60))
    assert orders(live_store)[0].status == "unknown"
    await run.cycle(NOW + timedelta(seconds=121))
    [row] = orders(live_store)
    assert row.status == "no_fill" and row.position_status == "none"


# -- settlement -----------------------------------------------------------------------------


def finalized(result, ts="2026-12-05T23:30:00Z", **extra):
    return {"status": "finalized", "result": result, "settlement_ts": ts, **extra}


@pytest.mark.parametrize(
    ("side", "result", "pnl"),
    [
        ("HOME", "yes", "0.98"),  # 2 * 1 - 1.00 - 0.02
        ("HOME", "no", "-1.02"),
        ("AWAY", "no", "0.98"),
        ("AWAY", "yes", "-1.02"),
    ],
)
async def test_settlement_books_real_pnl(live_store, trader, side, result, pnl):
    arm(live_store)
    seed_signal(live_store, selection=side, start=NOW + timedelta(minutes=30))
    run = executor(live_store, trader)
    await run.cycle(NOW)
    [row] = orders(live_store)
    yes, no = ("0.5000", "0.5000")
    trader.fills_by_order[row.venue_order_id] = [fill(row.venue_order_id, "2.00", yes, no, "0.02")]
    await run.cycle(NOW + timedelta(seconds=5))
    trader.markets[row.venue_ticker] = finalized(result)
    await run.cycle(NOW + timedelta(hours=6))
    [row] = orders(live_store)
    assert row.position_status == "settled" and row.net_pnl == D(pnl)
    assert row.market_result == result


def test_scalar_settlement_pays_the_fraction():
    row = LiveOrderRow(
        contract_side="no",
        filled_count=D(10),
        fill_cost=D(4),
        fees=D("0.1"),
        scheduled_start=NOW,
    )
    assert settle_row(row, finalized("scalar", settlement_value_dollars="0.30"), NOW) == 1
    assert row.payout == D("7.0") and row.net_pnl == D("2.9")


def test_a_closed_market_without_result_becomes_unresolved_after_48h():
    row = LiveOrderRow(
        contract_side="yes",
        filled_count=D(10),
        fill_cost=D(5),
        fees=D(0),
        scheduled_start=NOW,
        position_status="open",
    )
    closed = {"status": "closed", "result": ""}
    assert settle_row(row, closed, NOW + timedelta(hours=47)) == 0
    assert settle_row(row, closed, NOW + timedelta(hours=49)) == 1
    assert row.position_status == "unresolved" and row.net_pnl is None


async def test_a_settled_loss_feeds_the_daily_limit(live_store, trader):
    arm(live_store)
    realize(live_store, "-99.00")
    seed_signal(live_store, price="0.5000")
    await executor(live_store, trader).cycle(NOW)
    assert len(trader.created) == 1  # exactly $100 if it loses: allowed
    seed_signal(live_store, created_at=NOW + timedelta(seconds=1), price="0.5000")
    realize(live_store, "-0.01")
    await executor(live_store, trader).cycle(NOW + timedelta(seconds=3))
    assert len(trader.created) == 1


# -- paper is untouched ---------------------------------------------------------------------


async def test_the_executor_never_writes_paper_trades(live_store, trader):
    arm(live_store)
    ids = [seed_signal(live_store) for _ in range(3)]
    with db.session_scope(live_store) as session:
        before = {
            t.demo_trade_id: (t.status, t.updated_at) for t in session.scalars(select(DemoTradeRow))
        }
    run = executor(live_store, trader)
    for step in range(3):
        await run.cycle(NOW + timedelta(seconds=step * 5))
    with db.session_scope(live_store) as session:
        after = {
            t.demo_trade_id: (t.status, t.updated_at) for t in session.scalars(select(DemoTradeRow))
        }
    assert before == after and set(ids) <= set(after)


async def test_the_heartbeat_reports_what_the_dashboard_needs(live_store, trader):
    arm(live_store)
    seed_signal(live_store)
    await executor(live_store, trader).cycle(NOW)
    beat = heartbeat(live_store)
    assert beat["status"] == "armed" and beat["server_switch"] and beat["trade_key_loaded"]
    assert beat["open_positions"] == 1 and beat["last_cycle"]["orders"] == 1
    assert beat["balance"] == "1000.00"
    assert beat["at"].startswith("2026-12-05T18:00:00")


async def test_a_yes_order_that_left_a_no_position_disarms(live_store, trader):
    arm(live_store)
    seed_signal(live_store, selection="HOME", price="0.5000")
    run = executor(live_store, trader)
    await run.cycle(NOW)
    [row] = orders(live_store)
    trader.fills_by_order[row.venue_order_id] = [
        fill(row.venue_order_id, "2.00", "0.5000", "0.5000")
    ]
    trader.position_list = [{"ticker": row.venue_ticker, "position_fp": "-2.00"}]
    await run.cycle(NOW + timedelta(seconds=5))
    assert not armed(live_store) and "wrong way" in orders(live_store)[0].error


async def test_a_flat_position_after_a_fill_disarms(live_store, trader):
    arm(live_store)
    seed_signal(live_store, selection="HOME", price="0.5000")
    run = executor(live_store, trader)
    await run.cycle(NOW)
    [row] = orders(live_store)
    trader.fills_by_order[row.venue_order_id] = [
        fill(row.venue_order_id, "2.00", "0.5000", "0.5000")
    ]
    trader.position_list = [{"ticker": row.venue_ticker, "position_fp": "0.00"}]
    await run.cycle(NOW + timedelta(seconds=5))
    assert not armed(live_store)


# -- fees at the live size ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("price", "count", "paper_fee", "expected"),
    [
        # 1 contract at 0.50, 7% rate: 1.75c, debit 0.5175 -> 0.52: 2c charged.
        ("0.5000", 1, "0.0175", "0.02"),
        # 2 contracts at 0.50: 3.5c -> debit 1.035 -> 1.04: 2c each.
        ("0.5000", 2, "0.0175", "0.02"),
        # 2 contracts at 0.43, 7%: 3.43c -> debit 0.8943 -> 0.90: 2c each.
        ("0.4300", 2, "0.0172", "0.02"),
        # 10 contracts at 0.10, 7%: 6.3c -> debit 1.063 -> 1.07: 0.7c each.
        ("0.1000", 10, "0.0063", "0.007"),
        # A fee-free market still pays the cent rounding of a sub-cent price.
        ("0.4350", 1, "0", "0.005"),
    ],
)
def test_live_fee_is_kalshis_rounded_fee_at_the_live_size(price, count, paper_fee, expected):
    from nfr.live.executor import live_fee_per_contract

    assert live_fee_per_contract(D(price), D(count), D(paper_fee)) == D(expected)


@pytest.mark.parametrize("paper_fee", [None, "-0.01"])
def test_live_fee_needs_fee_evidence(paper_fee):
    from nfr.live.executor import live_fee_per_contract

    fee = None if paper_fee is None else D(paper_fee)
    assert live_fee_per_contract(D("0.5"), D(2), fee) is None


async def test_a_paper_edge_eaten_by_the_live_fee_is_skipped(live_store, trader):
    arm(live_store)
    # Paper: +0.2c after a 1.75c fee at its $10 size. Live, 2 contracts: the fee rounds to 2c
    # each, so the edge is -0.05c. Skipped, with the reason recorded.
    seed_signal(live_store, price="0.5000", expected="0.0020", fee="0.0175")
    await executor(live_store, trader).cycle(NOW)
    assert trader.created == []
    [row] = orders(live_store)
    assert row.status == "skipped" and "after the 0.0200 fee at 2 contract(s)" in row.error


async def test_a_paper_edge_that_survives_the_live_fee_is_sent(live_store, trader):
    arm(live_store)
    seed_signal(live_store, price="0.5000", expected="0.0030", fee="0.0175")
    await executor(live_store, trader).cycle(NOW)
    assert len(trader.created) == 1
    [row] = orders(live_store)
    # The live order records its own expected profit: 0.30 + 1.75 - 2.00 = 0.05c.
    assert row.expected_profit_per_contract == D("0.0005")


@pytest.mark.parametrize(("expected", "fee"), [(None, "0.01"), ("0.03", None)])
async def test_signals_without_profit_or_fee_evidence_are_skipped(
    live_store, trader, expected, fee
):
    arm(live_store)
    seed_signal(live_store, expected=expected, fee=fee)
    await executor(live_store, trader).cycle(NOW)
    assert trader.created == [] and orders(live_store)[0].status == "skipped"


# -- exchange shards (2026-12-01 incident: $25 on shard 0, NBA market on shard 3) -----------


async def test_an_unfunded_market_shard_is_skipped_not_sent(live_store, trader):
    """Replays the first live order: enough money in total, none on the market's shard."""

    arm(live_store)
    ticker = "KXNBATOTAL-26DEC01INDCLE-240"
    seed_signal(live_store, ticker=ticker, price="0.4700")
    trader.shard_balances = {0: D("25.0000"), 1: D(0), 2: D(0), 3: D(0)}
    trader.market_shards[ticker] = 3
    run = executor(live_store, trader)
    await run.cycle(NOW)
    assert trader.created == []  # never sent, so Kalshi never rejects it
    [row] = orders(live_store)
    assert row.status == "skipped"
    assert "shard 3 holds $0" in row.error and "exchange-indexes" in row.error
    assert run.consecutive_errors == 0 and armed(live_store)
    assert heartbeat(live_store)["balances_by_shard"] == {
        "0": "25.0000",
        "1": "0",
        "2": "0",
        "3": "0",
    }


async def test_shard_skips_never_trip_the_automatic_stop(live_store, trader):
    arm(live_store)
    trader.shard_balances = {0: D("25"), 3: D(0)}
    run = executor(live_store, trader)
    for step in range(5):
        ticker = f"KXNBAGAME-26DEC05S{step}-HOM"
        trader.market_shards[ticker] = 3
        seed_signal(live_store, ticker=ticker, created_at=NOW + timedelta(seconds=step * 5 - 1))
        await run.cycle(NOW + timedelta(seconds=step * 5))
    assert trader.created == [] and armed(live_store)
    assert all(r.status == "skipped" for r in orders(live_store))


async def test_a_funded_market_shard_is_sent(live_store, trader):
    arm(live_store)
    ticker = "KXNBATOTAL-26DEC01INDCLE-240"
    seed_signal(live_store, ticker=ticker, price="0.4700")
    trader.shard_balances = {0: D("10"), 3: D("15")}
    trader.market_shards[ticker] = 3
    await executor(live_store, trader).cycle(NOW)
    assert len(trader.created) == 1 and ("shard", ticker) in trader.reads


async def test_the_shard_must_also_cover_the_fee(live_store, trader):
    arm(live_store)
    seed_signal(live_store, price="0.5000")  # 2 contracts, $1.00
    trader.shard_balances = {0: D("1.00")}
    await executor(live_store, trader).cycle(NOW)
    assert trader.created == [] and "plus fee" in orders(live_store)[0].error
    seed_signal(live_store, price="0.5000", created_at=NOW + timedelta(seconds=2))
    trader.shard_balances = {0: D("1.02")}
    await executor(live_store, trader).cycle(NOW + timedelta(seconds=5))
    assert len(trader.created) == 1


async def test_a_market_without_a_known_shard_is_skipped(live_store, trader):
    arm(live_store)
    ticker = "KXNBAGAME-26DEC05X-HOM"
    seed_signal(live_store, ticker=ticker)
    trader.market_shards[ticker] = None
    await executor(live_store, trader).cycle(NOW)
    assert trader.created == [] and "no exchange shard" in orders(live_store)[0].error


async def test_without_a_breakdown_the_total_balance_is_used(live_store, trader):
    arm(live_store)
    seed_signal(live_store)
    trader.shard_balances = {}
    await executor(live_store, trader).cycle(NOW)
    assert len(trader.created) == 1
    assert not any(read[0] == "shard" for read in trader.reads)


async def test_the_best_venue_paper_strategy_is_never_mirrored(live_store, trader):
    """ssd-paper-ev-best is paper only on every venue: the executor ignores its trades."""

    arm(live_store)
    seed_signal(live_store, strategy_id="ssd-paper-ev-best")
    await executor(live_store, trader).cycle(NOW)
    assert trader.created == [] and orders(live_store) == []


async def test_a_hung_novig_settlement_never_holds_up_the_trading_cycle(
    live_store, trader, monkeypatch
):
    import asyncio
    import time

    from nfr import paper_best
    from nfr.live import executor as executor_module

    async def hang(*args, **kwargs):
        await asyncio.sleep(3600)

    monkeypatch.setattr(paper_best, "settle_novig_best", hang)
    monkeypatch.setattr(executor_module, "NOVIG_SETTLE_TIMEOUT_SECONDS", 0.05)
    arm(live_store)
    seed_signal(live_store)
    started = time.monotonic()

    class KeyedNovig:
        signer = object()

    summary = await executor(live_store, trader, novig=KeyedNovig()).cycle(NOW)
    assert time.monotonic() - started < 5
    assert summary["status"] == "armed" and len(trader.created) == 1  # it still traded
    assert "novig paper settlement: TimeoutError" in heartbeat(live_store)["last_error"]
