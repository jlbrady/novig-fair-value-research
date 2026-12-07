"""Real-money executor: mirrors fresh paper signals into Kalshi orders, inside hard limits.

The paper strategy (``nfr.paper_demo``, run by the runner every cycle) stays the only place
that decides *what* to trade, and it keeps running whether or not real money is on. This
process, a separate container holding the only trade key, polls for paper trades just
written and, when every gate is open, sends the same position to Kalshi:

1. ``LIVE_EXECUTION_ENABLED=1`` on the server and a loadable trade key, else idle;
2. the arm switch is ON (``nfr.live.control``), re-read before every order;
3. the signal is fresh: written within ``LIVE_MAX_SIGNAL_AGE_SECONDS`` and after arming,
   its scan within ``LIVE_MAX_QUOTE_AGE_SECONDS``, and the event has not started;
4. ``nfr.live.limits.check_order`` allows it ($10, $100/day, 50 open, 1 per game, balance);
5. the market's order book, re-read just before sending, still offers the contract at or
   below the paper price (``book_check``). If the price moved, the signal is skipped with the
   reason instead of sent and missed: the executor never chases a worse price.

Each order is an immediate-or-cancel limit at the paper strategy's observed ask: it can only
fill at that price or better, or not at all. A row is committed *before* sending, so a signal
can never be sent twice. Anything unexpected (an unconfirmed submission, a refused key, a
fill larger than requested or costing more than the cap, a position on the wrong side, three
failed submissions in a row) disarms real-money trading and waits for the owner.

Every signal the executor sees gets a ``live_orders`` row, including the ones it skipped and
why, so the live record can be compared with the paper record line by line.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Any

from sqlalchemy import func, or_, select

from nfr.config import Strategy
from nfr.kalshi import fee_per_contract
from nfr.live import control, limits
from nfr.live.venue import (
    KalshiTrader,
    VenueError,
    dollars,
    executable_offer,
    order_for_contract,
)
from nfr.paper_demo import (
    PAPER_STRATEGY_ID,
    PAPER_UNRESOLVED_AFTER,
    _aware,
    _market_payload,
    _yes_payout,
    contract_side_for,
    venue_game_key,
)
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow, EventRow, LiveOrderRow, MarketRow
from nfr.safety import live_execution_enabled, live_venues

logger = logging.getLogger(__name__)

EXECUTOR_ACTOR = "executor"
EXECUTOR_VERSION = "live-mirror-1.1.0"
SETTLE_EVERY_SECONDS = 60
# Paper-only Novig settlement inside the cycle (nfr.paper_best.settle_novig_best): at most this
# many GETs per minute, and the network reads give up after this long so the cycle moves on to
# trading (its few small SQLite reads/writes are synchronous and not covered by the cap).
NOVIG_SETTLE_MAX_MARKETS = 5
NOVIG_SETTLE_TIMEOUT_SECONDS = 15
SETTLE_MAX_MARKETS = 10
UNKNOWN_GIVE_UP_SECONDS = 120
# "acknowledged": a Novig/ProphetX order the venue accepted whose outcome is still being read
# (nfr.live.multi_venue). Every open status blocks the next order, on every venue.
OPEN_STATUSES = ("pending_submit", "unknown", "acknowledged")
# Rows this (Kalshi) executor reconciles and settles: NULL venue = Kalshi (every order before
# multi-venue trading). Novig/ProphetX rows belong to nfr.live.multi_venue.
KALSHI_ROWS = or_(LiveOrderRow.venue.is_(None), LiveOrderRow.venue == "kalshi")


@dataclass(frozen=True)
class Signal:
    demo_trade_id: str
    strategy_id: str
    strategy_version: str
    opened_at: datetime
    written_at: datetime
    ticker: str | None
    event_id: str
    market_id: str
    selection: str
    yes_side: str | None
    entry_price: Decimal
    expected_profit: Decimal | None
    scheduled_start: datetime
    paper_fee_per_contract: Decimal | None = None


@dataclass(frozen=True)
class Plan:
    """What to send for a signal, or why not (``reason``)."""

    signal: Signal
    contract_side: str | None
    count: Decimal
    reason: str | None
    # Expected profit per contract at the live size (after the live-size fee).
    expected_profit: Decimal | None = None

    @property
    def game_key(self) -> str | None:
        return venue_game_key(self.signal.ticker)


def client_order_id(demo_trade_id: str) -> str:
    """Deterministic per signal, within Kalshi's 64-character [A-Za-z0-9_-:+=/] limit."""

    return "ssd-" + sha256(demo_trade_id.encode()).hexdigest()[:40]


def _utc(moment: datetime | None) -> datetime | None:
    if moment is None:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


# -- reading signals and exposure -----------------------------------------------------------


