"""Unit tests: the hard real-money limits ($10/order, $100/day, 50 open, 1 per game)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from nfr.live import limits
from nfr.live.limits import OrderRequest, RiskSnapshot, check_order, order_count

D = Decimal


def snap(**kw):
    values = {"open_positions": 0, "realized_pnl_today": D(0)}
    values.update(kw)
    return RiskSnapshot(**values)


def order(price="0.50", count=None, game="KXNBA:G1"):
    price = D(price)
    return OrderRequest(
        ticker="KXNBAGAME-G1-HOM",
        game_key=game,
        contract_price=price,
        count=order_count(price) if count is None else D(count),
    )


@pytest.mark.production_stake
def test_the_owner_limits_are_exactly_as_decided():
    assert limits.LIVE_STAKE == D("10.00")  # owner, 2026-12-04
    assert limits.LIVE_MAX_DAILY_LOSS == D("100.00")
    assert limits.LIVE_MAX_OPEN_POSITIONS == 50
    assert limits.LIVE_MAX_OPEN_PER_GAME == 1


@pytest.mark.parametrize(
    ("price", "expected"),
    [
        ("0.50", 20),
        ("0.01", 1000),
        ("0.99", 10),
        ("0.33", 30),  # 30 * 0.33 = 9.90; 31 would be 10.23
        ("0.3333", 30),
        ("0.0700", 142),
        ("0.6100", 16),  # 16 * 0.61 = 9.76
    ],
)
def test_order_count_is_the_most_whole_contracts_within_the_stake(price, expected):
    stake = D("10.00")
    count = order_count(D(price), stake)
    assert count == expected
    assert count * D(price) <= stake
    assert (count + 1) * D(price) > stake


@pytest.mark.parametrize(
    ("price", "expected"),
    [("0.50", 2), ("0.43", 2), ("0.34", 2), ("0.33", 3), ("0.51", 1), ("0.99", 1), ("0.01", 100)],
)
def test_trial_orders_buy_what_one_dollar_buys(price, expected):
    count = order_count(D(price))
    assert count == expected
    assert count * D(price) <= D("1.00") < (count + 1) * D(price)


@pytest.mark.parametrize("price", ["0", "1", "-0.1", "1.5"])
def test_order_count_refuses_prices_outside_the_unit_interval(price):
    with pytest.raises(ValueError):
        order_count(D(price))


def test_a_clean_order_passes():
    assert check_order(snap(), order()) is None


def test_order_cost_never_exceeds_the_bet_size():
    reason = check_order(snap(), order("0.50", count=3))
    assert reason and "exceeds the $1.00 bet size" in reason
    assert check_order(snap(), order("0.50", count=2)) is None
    assert check_order(snap(), order("0.50", count=20)) is not None  # the old $10 size


@pytest.mark.parametrize("count", ["0", "0.5"])
def test_zero_or_fractional_counts_are_refused(count):
    assert check_order(snap(), order(count=count)) is not None


def test_the_fiftieth_open_position_blocks_the_next():
    assert check_order(snap(open_positions=49), order()) is None
    reason = check_order(snap(open_positions=50), order())
    assert reason and "50 open positions" in reason
    assert check_order(snap(open_positions=75), order()) is not None


def test_one_position_per_game():
    held = snap(open_game_keys=frozenset({"KXNBA:G1"}))
    assert "already holding" in check_order(held, order(game="KXNBA:G1"))
    assert check_order(held, order(game="KXNBA:G2")) is None
    assert check_order(held, order(game=None)) is None


@pytest.mark.parametrize(
    ("realized", "allowed"),
    [
        ("0", True),
        ("50", True),
        ("-95", True),
        ("-98.99", True),  # 98.99 + 1 = 99.99
        ("-99", True),  # exactly 100: allowed (limit is inclusive)
        ("-99.01", False),
        ("-100", False),
        ("-250", False),
    ],
)
def test_daily_loss_counts_realized_loss_plus_this_order_could_lose(realized, allowed):
    reason = check_order(snap(realized_pnl_today=D(realized)), order("0.50"))
    assert (reason is None) is allowed, reason


def test_the_limit_is_on_the_days_net_realized_pnl():
    # A day that is up has no realized loss; the cap bites when net P&L reaches -$100.
    assert snap(realized_pnl_today=D(500)).realized_loss_today == 0
    assert snap(realized_pnl_today=D(-40)).realized_loss_today == 40
    assert check_order(snap(realized_pnl_today=D(500)), order()) is None


def test_a_reached_daily_limit_says_when_it_resets():
    reason = check_order(snap(realized_pnl_today=D(-100)), order())
    assert "daily loss limit reached" in reason and "00:00 UTC" in reason


def test_a_small_order_fits_under_a_nearly_used_budget():
    # $99.50 lost: one contract at 0.50 still fits; the full $1 order does not.
    assert check_order(snap(realized_pnl_today=D("-99.50")), order("0.50", count=1)) is None
    assert check_order(snap(realized_pnl_today=D("-99.50")), order("0.50")) is not None


def test_venue_balance_must_cover_the_order():
    assert check_order(snap(balance=D("0.99")), order("0.50")) is not None
    assert check_order(snap(balance=D("1.00")), order("0.50")) is None
    assert check_order(snap(balance=None), order("0.50")) is None  # not read: not judged


def test_utc_day_boundaries():
    late = datetime(2026, 12, 5, 23, 59, 59, tzinfo=UTC)
    assert limits.utc_day_start(late) == datetime(2026, 12, 5, tzinfo=UTC)
    assert limits.next_utc_day(late) == datetime(2026, 12, 6, tzinfo=UTC)
    eastern_evening = datetime(2026, 12, 5, 20, 0, tzinfo=UTC) + timedelta(hours=5)
    assert limits.utc_day_start(eastern_evening) == datetime(2026, 12, 6, tzinfo=UTC)
    with pytest.raises(ValueError):
        limits.utc_day_start(datetime(2026, 12, 5))  # noqa: DTZ001 - naive on purpose


@pytest.mark.production_stake
@pytest.mark.parametrize(
    ("price", "contracts"), [("0.50", 20), ("0.49", 20), ("0.33", 30), ("0.99", 10)]
)
def test_production_orders_buy_what_ten_dollars_buys(price, contracts):
    count = order_count(D(price))
    assert count == contracts
    assert count * D(price) <= D("10.00") < (count + 1) * D(price)
    assert check_order(snap(), order(price)) is None


@pytest.mark.production_stake
def test_production_orders_never_cost_more_than_ten_dollars():
    reason = check_order(snap(), order("0.50", count="21"))  # $10.50 of contracts
    assert reason and "exceeds the $10.00 bet size" in reason


@pytest.mark.production_stake
def test_limits_summary_is_what_the_dashboard_shows():
    summary = limits.limits_summary()
    assert summary["stake_per_order"] == "10.00"
    assert summary["max_daily_loss"] == "100.00"
    assert summary["max_open_positions"] == 50
    assert summary["day_boundary"] == "00:00 UTC"
