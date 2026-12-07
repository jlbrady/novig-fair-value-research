"""Hard real-money limits (owner decision 2026-12-01) and the pure pre-trade risk check.

Nothing here touches storage or the network, so every rule is unit-testable. The executor
builds a ``RiskSnapshot`` from the database and asks ``check_order`` before each order.

Limits:

* ``LIVE_STAKE``: $10 of contract cost per order (owner, 2026-12-04; a $1 trial ran from
  2026-12-01, and the original decision was $10). Whole contracts at the limit price; fees are on top, as in paper
  trading. One order never costs more than ``LIVE_STAKE`` plus fees. Paper keeps its own $10.
* ``LIVE_MAX_DAILY_LOSS``: $100 of *realized* net loss per UTC day. No order is sent if the
  day's realized loss plus this order's whole cost (it could lose everything) would exceed
  it. Positions already open can still settle after the cap is reached: the most they can
  lose together is ``LIVE_MAX_OPEN_POSITIONS * LIVE_STAKE`` plus fees.
* ``LIVE_MAX_OPEN_POSITIONS``: 50 open positions, counting orders whose outcome is not yet
  confirmed.
* ``LIVE_MAX_OPEN_PER_GAME``: one position per game (moneyline, spread and total of one game
  are correlated), matching the paper strategy.
* One order in flight: after an order fills, nothing else is sent until its fills and the
  venue position are confirmed (``nfr.live.executor``); ``LIVE_MAX_ORDERS_PER_CYCLE`` caps
  orders that did not fill (an IOC that missed) per cycle as a runaway guard.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from decimal import ROUND_FLOOR, Decimal

LIVE_STAKE = Decimal("10.00")  # owner, 2026-12-04 (was the $1 trial from 2026-12-01)
LIVE_MAX_DAILY_LOSS = Decimal("100.00")
LIVE_MAX_OPEN_POSITIONS = 50
LIVE_MAX_OPEN_PER_GAME = 1
LIVE_MAX_ORDERS_PER_CYCLE = 5
# A filled order whose fills the venue has not confirmed after this long disarms the executor.
LIVE_FILL_CONFIRM_SECONDS = 120
# A paper signal is mirrored only if the executor sees it within this many seconds of the
# paper trade being written, and its scan within LIVE_MAX_QUOTE_AGE_SECONDS. Older signals
# are skipped, never executed late.
LIVE_MAX_SIGNAL_AGE_SECONDS = Decimal(30)
LIVE_MAX_QUOTE_AGE_SECONDS = Decimal(120)
# No real-money order on an event starting further ahead than this (owner rule 2026-12-07:
# "Do not allow bets more than 3 days in the future"); the paper strategies apply the same.
LIVE_MAX_TIME_TO_START = timedelta(days=3)
# Minimum expected profit per contract after fees at the live price and size (owner,
# 2026-12-07; was strictly positive). Real money only: the paper strategies keep entering
# every positive edge, so the closing-line report by entry edge keeps collecting evidence.
LIVE_MIN_EV_PER_CONTRACT = Decimal("0.005")
# Consecutive failed order submissions before the executor disarms itself.
LIVE_MAX_CONSECUTIVE_ERRORS = 3
# Tolerance for venue rounding when checking a reported fill cost against the order cap.
COST_TOLERANCE = Decimal("0.01")
ZERO = Decimal(0)
ONE = Decimal(1)
CONTRACT = Decimal(1)


def order_count(price: Decimal, stake: Decimal | None = None) -> Decimal:
    """Whole contracts whose cost at ``price`` stays within ``stake`` (default ``LIVE_STAKE``,
    read at call time); 0 if none fits."""

    stake = LIVE_STAKE if stake is None else stake
    price = Decimal(price)
    if not ZERO < price < ONE:
        raise ValueError(f"contract price must be in (0, 1), got {price}")
    return (Decimal(stake) / price).to_integral_value(rounding=ROUND_FLOOR)


def utc_day_start(now: datetime) -> datetime:
    if now.tzinfo is None:
        raise ValueError("naive datetime refused")
    day = now.astimezone(UTC).date()
    return datetime.combine(day, time(0), tzinfo=UTC)


def next_utc_day(now: datetime) -> datetime:
    return utc_day_start(now) + timedelta(days=1)


@dataclass(frozen=True)
class RiskSnapshot:
    """Exposure as stored, at the moment of a pre-trade check."""

    open_positions: int
    realized_pnl_today: Decimal
    open_game_keys: frozenset[str] = field(default_factory=frozenset)
    balance: Decimal | None = None  # venue cash available, when read this cycle

    @property
    def realized_loss_today(self) -> Decimal:
        return max(ZERO, -self.realized_pnl_today)


@dataclass(frozen=True)
class OrderRequest:
    ticker: str
    game_key: str | None
    contract_price: Decimal
    count: Decimal

    @property
    def max_cost(self) -> Decimal:
        return self.count * self.contract_price


def check_order(snapshot: RiskSnapshot, order: OrderRequest) -> str | None:
    """Why this order must not be sent, or ``None`` if every hard limit allows it."""

    if order.count < CONTRACT:
        return f"stake ${LIVE_STAKE} buys no whole contract at {order.contract_price}"
    if order.count != order.count.to_integral_value():
        return "contract count must be whole"
    if not ZERO < order.contract_price < ONE:
        return f"contract price {order.contract_price} is outside (0, 1)"
    if order.max_cost > LIVE_STAKE:
        return f"order cost ${order.max_cost} exceeds the ${LIVE_STAKE} bet size"
    if snapshot.open_positions >= LIVE_MAX_OPEN_POSITIONS:
        return f"{snapshot.open_positions} open positions (limit {LIVE_MAX_OPEN_POSITIONS})"
    if order.game_key is not None and order.game_key in snapshot.open_game_keys:
        return f"already holding a position on game {order.game_key} (limit 1 per game)"
    if snapshot.realized_loss_today >= LIVE_MAX_DAILY_LOSS:
        return (
            f"daily loss limit reached: ${snapshot.realized_loss_today} realized today "
            f"(limit ${LIVE_MAX_DAILY_LOSS}); resumes at 00:00 UTC"
        )
    if snapshot.realized_loss_today + order.max_cost > LIVE_MAX_DAILY_LOSS:
        return (
            f"this order could lose ${order.max_cost}; with ${snapshot.realized_loss_today} "
            f"already lost today that would pass the ${LIVE_MAX_DAILY_LOSS} daily limit"
        )
    if snapshot.balance is not None and snapshot.balance < order.max_cost:
        return f"venue balance ${snapshot.balance} does not cover ${order.max_cost}"
    return None


def check_stake_order(snapshot: RiskSnapshot, game_key: str | None, stake: Decimal) -> str | None:
    """``check_order`` for a venue that takes a USD stake rather than contracts (ProphetX).

    The same caps, none relaxed: the stake is the whole amount at risk, at most
    ``LIVE_STAKE``; open positions, one per game, the daily loss and the balance as above.
    """

    stake = Decimal(stake)
    if stake <= ZERO:
        return "stake must be positive"
    if stake > LIVE_STAKE:
        return f"stake ${stake} exceeds the ${LIVE_STAKE} bet size"
    if snapshot.open_positions >= LIVE_MAX_OPEN_POSITIONS:
        return f"{snapshot.open_positions} open positions (limit {LIVE_MAX_OPEN_POSITIONS})"
    if game_key is not None and game_key in snapshot.open_game_keys:
        return f"already holding a position on game {game_key} (limit 1 per game)"
    if snapshot.realized_loss_today >= LIVE_MAX_DAILY_LOSS:
        return (
            f"daily loss limit reached: ${snapshot.realized_loss_today} realized today "
            f"(limit ${LIVE_MAX_DAILY_LOSS}); resumes at 00:00 UTC"
        )
    if snapshot.realized_loss_today + stake > LIVE_MAX_DAILY_LOSS:
        return (
            f"this order could lose ${stake}; with ${snapshot.realized_loss_today} "
            f"already lost today that would pass the ${LIVE_MAX_DAILY_LOSS} daily limit"
        )
    if snapshot.balance is not None and snapshot.balance < stake:
        return f"venue balance ${snapshot.balance} does not cover ${stake}"
    return None


def limits_summary() -> dict[str, str | int]:
    return {
        "stake_per_order": str(LIVE_STAKE),
        "max_daily_loss": str(LIVE_MAX_DAILY_LOSS),
        "max_open_positions": LIVE_MAX_OPEN_POSITIONS,
        "max_open_per_game": LIVE_MAX_OPEN_PER_GAME,
        "max_orders_per_cycle": LIVE_MAX_ORDERS_PER_CYCLE,
        "max_signal_age_seconds": str(LIVE_MAX_SIGNAL_AGE_SECONDS),
        "max_quote_age_seconds": str(LIVE_MAX_QUOTE_AGE_SECONDS),
        "max_consecutive_errors": LIVE_MAX_CONSECUTIVE_ERRORS,
        "day_boundary": "00:00 UTC",
    }