def fresh_signals(session, *, armed_at: datetime, now: datetime) -> list[Signal]:
    """Paper trades written since arming and within the signal window, not yet mirrored."""

    window_start = max(armed_at, now - timedelta(seconds=float(limits.LIVE_MAX_SIGNAL_AGE_SECONDS)))
    mirrored = select(LiveOrderRow.demo_trade_id)
    rows = session.execute(
        select(DemoTradeRow, MarketRow, EventRow)
        .join(MarketRow, MarketRow.market_id == DemoTradeRow.market_id)
        .join(EventRow, EventRow.event_id == DemoTradeRow.event_id)
        .where(
            DemoTradeRow.strategy_id == PAPER_STRATEGY_ID,
            DemoTradeRow.status == "open",
            DemoTradeRow.data_environment == "live",
            DemoTradeRow.entry_audit.is_(None),
            DemoTradeRow.created_at >= window_start,
            DemoTradeRow.demo_trade_id.not_in(mirrored),
        )
        .order_by(DemoTradeRow.entry_expected_return.desc(), DemoTradeRow.created_at)
    ).all()
    return [
        Signal(
            demo_trade_id=trade.demo_trade_id,
            strategy_id=trade.strategy_id,
            strategy_version=trade.strategy_version,
            opened_at=_utc(trade.opened_at),
            written_at=_utc(trade.created_at),
            ticker=market.venue_ticker,
            event_id=trade.event_id,
            market_id=trade.market_id,
            selection=trade.selection,
            yes_side=market.yes_side,
            entry_price=Decimal(trade.entry_price),
            expected_profit=trade.entry_expected_return,
            scheduled_start=_utc(event.scheduled_start),
            paper_fee_per_contract=trade.entry_fee_per_contract,
        )
        for trade, market, event in rows
        # Exactly at the boundary: the arm time is inclusive, the window start is inclusive.
        if _utc(trade.created_at) >= armed_at
    ]


def unconfirmed_orders(session) -> int:
    """Orders whose outcome the venue has not yet confirmed: they block the next order."""

    return int(
        session.scalar(
            select(func.count(LiveOrderRow.live_order_id)).where(
                (
                    LiveOrderRow.status.in_(("filled", "partial"))
                    & LiveOrderRow.fills_reconciled.is_(False)
                )
                | LiveOrderRow.status.in_(OPEN_STATUSES)
            )
        )
        or 0
    )


REGRADE_LOOKBACK = timedelta(days=8)  # re-grades are re-read for 7 days after settlement


def realized_pnl_today(session, now: datetime) -> Decimal:
    """P&L of positions settled today, plus the change of any re-grade recorded today on a
    position settled on an earlier day (``venue_response.corrections``): a win re-graded to a
    loss today counts its whole swing today, once."""

    start = limits.utc_day_start(now)
    end = start + timedelta(days=1)
    values = session.scalars(
        select(LiveOrderRow.net_pnl).where(
            LiveOrderRow.position_status == "settled",
            LiveOrderRow.settled_at >= start,
            LiveOrderRow.settled_at < end,
        )
    ).all()
    total = sum((Decimal(v) for v in values if v is not None), Decimal(0))
    earlier = session.scalars(
        select(LiveOrderRow).where(
            LiveOrderRow.position_status == "settled",
            LiveOrderRow.venue.in_(("novig", "prophetx")),
            LiveOrderRow.settled_at >= start - REGRADE_LOOKBACK,
            LiveOrderRow.settled_at < start,
        )
    ).all()
    for row in earlier:
        for correction in (row.venue_response or {}).get("corrections") or []:
            total += _correction_change_on(correction, start, end)
    return total


def _correction_change_on(correction: Any, start: datetime, end: datetime) -> Decimal:
    try:
        at = datetime.fromisoformat(str(correction["at"]))
        if at.tzinfo is None:
            at = at.replace(tzinfo=UTC)
        if not start <= at < end:
            return Decimal(0)
        return Decimal(str(correction["to"]["net_pnl"])) - Decimal(
            str(correction["from"]["net_pnl"])
        )
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return Decimal(0)


def open_exposure(session) -> list[LiveOrderRow]:
    """Positions held or possibly held: open fills plus unconfirmed submissions."""

    return list(
        session.scalars(
            select(LiveOrderRow).where(
                (LiveOrderRow.position_status == "open") | (LiveOrderRow.status.in_(OPEN_STATUSES))
            )
        ).all()
    )


def risk_snapshot(session, now: datetime, balance: Decimal | None = None) -> limits.RiskSnapshot:
    exposure = open_exposure(session)
    return limits.RiskSnapshot(
        open_positions=len(exposure),
        realized_pnl_today=realized_pnl_today(session, now),
        open_game_keys=frozenset(row.game_key for row in exposure if row.game_key),
        balance=balance,
    )


def plan_signal(signal: Signal, now: datetime) -> Plan:
    """Static checks on one signal (no storage): mapping, timing, price, count."""

    side = contract_side_for(signal.selection, signal.yes_side)

    def no(reason: str) -> Plan:
        return Plan(signal=signal, contract_side=side, count=Decimal(0), reason=reason)

    if not signal.ticker:
        return no("market has no Kalshi ticker")
    if side is None:
        return no(f"selection {signal.selection} does not map to YES/NO ({signal.yes_side})")
    if signal.scheduled_start is None or signal.scheduled_start <= now:
        return no("event has started")
    if signal.scheduled_start - now > limits.LIVE_MAX_TIME_TO_START:
        return no(f"event starts more than {limits.LIVE_MAX_TIME_TO_START.days} days ahead")
    signal_age = Decimal(str((now - signal.written_at).total_seconds()))
    if signal_age > limits.LIVE_MAX_SIGNAL_AGE_SECONDS:
        return no(f"signal is {signal_age:.1f}s old (limit {limits.LIVE_MAX_SIGNAL_AGE_SECONDS}s)")
    quote_age = Decimal(str((now - signal.opened_at).total_seconds()))
    if quote_age > limits.LIVE_MAX_QUOTE_AGE_SECONDS:
        return no(f"scan is {quote_age:.0f}s old (limit {limits.LIVE_MAX_QUOTE_AGE_SECONDS}s)")
    if not Decimal(0) < signal.entry_price < Decimal(1):
        return no(f"entry price {signal.entry_price} is outside (0, 1)")
    if signal.expected_profit is None:
        return no("paper trade has no expected profit")
    if signal.expected_profit <= 0:
        return no("paper expected profit is not positive")
    count = limits.order_count(signal.entry_price)
    if count < 1:
        return no(f"${limits.LIVE_STAKE} buys no whole contract at {signal.entry_price}")
    fee = live_fee_per_contract(signal.entry_price, count, signal.paper_fee_per_contract)
    if fee is None:
        return no("no fee evidence on the paper trade")
    # The paper decision priced the fee at the paper size. Kalshi rounds each order's debit up
    # to the cent, so a small live order pays more per contract: re-price at the live size.
    expected = signal.expected_profit + signal.paper_fee_per_contract - fee
    if expected <= 0:
        return no(
            f"expected profit {expected:.4f}/contract after the {fee:.4f} fee at {count} "
            f"contract(s) is not positive (paper: {signal.expected_profit:.4f})"
        )
    return Plan(
        signal=signal, contract_side=side, count=count, reason=None, expected_profit=expected
    )


def live_fee_per_contract(
    price: Decimal, count: Decimal, paper_fee_each: Decimal | None
) -> Decimal | None:
    """Kalshi's fee per contract for ``count`` contracts at ``price``, or ``None``.

    Kalshi charges ``rate * n * p * (1 - p)`` and rounds the order's debit up to the cent
    (``nfr.kalshi.fee_per_contract``). The rate is implied from the paper trade's own fee,
    which was itself rounded up, so it can only overstate the live fee: conservative.
    """

    if paper_fee_each is None or paper_fee_each < 0 or not Decimal(0) < price < Decimal(1):
        return None
    rate = Decimal(paper_fee_each) / (price * (Decimal(1) - price))
    strategy = Strategy(fee_coefficient=rate, fee_multiplier=Decimal(1), fee_type="quadratic")
    return fee_per_contract(price, count, strategy)


# -- the executor ---------------------------------------------------------------------------


@dataclass
class Executor:
    """One instance per process; ``cycle`` is called every few seconds by ``serve``."""

    trader: KalshiTrader | None
    database_url: str | None = None
    environ: dict | None = None
    key_problem: str | None = None
    consecutive_errors: int = 0
    last_settle_at: datetime | None = None
    last_error: str | None = None
    venue_positions: int | None = None
    balance: Decimal | None = None
    shard_balances: dict[int, Decimal] = field(default_factory=dict)
    counters: dict[str, int] = field(default_factory=dict)
    # Paper-only Novig results reader (GET; nfr.venues.novig). Settles open Novig positions
    # of the best-venue paper strategy; never trades. None when no Novig client is wired.
    novig: Any = None
    last_novig_settle_at: datetime | None = None
    # Multi-venue engine (nfr.live.multi_venue.MultiVenueExecutor; built, not live). Set by
    # ``serve`` only when LIVE_MIRROR_STRATEGY=ssd-paper-ev-best; it then trades instead of
    # ``trade`` and its Novig/ProphetX bookkeeping runs every cycle.
    multi: Any = None
    # Each book's balances for the live page (nfr.live.balances.BalanceWatch; read-only GETs
    # refreshed by its own task once a minute). None: not wired.
    balance_watch: Any = None
    last_multi_settle_at: datetime | None = None

    def _session(self):
        return db.session_scope(self.database_url)

    def _count(self, key: str) -> None:
        self.counters[key] = self.counters.get(key, 0) + 1

    def _disarm(self, reason: str, now: datetime) -> None:
        logger.error("live executor disarming: %s", reason)
        with self._session() as session:
            control.disarm(session, actor=EXECUTOR_ACTOR, reason=reason, automatic=True, now=now)
        self._count("auto_disarms")

    async def cycle(self, now: datetime | None = None) -> dict[str, Any]:
        now = now or datetime.now(UTC)
        enabled = live_execution_enabled(self.environ)
        summary: dict[str, Any] = {"orders": [], "skipped": [], "reconciled": 0, "settled": 0}
        status = "idle"
        if self.trader is not None:
            # Book-keeping for positions already held runs whatever the switches say.
            summary["reconciled"] = await self.reconcile(now)
            if self.last_settle_at is None or (now - self.last_settle_at).total_seconds() >= (
                SETTLE_EVERY_SECONDS
            ):
                summary["settled"] = await self.settle(now)
                self.last_settle_at = now
        if self.multi is not None:
            # Novig/ProphetX positions are tracked whether or not the Kalshi key is loaded.
            summary["reconciled"] += await self._multi_step(self.multi.reconcile, now)
            if (
                self.last_multi_settle_at is None
                or (now - self.last_multi_settle_at).total_seconds() >= SETTLE_EVERY_SECONDS
            ):
                summary["settled"] += await self._multi_step(self.multi.settle, now)
                self.last_multi_settle_at = now

        # Only with the Novig key: the public catalog drops settled markets (HTTP 404), so
        # without it the runner settles Novig positions from the equivalent Kalshi contract.
        if getattr(self.novig, "signer", None) is not None and (
            self.last_novig_settle_at is None
            or (now - self.last_novig_settle_at).total_seconds() >= SETTLE_EVERY_SECONDS
        ):
            from nfr.paper_best import settle_novig_best

            try:
                # Bounded: paper bookkeeping may never hold up a trading cycle for long.
                summary["novig_paper_settlement"] = await asyncio.wait_for(
                    settle_novig_best(
                        self.novig,
                        database_url=self.database_url,
                        now=now,
                        max_markets=NOVIG_SETTLE_MAX_MARKETS,
                    ),
                    timeout=NOVIG_SETTLE_TIMEOUT_SECONDS,
                )
            except Exception as error:  # noqa: BLE001 - paper bookkeeping never stops trading
                self.last_error = f"novig paper settlement: {type(error).__name__}"
            self.last_novig_settle_at = now
        if not enabled:
            status = "disabled"
        elif self.trader is None:
            status = "no_key"
        else:
            with self._session() as session:
                state = control.read_control(session)
            if not state.armed:
                status = "disarmed"
            else:
                status = "armed"
                if self.multi is not None:
                    await self.multi.trade(state, now, summary)
                else:
                    with self._session() as session:
                        kalshi_on = "kalshi" in control.read_books(session)
                    if "kalshi" not in live_venues(self.environ):
                        summary["books"] = "Kalshi is not in LIVE_VENUES on the server"
                    elif kalshi_on:
                        await self.trade(state, now, summary)
                    else:
                        summary["books"] = "the Kalshi book is switched off"
        self._heartbeat(status, enabled, now, summary)
        summary["status"] = status
        return summary

    async def _multi_step(self, step, now: datetime) -> int:
        """Run a multi-venue bookkeeping step; a venue read failure never stops the cycle."""

        try:
            return int(await step(now) or 0)
        except Exception as error:  # noqa: BLE001 - bookkeeping; trading stays blocked if needed
            self.last_error = f"multi-venue {getattr(step, '__name__', 'step')}: {error}"[:300]
            return 0

    async def trade(self, state: control.ControlState, now: datetime, summary: dict) -> None:
        """One order in flight at a time: an order that filled must have its fills and venue
        position confirmed (next cycle's ``reconcile``) before the next order is sent. A
        misunderstood order format can therefore cost at most one order before the
        executor disarms. Signals wait (they are not skipped) while an order is unconfirmed.
        """

        with self._session() as session:
            signals = fresh_signals(session, armed_at=state.armed_at, now=now)
            unconfirmed = unconfirmed_orders(session)
        if not signals:
            return
        if unconfirmed:
            summary["deferred"] = len(signals)
            return
        try:
            self.balance, self.shard_balances = await self.trader.balances()
        except VenueError as error:
            if error.auth:
                self._disarm(f"trade key refused by Kalshi reading the balance: {error}", now)
                return
            self.last_error = str(error)
            return  # no balance, no orders this cycle
        sent = 0
        for signal in signals:
            if sent >= limits.LIVE_MAX_ORDERS_PER_CYCLE:
                break
            outcome = await self.execute(signal, state, now)
            if outcome.get("sent"):
                sent += 1
                summary["orders"].append(outcome)
            else:
                summary["skipped"].append(outcome)
            if outcome.get("stop") or outcome.get("status") in {"filled", "unknown"}:
                break  # wait for confirmation before anything else is sent

    async def shard_check(self, signal: Signal, plan: Plan) -> tuple[Decimal | None, str | None]:
        """``(balance to judge the order by, reason to skip)`` for the market's shard.

        Without a reported breakdown the total balance is used, as before. With one, the
        order is judged by its market's shard only: Kalshi does not fund an API order from
        other shards (404 ``insufficient_shard_balance``), so such a signal is skipped with
        the reason instead of sent and rejected.
        """

        if not self.shard_balances:
            return self.balance, None
        try:
            index = await self.trader.market_exchange_index(signal.ticker)
        except VenueError as error:
            return None, f"could not read the market's exchange shard: {error}"
        if index is None:
            return None, "the market reports no exchange shard (exchange_index)"
        balance = self.shard_balances.get(index, Decimal(0))
        cost = plan.count * signal.entry_price
        # Room for the fee, which Kalshi debits from the same shard (at most ~2c per contract).
        needed = cost + max(Decimal("0.01"), cost * Decimal("0.02"))
        if balance < needed:
            return balance, (
                f"Kalshi exchange shard {index} holds ${balance}, below this order's "
                f"${cost} plus fee; API orders are not funded from other shards "
                f"(move funds at kalshi.com/account/exchange-indexes)"
            )
        return balance, None

    async def book_check(self, signal: Signal, plan: Plan) -> str | None:
        """Reason to skip if the book no longer offers the contract at the paper price.

        One public GET of the order book just before sending (the paper signal priced a book
        read seconds earlier). The order stays an immediate-or-cancel limit at the paper price,
        so a better price fills better; a worse one is skipped, never chased. Unreadable book:
        skip (fail closed).
        """

        try:
            book = await self.trader.orderbook(signal.ticker)
        except VenueError as error:
            return f"could not re-read the order book before sending: {error}"
        side = plan.contract_side or "yes"
        best, size = executable_offer(book, side, signal.entry_price)
        if size > 0:
            return None
        self._count("skipped_price_moved")
        if best is None:
            return f"price moved: the book offers no {side.upper()} contracts (paper {signal.entry_price})"
        return (
            f"price moved: best {side.upper()} ask is {best} now, above the paper price "
            f"{signal.entry_price}; not chased"
        )

    async def execute(self, signal: Signal, state: control.ControlState, now: datetime) -> dict:
        plan = plan_signal(signal, now)
        game_key = plan.game_key
        if plan.reason is None:
            # Both reads at once: the book check must add as little delay as possible.
            (balance, shard_reason), book_reason = await asyncio.gather(
                self.shard_check(signal, plan), self.book_check(signal, plan)
            )
            shard_reason = shard_reason or book_reason
        else:
            balance, shard_reason = self.balance, None
        with self._session() as session:
            current = control.read_control(session)
            if not current.armed or current.armed_at != state.armed_at:
                return {"demo_trade_id": signal.demo_trade_id, "reason": "disarmed", "stop": True}
            if "kalshi" not in control.read_books(session):
                return {
                    "demo_trade_id": signal.demo_trade_id,
                    "reason": "the Kalshi book is switched off",
                    "stop": True,
                }
            reason = plan.reason or shard_reason
            if reason is None:
                order_request = limits.OrderRequest(
                    ticker=signal.ticker,
                    game_key=game_key,
                    contract_price=signal.entry_price,
                    count=plan.count,
                )
                reason = limits.check_order(risk_snapshot(session, now, balance), order_request)
            row = self._row(signal, plan, now, status="skipped" if reason else "pending_submit")
            row.error = reason
            session.add(row)
        if reason is not None:
            self._count("skipped")
            return {"demo_trade_id": signal.demo_trade_id, "reason": reason}
        return await self._send(row, now)

    def _row(self, signal: Signal, plan: Plan, now: datetime, *, status: str) -> LiveOrderRow:
        side = plan.contract_side or "yes"
        venue_order = order_for_contract(
            signal.ticker or "", side, signal.entry_price, max(plan.count, Decimal(1)), "x"
        )
        identity = client_order_id(signal.demo_trade_id)
        return LiveOrderRow(
            live_order_id="live_" + identity[4:36],
            client_order_id=identity,
            demo_trade_id=signal.demo_trade_id,
            strategy_id=signal.strategy_id,
            strategy_version=signal.strategy_version,
            venue_ticker=signal.ticker or "",
            game_key=plan.game_key,
            event_id=signal.event_id,
            market_id=signal.market_id,
            selection=signal.selection,
            contract_side=side,
            book_side=venue_order.book_side,
            order_price=venue_order.order_price,
            contract_price=signal.entry_price,
            requested_count=plan.count,
            max_cost=plan.count * signal.entry_price,
            expected_profit_per_contract=(
                plan.expected_profit if plan.expected_profit is not None else signal.expected_profit
            ),
            scheduled_start=signal.scheduled_start,
            signal_opened_at=signal.opened_at,
            signal_age_seconds=Decimal(str(round((now - signal.written_at).total_seconds(), 3))),
            status=status,
            submitted_at=now,
            position_status="none",
        )

    async def _send(self, row: LiveOrderRow, now: datetime) -> dict:
        order = order_for_contract(
            row.venue_ticker,
            row.contract_side,
            Decimal(row.contract_price),
            Decimal(row.requested_count),
            row.client_order_id,
        )
        result: dict[str, Any] = {
            "demo_trade_id": row.demo_trade_id,
            "ticker": row.venue_ticker,
            "side": row.contract_side,
            "count": str(row.requested_count),
            "price": str(row.contract_price),
            "sent": True,
        }
        try:
            response = await self.trader.create_order(order)
        except VenueError as error:
            return self._submission_failed(row, error, now, result)
        except Exception as error:  # noqa: BLE001 - anything else after sending is ambiguous
            return self._submission_failed(
                row, VenueError(f"{type(error).__name__}: {error}"), now, result
            )
        self.consecutive_errors = 0
        filled = dollars(response.get("fill_count")) or dollars(response.get("fill_count_fp"))
        filled = filled if filled is not None else Decimal(0)
        fee_each = dollars(response.get("average_fee_paid"))
        problem = None
        with self._session() as session:
            stored = session.get(LiveOrderRow, row.live_order_id)
            stored.venue_order_id = str(response.get("order_id"))
            stored.acknowledged_at = datetime.now(UTC)
            stored.venue_response = _trim(response)
            stored.filled_count = filled
            # Conservative until fills are reconciled: the full limit price per contract.
            stored.fill_cost = filled * Decimal(stored.contract_price)
            stored.fees = (fee_each * filled) if fee_each is not None else Decimal(0)
            if filled <= 0:
                stored.status = "no_fill"
                stored.fills_reconciled = True
            else:
                stored.status = "filled" if filled >= Decimal(stored.requested_count) else "partial"
                stored.position_status = "open"
            if filled > Decimal(stored.requested_count):
                problem = (
                    f"venue filled {filled} contracts on an order for {stored.requested_count}"
                )
                stored.error = problem
        self._count("orders_" + ("filled" if filled > 0 else "no_fill"))
        result.update({"status": "filled" if filled > 0 else "no_fill", "filled": str(filled)})
        if problem:
            self._disarm(problem, now)
            result["stop"] = True
        return result

    def _submission_failed(
        self,
        row,
        error: VenueError,
        now,
        result,
        venue: str = "Kalshi",
        *,
        count_error: bool = True,
    ) -> dict:
        self.last_error = str(error)
        with self._session() as session:
            stored = session.get(LiveOrderRow, row.live_order_id)
            stored.error = str(error)[:500]
            stored.status = "unknown" if error.ambiguous else "rejected"
            if not error.ambiguous:
                stored.fills_reconciled = True
        result.update({"status": "unknown" if error.ambiguous else "rejected", "error": str(error)})
        if error.ambiguous:
            self._disarm(
                f"order {row.client_order_id} was sent but not confirmed ({error}); "
                f"check the {venue} account before turning real money back on",
                now,
            )
            result["stop"] = True
        elif error.auth:
            self._disarm(f"{venue} refused the trade key ({error})", now)
            result["stop"] = True
        elif count_error:
            self.consecutive_errors += 1
            if self.consecutive_errors >= limits.LIVE_MAX_CONSECUTIVE_ERRORS:
                self._disarm(
                    f"{self.consecutive_errors} order submissions failed in a row; last: {error}",
                    now,
                )
                result["stop"] = True
        self._count("order_errors")
        return result

    # -- reconciliation ----------------------------------------------------------------------

    async def reconcile(self, now: datetime) -> int:
        """Confirm fills (cost, fees, side) and resolve unconfirmed submissions."""

        with self._session() as session:
            pending = [
                (row.live_order_id, row.venue_order_id, row.status, row.venue_ticker)
                for row in session.scalars(
                    select(LiveOrderRow).where(
                        KALSHI_ROWS,
                        LiveOrderRow.fills_reconciled.is_(False),
                        LiveOrderRow.status.in_(("filled", "partial", "unknown")),
                    )
                ).all()
            ]
        done = 0
        for live_order_id, venue_order_id, status, ticker in pending[:10]:
            if status != "unknown" and await self._fills_overdue(live_order_id, now):
                continue
            try:
                if status == "unknown":
                    done += await self._resolve_unknown(live_order_id, ticker, now)
                elif venue_order_id:
                    done += await self._confirm_fills(live_order_id, venue_order_id, ticker, now)
            except VenueError as error:
                self.last_error = f"reconcile {ticker}: {error}"
        return done

    async def _fills_overdue(self, live_order_id, now) -> bool:
        """A fill the venue never confirms blocks all trading; after the limit, disarm."""

        with self._session() as session:
            row = session.get(LiveOrderRow, live_order_id)
            sent_at = _utc(row.submitted_at)  # the cycle clock that sent it
            overdue = (now - sent_at).total_seconds() > limits.LIVE_FILL_CONFIRM_SECONDS
            already = row.error and "not confirmed by the fills endpoint" in row.error
            if overdue and not already:
                row.error = (
                    f"fills not confirmed by the fills endpoint within "
                    f"{limits.LIVE_FILL_CONFIRM_SECONDS}s"
                )
        if overdue and not already:
            self._disarm(
                f"order {live_order_id} filled but its fills were not confirmed within "
                f"{limits.LIVE_FILL_CONFIRM_SECONDS}s; check the Kalshi account",
                now,
            )
        return False  # keep trying to confirm; trading stays blocked meanwhile

    async def _confirm_fills(self, live_order_id, venue_order_id, ticker, now) -> int:
        fills = await self.trader.fills(venue_order_id)
        if not fills:
            return 0  # the fills endpoint can lag the order; try next cycle
        positions = await self.trader.positions()
        with self._session() as session:
            row = session.get(LiveOrderRow, live_order_id)
            problem = _apply_fills(row, fills)
            if problem is None:
                problem = _position_problem(row, positions)
            if problem:
                row.error = problem
            row.fills_reconciled = True
        if problem:
            self._disarm(problem, now)
        return 1

    async def _resolve_unknown(self, live_order_id, ticker, now) -> int:
        with self._session() as session:
            row = session.get(LiveOrderRow, live_order_id)
            client_id, submitted = row.client_order_id, _utc(row.submitted_at)
        matches = [
            order
            for order in await self.trader.orders_for_ticker(ticker)
            if order.get("client_order_id") == client_id
        ]
        if matches:
            order = matches[0]
            fills = await self.trader.fills(str(order.get("order_id")))
            positions = await self.trader.positions() if fills else []
            with self._session() as session:
                row = session.get(LiveOrderRow, live_order_id)
                row.venue_order_id = str(order.get("order_id"))
                row.venue_response = _trim(order)
                problem = _apply_fills(row, fills) if fills else None
                if fills and problem is None:
                    problem = _position_problem(row, positions)
                if not fills:
                    row.status, row.position_status = "no_fill", "none"
                row.fills_reconciled = True
                if problem:
                    row.error = problem
            if problem:
                self._disarm(problem, now)
            return 1
        if (now - submitted).total_seconds() >= UNKNOWN_GIVE_UP_SECONDS:
            with self._session() as session:
                row = session.get(LiveOrderRow, live_order_id)
                row.status, row.position_status = "no_fill", "none"
                row.fills_reconciled = True
                row.error = (row.error or "") + " | not found at the venue after 120 s"
            return 1
        return 0

    # -- settlement --------------------------------------------------------------------------

    async def settle(self, now: datetime) -> int:
        with self._session() as session:
            rows = [
                (row.live_order_id, row.venue_ticker)
                for row in session.scalars(
                    select(LiveOrderRow)
                    .where(
                        KALSHI_ROWS,
                        LiveOrderRow.position_status == "open",
                        LiveOrderRow.scheduled_start <= now,
                    )
                    .order_by(LiveOrderRow.scheduled_start)
                ).all()
            ]
        tickers = list(dict.fromkeys(ticker for _id, ticker in rows))[:SETTLE_MAX_MARKETS]
        settled = 0
        for ticker in tickers:
            try:
                market = _market_payload(await self.trader.market(ticker))
            except VenueError as error:
                self.last_error = f"settle {ticker}: {error}"
                continue
            with self._session() as session:
                for live_order_id, row_ticker in rows:
                    if row_ticker != ticker:
                        continue
                    row = session.get(LiveOrderRow, live_order_id)
                    settled += settle_row(row, market, now)
        try:
            self.venue_positions = sum(
                1
                for position in await self.trader.positions()
                if (dollars(position.get("position_fp")) or Decimal(0)) != 0
            )
        except VenueError as error:
            self.last_error = f"positions: {error}"
        return settled

    # -- heartbeat ---------------------------------------------------------------------------

    def _heartbeat(self, status: str, enabled: bool, now: datetime, summary: dict) -> None:
        try:
            with self._session() as session:
                snapshot = risk_snapshot(session, now)
                control.write_heartbeat(
                    session,
                    {
                        "status": status,
                        "version": EXECUTOR_VERSION,
                        "server_switch": enabled,
                        "trade_key_loaded": self.trader is not None,
                        "trade_key_problem": self.key_problem,
                        "open_positions": snapshot.open_positions,
                        "realized_pnl_today": str(snapshot.realized_pnl_today),
                        "venue_open_positions": self.venue_positions,
                        "balance": str(self.balance) if self.balance is not None else None,
                        "balances_by_shard": {
                            str(index): str(amount)
                            for index, amount in sorted(self.shard_balances.items())
                        },
                        "consecutive_errors": self.consecutive_errors,
                        "last_error": self.last_error,
                        "last_cycle": {
                            "orders": len(summary["orders"]),
                            "skipped": len(summary["skipped"]),
                            "reconciled": summary["reconciled"],
                            "settled": summary["settled"],
                        },
                        "counters": dict(self.counters),
                        "book_balances": None
                        if self.balance_watch is None
                        else dict(self.balance_watch.books),
                        "mirror_strategy": (
                            "ssd-paper-ev-best" if self.multi is not None else PAPER_STRATEGY_ID
                        ),
                        # The API's own LIVE_VENUES is blanked (compose): it reads this.
                        "live_venues": sorted(live_venues(self.environ)),
                        "multi_venue": None
                        if self.multi is None
                        else {
                            "version": self.multi.version,
                            "venues_enabled": sorted(self.multi.enabled()),
                            "venue_problems": dict(self.multi.problems),
                            "venues": self.multi.venue_status(now),
                            "counters": dict(self.multi.counters),
                            "last_error": self.multi.last_error,
                        },
                    },
                    now=now,
                )
        except Exception:
            logger.exception("live heartbeat failed")


def settle_row(row: LiveOrderRow, market: dict, now: datetime) -> int:
    """Settle one open live position from a venue market record; 1 if it changed."""

    result = str(market.get("result") or "").lower()
    status = str(market.get("status") or "").lower()
    settled_at = _aware(market.get("settlement_ts"))
    yes_payout = _yes_payout(market, result)
    held = Decimal(row.filled_count)
    if status == "finalized" and yes_payout is not None and settled_at is not None:
        per_contract = yes_payout if row.contract_side == "yes" else Decimal(1) - yes_payout
        row.payout = held * per_contract
        row.net_pnl = row.payout - Decimal(row.fill_cost) - Decimal(row.fees)
        row.market_result = result
        row.settled_at = settled_at
        row.position_status = "settled"
        return 1
    started = _utc(row.scheduled_start)
    if status in {"closed", "finalized"} and now - started > PAPER_UNRESOLVED_AFTER:
        row.position_status = "unresolved"
        row.error = (row.error or "") + " | market closed without a finalized yes/no result"
        return 1
    return 0


def _apply_fills(row: LiveOrderRow, fills: list[dict]) -> str | None:
    """Exact cost, fees and count from the venue's fills; a problem string if they are wrong."""

    count = cost = fees = Decimal(0)
    price_key = "yes_price_dollars" if row.contract_side == "yes" else "no_price_dollars"
    for fill in fills:
        n = dollars(fill.get("count_fp")) or Decimal(0)
        price = dollars(fill.get(price_key))
        if price is None:
            return f"fill {fill.get('fill_id')} has no {price_key}"
        count += n
        cost += n * price
        fees += dollars(fill.get("fee_cost")) or Decimal(0)
    row.filled_count, row.fill_cost, row.fees = count, cost, fees
    row.status = (
        "no_fill"
        if count <= 0
        else "filled"
        if count >= Decimal(row.requested_count)
        else "partial"
    )
    row.position_status = "open" if count > 0 else "none"
    if count > Decimal(row.requested_count):
        return f"venue filled {count} contracts on an order for {row.requested_count}"
    if count > 0 and cost > Decimal(row.max_cost) + limits.COST_TOLERANCE:
        return f"fills cost ${cost}, above the order's cap ${row.max_cost}"
    return None


def _position_problem(row: LiveOrderRow, positions: list[dict]) -> str | None:
    """The venue position on this ticker must point the way we bought (YES > 0, NO < 0)."""

    if Decimal(row.filled_count) <= 0:
        return None
    match = next((p for p in positions if p.get("ticker") == row.venue_ticker), None)
    if match is None:
        return None  # settled or not yet visible; the fills already matched the order
    position = dollars(match.get("position_fp")) or Decimal(0)
    if (row.contract_side == "yes" and position <= 0) or (
        row.contract_side == "no" and position >= 0
    ):
        return (
            f"venue position on {row.venue_ticker} is {position} after buying "
            f"{row.contract_side.upper()}: the order went the wrong way"
        )
    return None


def _trim(payload: dict) -> dict:
    return {key: payload[key] for key in list(payload)[:40]}


def orders_today(session, now: datetime) -> int:
    start = limits.utc_day_start(now)
    return int(
        session.scalar(
            select(func.count(LiveOrderRow.live_order_id)).where(
                LiveOrderRow.submitted_at >= start,
                LiveOrderRow.status.not_in(("skipped",)),
            )
        )
        or 0
    )


async def wait_for_signal(interval: float, seen: int | None, data_dir=None) -> int | None:
    """Sleep up to ``interval`` seconds, returning early when the runner flags a new paper
    trade (``nfr.live.wakeup``). Returns the flag stamp now seen."""

    from nfr.live import wakeup

    loop = asyncio.get_running_loop()
    deadline = loop.time() + interval
    while True:
        current = wakeup.stamp(data_dir)
        if current != seen:
            return current
        remaining = deadline - loop.time()
        if remaining <= 0:
            return current
        await asyncio.sleep(min(wakeup.WAKE_POLL_SECONDS, remaining))


def build_multi_venue(
    http, executor: Executor, prophetx_reader, prophetx_problem
):  # pragma: no cover
    """The multi-venue engine for ``serve`` (docs/LIVE_MULTI_VENUE.md). Each venue client is
    built only if its key is present; ``LIVE_VENUES`` still decides which may trade."""

    from nfr.live.multi_venue import MultiVenueExecutor
    from nfr.live.novig_trader import NovigTrader, load_novig_trade_signer
    from nfr.live.prophetx_trader import ProphetXTrader
    from nfr.venues.fees import load_venue_fees

    novig_signer, novig_problem = load_novig_trade_signer()
    allowed = live_venues(executor.environ)
    # A venue's order client exists only if LIVE_VENUES names it (nfr.safety comment).
    if "novig" not in allowed:
        novig_signer, novig_problem = None, "not allowed on the server: add novig to LIVE_VENUES"
    if "prophetx" not in allowed:
        prophetx_reader = None
        prophetx_problem = "not allowed on the server: add prophetx to LIVE_VENUES"
    return MultiVenueExecutor(
        kalshi=executor,
        fees_by_venue=load_venue_fees(),
        novig=NovigTrader(http, novig_signer) if novig_signer else None,
        prophetx=ProphetXTrader(http, prophetx_reader) if prophetx_reader else None,
        environ=executor.environ,
        problems={
            k: v for k, v in {"novig": novig_problem, "prophetx": prophetx_problem}.items() if v
        },
    )


async def serve(
    interval: float = 5.0, *, database_url: str | None = None
) -> None:  # pragma: no cover
    """Process entry point (``kalshi-research live-executor``)."""

    import os

    import httpx

    from nfr.config import Settings
    from nfr.live.venue import load_trade_signer
    from nfr.storage import Store
    from nfr.venues.novig import NovigClient, load_novig_signer

    settings = Settings()
    signer, problem = load_trade_signer()
    novig_signer, _novig_problem = load_novig_signer()
    async with httpx.AsyncClient(timeout=10) as http:
        trader = KalshiTrader(http, signer, settings.kalshi_api_base) if signer else None
        # Novig results for paper settlement: signed GET with the executor-only Novig key if
        # present, else the public catalog (nfr.venues.novig.NovigClient.settled_market).
        novig = NovigClient(http, Store(settings.data_dir), novig_signer)
        executor = Executor(
            trader=trader, database_url=database_url, key_problem=problem, novig=novig
        )
        logger.info("live executor started: key loaded=%s", signer is not None)
        # Paper-only ProphetX prices (nfr.venues.prophetx): login + GET reads with the
        # executor-only key, written as a market-data snapshot for the runner's census. A
        # separate task, so its paced reads never delay a trading cycle.
        from nfr.venues.prophetx import load_reader, snapshot_loop

        prophetx, prophetx_problem = load_reader(http)
        prophetx_task = (
            asyncio.create_task(snapshot_loop(prophetx)) if prophetx is not None else None
        )
        logger.info("prophetx paper prices: %s", prophetx_problem or "reader started")
        from nfr.safety import BEST_MIRROR, live_mirror_strategy

        if live_mirror_strategy() == BEST_MIRROR:
            executor.multi = build_multi_venue(http, executor, prophetx, prophetx_problem)
            logger.info(
                "multi-venue mirror: venues enabled %s; problems %s",
                sorted(executor.multi.enabled()),
                executor.multi.problems,
            )
        from nfr.live import wakeup
        from nfr.live.balances import BalanceWatch, balance_loop

        # Balances for the live page: read-only GETs in their own task (never delays trading).
        executor.balance_watch = BalanceWatch(
            kalshi=trader,
            prophetx=getattr(executor.multi, "prophetx", None),
            novig=novig if novig_signer is not None else None,
            # The trading subaccount's key ID addresses its balance (read with the management
            # key, which reads any subaccount; nfr.safety.NOVIG_SUBACCOUNT_BALANCE_PATH).
            novig_subaccount=(executor.environ or os.environ).get("NOVIG_TRADE_KEY_ID"),
            problems={
                "kalshi": problem,
                "prophetx": (getattr(executor.multi, "problems", {}) or {}).get("prophetx")
                or prophetx_problem
                or ("needs the three-book engine" if executor.multi is None else None),
                "novig": _novig_problem,
            },
        )
        balance_task = asyncio.create_task(balance_loop(executor.balance_watch))
        # Novig prices for the runner's census: one signed read of the whole board when the
        # runner asks (once a cycle) and at least every 30 s (nfr.venues.novig.board_loop;
        # GET only, the key never leaves this process). Its own client, so its pacing never
        # delays a settlement read.
        from nfr.venues.novig import NOVIG_LEAGUES, NovigBoard, board_loop

        board = (
            NovigBoard(NovigClient(http, None, novig_signer), list(NOVIG_LEAGUES.values()))
            if novig_signer is not None
            else None
        )
        board_task = asyncio.create_task(board_loop(board)) if board is not None else None
        logger.info("novig board reader: %s", "started" if board else _novig_problem)
        seen = wakeup.stamp(settings.data_dir)
        try:
            while True:
                if balance_task.done():
                    logger.error("balance task stopped; restarting")
                    balance_task = asyncio.create_task(balance_loop(executor.balance_watch))
                if board_task is not None and board_task.done():
                    logger.error("novig board task stopped; restarting")
                    board_task = asyncio.create_task(board_loop(board))
                if prophetx_task is not None and prophetx_task.done():
                    failure = None if prophetx_task.cancelled() else prophetx_task.exception()
                    logger.error("prophetx snapshot task stopped (%r); restarting", failure)
                    prophetx_task = asyncio.create_task(snapshot_loop(prophetx))
                try:
                    await executor.cycle()
                except Exception:
                    logger.exception("live executor cycle failed")
                    executor.last_error = "cycle failed; see container logs"
                seen = await wait_for_signal(interval, seen, settings.data_dir)
        finally:
            balance_task.cancel()
            if board_task is not None:
                board_task.cancel()
            if prophetx_task is not None:
                prophetx_task.cancel()
