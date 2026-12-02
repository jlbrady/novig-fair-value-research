"""Multi-venue real-money mirror of ``ssd-paper-ev-best`` (docs/LIVE_MULTI_VENUE.md).

Switched off. ``serve`` builds this engine only when the owner's server ``.env`` sets
``LIVE_MIRROR_STRATEGY=ssd-paper-ev-best``; otherwise the executor mirrors the Kalshi-only
``ssd-paper-ev`` strategy as before. Remaining go-live items are in the doc.

What it does, per paper signal of the best-venue strategy:

1. **Options.** The paper trade names the venue with the most expected profit and stores the
   other venues' qualified candidates (``entry_alternatives``). Each becomes a venue option.
2. **Selection (best +EV).** Every option is re-priced at the live size ($1,
   ``limits.LIVE_STAKE``) with that venue's fee at that size. Options on venues not enabled for
   real money (``LIVE_VENUES``, Kalshi only by default) or not positive at the live size are
   dropped. The rest are ranked by expected profit per position, then displayed liquidity,
   then the fixed venue order (Kalshi, Novig, ProphetX).
3. **Pre-send check.** The best option's book is re-read (Kalshi, Novig); if the price moved
   past the paper price, the next-best option is tried. Never chased. ProphetX has no cheap
   book read (one request per second per endpoint), and its fill-or-kill limit order cannot
   fill worse than the paper price, so a stale price just doesn't fill.
4. **Limits.** Every venue shares one risk book: the existing $1 bet size, 50 open positions,
   one position per game (keyed on the Kalshi game, which every option maps to), the $100
   daily loss and one order in flight (``nfr.live.executor.unconfirmed_orders``).
5. **Send.** Exactly one order on one venue: Kalshi IOC (``KalshiTrader``), Novig IOC
   (``NovigTrader``), ProphetX fill-or-kill (``ProphetXTrader``). Nothing can rest, so nothing
   needs cancelling. A refusal is recorded; an ambiguous answer is recorded as ``unknown`` and
   disarms, exactly like Kalshi, and is never resent.
6. **Confirm.** Novig/ProphetX answer "accepted", never "filled": the engine reads the order
   until it is final (and the venue position for a fill) before anything else is sent.

7. **Settle.** Novig/ProphetX positions settle from the venue's own record (Novig market
   history; ProphetX ``get_order`` ``winning_status``), so the shared daily loss limit sees
   realized P&L on every venue.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from nfr.live import control, limits
from nfr.live import novig_trader as nv
from nfr.live import prophetx_trader as px
from nfr.live.executor import (
    EXECUTOR_ACTOR,
    Executor,
    Plan,
    Signal,
    _trim,
    _utc,
    client_order_id,
    live_fee_per_contract,
    risk_snapshot,
    unconfirmed_orders,
)
from nfr.live.venue import VenueError, VenueRefusal, executable_offer, order_for_contract
from nfr.paper_best import BEST_STRATEGY_ID
from nfr.paper_demo import contract_side_for, venue_game_key
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow, EventRow, LiveOrderRow, MarketRow
from nfr.safety import live_venues
from nfr.venues import KALSHI, NOVIG, PROPHETX, VENUE_ORDER
from nfr.venues.fees import VenueFees, fee_for, settlement_fee

logger = logging.getLogger(__name__)

MULTI_EXECUTOR_VERSION = "live-best-0.1.0"
# ProphetX is sent without a pre-send book read, so its paper quote must be recent.
PROPHETX_MAX_QUOTE_AGE_SECONDS = Decimal(30)
NOVIG_CONFIRM_POLLS = 10  # x 0.5 s
NOVIG_CONFIRM_SPACING = 0.5
PROPHETX_CONFIRM_POLLS = 8  # x ~1.1 s (paced per endpoint by the trader)
ZERO = Decimal(0)
ONE = Decimal(1)


# -- options and selection (pure) -----------------------------------------------------------


@dataclass(frozen=True)
class VenueOption:
    venue: str
    ticker: str  # Kalshi ticker | Novig marketId | ProphetX event:market:line key
    outcome_id: str | None  # Novig outcomeId | ProphetX strike_id
    selection: str
    yes_side: str | None
    ask: Decimal  # probability price paid per $1 payout
    ask_american: str | None
    robust_fair: Decimal
    paper_fee_per_contract: Decimal
    liquidity: Decimal | None
    game_key: str | None  # Kalshi game key: one position per game across venues
    quote_age_seconds: Decimal | None = None


@dataclass(frozen=True)
class LiveSize:
    option: VenueOption
    contracts: Decimal  # $1-payout contracts bought
    stake: Decimal  # dollars at risk
    fee_per_contract: Decimal
    ev_per_contract: Decimal
    expected_profit: Decimal
    reason: str | None = None

    def summary(self) -> dict[str, Any]:
        return {
            "venue": self.option.venue,
            "ticker": self.option.ticker,
            "ask": str(self.option.ask),
            "contracts": str(self.contracts),
            "stake": str(self.stake),
            "fee_per_contract": str(self.fee_per_contract),
            "expected_profit": str(self.expected_profit),
            "reason": self.reason,
        }


def _dec(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        result = Decimal(str(value))
    except (ArithmeticError, ValueError):
        return None
    return result if result.is_finite() else None


def _game_key(venue: str, ticker: str | None, settlement_ref: str | None) -> str | None:
    return venue_game_key(ticker if venue == KALSHI else settlement_ref)


def option_from_summary(
    summary: dict, *, selection: str, yes_side: str | None
) -> VenueOption | None:
    """A qualified paper alternative (``Candidate.summary``) as a venue option, or None."""

    if not summary.get("qualified"):
        return None
    venue = str(summary.get("venue") or "").lower()
    ask, ev, fee = (_dec(summary.get(k)) for k in ("ask", "ev_per_contract", "fee_per_contract"))
    ticker = summary.get("ticker")
    if venue not in VENUE_ORDER or None in (ask, ev, fee) or not ticker:
        return None
    if str(summary.get("side") or "").upper() != str(selection).upper():
        return None  # a different outcome of the event: not this signal's position
    return VenueOption(
        venue=venue,
        ticker=str(ticker),
        outcome_id=summary.get("outcome_id"),
        selection=str(selection),
        yes_side=summary.get("yes_side") or yes_side,
        ask=ask,
        ask_american=summary.get("ask_american"),
        robust_fair=ev + ask + fee,
        paper_fee_per_contract=fee,
        liquidity=_dec(summary.get("liquidity")),
        game_key=_game_key(venue, str(ticker), summary.get("settlement_ref_ticker")),
    )


def live_size(option: VenueOption, fees: VenueFees | None) -> LiveSize:
    """The option at the live $1 size, with that venue's fee at that size (pure)."""

    def no(reason: str, contracts=ZERO, stake=ZERO, fee=ZERO) -> LiveSize:
        return LiveSize(option, contracts, stake, fee, ZERO, ZERO, reason)

    ask = option.ask
    if not ZERO < ask < ONE:
        return no(f"price {ask} is outside (0, 1)")
    if fees is None:
        return no(f"no fee schedule for {option.venue}")
    if option.venue != KALSHI and not fees.fee_verified:
        return no(f"{option.venue} fee schedule {fees.schedule_version} is not verified")
    if option.venue == KALSHI:
        contracts = limits.order_count(ask)
        if contracts < 1:
            return no(f"${limits.LIVE_STAKE} buys no whole contract at {ask}")
        fee = live_fee_per_contract(ask, contracts, option.paper_fee_per_contract)
        stake = contracts * ask
    elif option.venue == NOVIG:
        if not nv.on_grid(ask):
            return no(f"price {ask} is not on Novig's grid")
        try:
            uuid.UUID(str(option.outcome_id))
        except ValueError:
            return no("Novig outcome id missing or malformed")
        contracts = limits.order_count(ask)  # whole contracts: the shared limits' rule
        if contracts < 1:
            return no(f"${limits.LIVE_STAKE} buys no whole contract at {ask}")
        quote = fee_for(fees, price=ask, quantity=contracts)
        fee = None if quote is None else quote.per_contract
        stake = contracts * ask
    elif option.venue == PROPHETX:
        if not option.outcome_id:
            return no("ProphetX strike id missing")
        try:
            px.american_price(ask, option.ask_american)
        except (ValueError, ArithmeticError):
            return no(f"ProphetX price {option.ask_american} does not match {ask}")
        age = option.quote_age_seconds
        if age is None or age > PROPHETX_MAX_QUOTE_AGE_SECONDS:
            return no(f"ProphetX quote age {age}s exceeds {PROPHETX_MAX_QUOTE_AGE_SECONDS}s")
        stake = px.stake_for(limits.LIVE_STAKE)
        contracts = stake / ask
        # Commission on net winnings, rounded to the cent, charged only on a win.
        win_fee = settlement_fee(fees, stake=stake, payout=contracts, quoted_total=ZERO)
        fee = option.robust_fair * win_fee / contracts
    else:
        return no(f"unknown venue {option.venue}")
    if fee is None:
        return no("fee could not be computed at the live size", contracts, stake)
    if option.liquidity is not None and option.venue != PROPHETX and option.liquidity < contracts:
        return no("displayed size does not cover the live quantity", contracts, stake, fee)
    ev = option.robust_fair - ask - fee
    expected = contracts * ev
    if ev <= 0:
        return LiveSize(
            option,
            contracts,
            stake,
            fee,
            ev,
            expected,
            f"expected profit {ev:.4f}/contract at the live size is not positive",
        )
    return LiveSize(option, contracts, stake, fee, ev, expected)


def rank(sizes: list[LiveSize]) -> list[LiveSize]:
    """Qualified options, best first: expected profit, liquidity, then venue order."""

    return sorted(
        (s for s in sizes if s.reason is None),
        key=lambda s: (
            -s.expected_profit,
            -(s.option.liquidity or ZERO),
            VENUE_ORDER.index(s.option.venue),
        ),
    )


def choose(
    options: list[VenueOption], enabled: frozenset[str], fees_by_venue: dict[str, VenueFees]
) -> tuple[list[LiveSize], list[LiveSize]]:
    """``(ranked qualified sizes, every size considered)`` for one signal (pure)."""

    considered = []
    for option in options:
        if option.venue not in enabled:
            considered.append(
                LiveSize(
                    option,
                    ZERO,
                    ZERO,
                    ZERO,
                    ZERO,
                    ZERO,
                    f"{option.venue} is not enabled for real money (LIVE_VENUES)",
                )
            )
            continue
        considered.append(live_size(option, fees_by_venue.get(option.venue)))
    return rank(considered), considered


# -- signals ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class BestSignal:
    base: Signal
    options: tuple[VenueOption, ...]
    paper_venue: str


def best_signals(session, *, armed_at: datetime, now: datetime) -> list[BestSignal]:
    """``ssd-paper-ev-best`` paper trades since arming, in the signal window, not mirrored."""

    window_start = max(armed_at, now - timedelta(seconds=float(limits.LIVE_MAX_SIGNAL_AGE_SECONDS)))
    mirrored = select(LiveOrderRow.demo_trade_id)
    rows = session.execute(
        select(DemoTradeRow, MarketRow, EventRow)
        .join(MarketRow, MarketRow.market_id == DemoTradeRow.market_id)
        .join(EventRow, EventRow.event_id == DemoTradeRow.event_id)
        .where(
            DemoTradeRow.strategy_id == BEST_STRATEGY_ID,
            DemoTradeRow.status == "open",
            DemoTradeRow.data_environment == "live",
            DemoTradeRow.entry_audit.is_(None),
            DemoTradeRow.created_at >= window_start,
            DemoTradeRow.demo_trade_id.not_in(mirrored),
        )
        .order_by(DemoTradeRow.entry_expected_return.desc(), DemoTradeRow.created_at)
    ).all()
    out = []
    for trade, market, event in rows:
        if _utc(trade.created_at) < armed_at:
            continue
        signal = Signal(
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
        out.append(BestSignal(signal, tuple(trade_options(trade, market)), trade.venue or KALSHI))
    return out


def trade_options(trade, market) -> list[VenueOption]:
    """The paper trade's own venue and its qualified alternatives, as venue options."""

    ref = trade.venue_ref or {}
    venue = str(trade.venue or KALSHI).lower()
    options = []
    ask = _dec(trade.entry_price)
    ev, fee = _dec(trade.entry_expected_return), _dec(trade.entry_fee_per_contract)
    ticker = ref.get("ticker") or (market.venue_ticker if venue == KALSHI else None)
    if ask is not None and ev is not None and fee is not None and ticker:
        options.append(
            VenueOption(
                venue=venue,
                ticker=str(ticker),
                outcome_id=ref.get("outcome_id"),
                selection=trade.selection,
                yes_side=market.yes_side,
                ask=ask,
                ask_american=ref.get("ask_american"),
                robust_fair=ev + ask + fee,
                paper_fee_per_contract=fee,
                liquidity=_dec(trade.entry_available_liquidity),
                game_key=_game_key(venue, str(ticker), ref.get("settlement_ref_ticker")),
                quote_age_seconds=_dec(ref.get("venue_quote_age_seconds")),
            )
        )
    for summary in trade.entry_alternatives or []:
        option = option_from_summary(summary, selection=trade.selection, yes_side=market.yes_side)
        if option is not None and option.venue != venue:
            options.append(option)
    return options


# -- settlement (pure) ------------------------------------------------------------------------

SETTLE_NOVIG_PER_PASS = 5
SETTLE_PROPHETX_PER_PASS = 3  # get_order is paced 1.1 s apart
STUCK_AFTER = timedelta(hours=48)
PROPHETX_FINAL = frozenset({"settled", "closed", "manually_settled"})
PROPHETX_REFUNDS = frozenset({"push", "draw", "no_result"})


@dataclass(frozen=True)
class Settlement:
    state: str  # settled | pending | unresolved
    result: str | None = None  # win | loss | push | fmv:<price> | draw | no_result | void
    payout: Decimal | None = None  # dollars received for the position
    fees: Decimal | None = None  # venue-reported total fee to record; None keeps the fill fee
    note: str | None = None


def novig_settlement(
    market: dict, outcome_id: str, contracts: Decimal, cost: Decimal
) -> Settlement:
    """Novig market history -> settlement of one held outcome (docs.novig.com history API).

    ``WIN`` pays $1 per contract, ``LOSS`` nothing, ``PUSH`` "refunds every fill at its cost",
    a decimal grade is fair-market value (that price x $1). ``TBD`` or an unsettled market is
    pending. Anything else is unresolved: never guessed.
    """

    status = str(market.get("status") or "").upper()
    outcome = next(
        (o for o in market.get("outcomes") or [] if o.get("outcomeId") == outcome_id), None
    )
    if outcome is None:
        if status == "SETTLED":
            return Settlement("unresolved", note="settled Novig market lacks our outcome")
        return Settlement("pending")
    grade = str(outcome.get("status") or "").upper()
    if status != "SETTLED" or grade in {"", "TBD"}:
        return Settlement("pending")
    if grade == "WIN":
        return Settlement("settled", "win", contracts)
    if grade == "LOSS":
        return Settlement("settled", "loss", ZERO)
    if grade == "PUSH":
        return Settlement("settled", "push", Decimal(cost))
    price = _dec(grade)
    if price is not None and ZERO <= price <= ONE:
        return Settlement("settled", f"fmv:{price}", price * contracts)
    return Settlement("unresolved", note=f"unrecognized Novig grade {grade!r}")


def prophetx_settlement(
    state: px.ProphetXOrderState, contracts: Decimal, stake: Decimal, fees: VenueFees | None
) -> Settlement:
    """ProphetX order (``get_order``) -> settlement (docs.prophetx.co meaning-of-enums).

    ``profit``/``manually_won`` pay the stake plus winnings ($1 per contract); ``loss``/
    ``manually_lost`` nothing; ``push``/``draw``/``no_result`` return the stake; a ``void``
    order is refunded. The commission is the order's own ``fee`` when reported, else 2% of net
    winnings rounded to the cent (the fee schedule).
    """

    if state.status == "void":
        return Settlement("settled", "void", Decimal(stake), ZERO)
    outcome = state.winning_status
    if state.status not in PROPHETX_FINAL or outcome in {None, "tbd"}:
        return Settlement("pending")
    if outcome in {"profit", "manually_won"}:
        fee = state.fee
        if fee is None and fees is not None:
            fee = settlement_fee(fees, stake=stake, payout=contracts, quoted_total=ZERO)
        return Settlement("settled", "win", contracts, fee)
    if outcome in {"loss", "manually_lost"}:
        return Settlement("settled", "loss", ZERO, state.fee if state.fee is not None else ZERO)
    if outcome in PROPHETX_REFUNDS:
        return Settlement("settled", outcome, Decimal(stake), state.fee or ZERO)
    return Settlement("unresolved", note=f"unrecognized ProphetX winning_status {outcome!r}")


def apply_settlement(row: LiveOrderRow, result: Settlement, now: datetime) -> int:
    """Write a settlement onto an open live position; 1 if it changed."""

    started = _utc(row.scheduled_start)
    if result.state == "settled":
        if result.fees is not None:
            row.fees = result.fees
        row.payout = result.payout
        row.net_pnl = Decimal(result.payout) - Decimal(row.fill_cost) - Decimal(row.fees)
        row.market_result = result.result
        row.settled_at = now
        row.position_status = "settled"
        return 1
    note = result.note
    if note is None and now - started > STUCK_AFTER:
        note = "not settled by the venue 48 h after the start; check the venue account"
    if note and note not in (row.error or ""):
        # Stays open (and counted against the limits) until the venue settles it: real money
        # may still be at stake, so its capacity is never released on a guess.
        row.error = f"{row.error} | {note}" if row.error else note
        return 1
    return 0


# -- the engine -------------------------------------------------------------------------------


@dataclass
class MultiVenueExecutor:
    """Sends each best-venue signal to the best enabled venue (``Executor.multi``)."""

    kalshi: Executor  # the Kalshi executor: its trader, its reconcile/settle, its disarm
    fees_by_venue: dict[str, VenueFees]
    novig: nv.NovigTrader | None = None
    prophetx: px.ProphetXTrader | None = None
    environ: dict | None = None
    sleep: Any = asyncio.sleep
    counters: dict[str, int] = field(default_factory=dict)
    last_error: str | None = None
    problems: dict[str, str] = field(default_factory=dict)  # why a venue client is absent
    version: str = MULTI_EXECUTOR_VERSION

    @property
    def database_url(self):
        return self.kalshi.database_url

    def _session(self):
        return db.session_scope(self.database_url)

    def _count(self, key: str) -> None:
        self.counters[key] = self.counters.get(key, 0) + 1

    def enabled(self) -> frozenset[str]:
        """Venues named in LIVE_VENUES whose client is present."""

        present = {
            KALSHI: self.kalshi.trader is not None,
            NOVIG: self.novig is not None,
            PROPHETX: self.prophetx is not None,
        }
        return frozenset(v for v in live_venues(self.environ) if present.get(v))

    async def trade(self, state: control.ControlState, now: datetime, summary: dict) -> None:
        with self._session() as session:
            signals = best_signals(session, armed_at=state.armed_at, now=now)
            unconfirmed = unconfirmed_orders(session)
        if not signals:
            return
        if unconfirmed:
            summary["deferred"] = len(signals)
            return
        sent = 0
        for signal in signals:
            if sent >= limits.LIVE_MAX_ORDERS_PER_CYCLE:
                break
            outcome = await self.execute(signal, state, now)
            summary.setdefault("orders" if outcome.get("sent") else "skipped", []).append(outcome)
            sent += 1 if outcome.get("sent") else 0
            if outcome.get("stop") or outcome.get("status") in {
                "filled",
                "partial",
                "unknown",
                "acknowledged",
            }:
                break  # one order in flight: confirm before anything else is sent

    def _static_reason(self, signal: Signal, now: datetime) -> str | None:
        if signal.scheduled_start is None or signal.scheduled_start <= now:
            return "event has started"
        age = Decimal(str((now - signal.written_at).total_seconds()))
        if age > limits.LIVE_MAX_SIGNAL_AGE_SECONDS:
            return f"signal is {age:.1f}s old (limit {limits.LIVE_MAX_SIGNAL_AGE_SECONDS}s)"
        quote_age = Decimal(str((now - signal.opened_at).total_seconds()))
        if quote_age > limits.LIVE_MAX_QUOTE_AGE_SECONDS:
            return f"scan is {quote_age:.0f}s old (limit {limits.LIVE_MAX_QUOTE_AGE_SECONDS}s)"
        return None

    async def execute(self, best: BestSignal, state: control.ControlState, now: datetime) -> dict:
        signal = best.base
        ranked, considered = choose(list(best.options), self.enabled(), self.fees_by_venue)
        result: dict[str, Any] = {
            "demo_trade_id": signal.demo_trade_id,
            "paper_venue": best.paper_venue,
            "considered": [s.summary() for s in considered],
        }
        reason = self._static_reason(signal, now)
        chosen: LiveSize | None = None
        if reason is None and not ranked:
            reason = "no enabled venue offers positive expected profit at the live size"
        if reason is None:
            for size in ranked:
                moved = await self.book_check(size)
                if moved is None:
                    chosen = size
                    break
                result.setdefault("price_moved", []).append({size.option.venue: moved})
            if chosen is None:
                reason = "price moved on every qualifying venue; not chased"
        balance = None
        if reason is None and chosen.option.venue == KALSHI:
            balance, reason = await self._kalshi_funds(signal, chosen, now)
        with self._session() as session:
            current = control.read_control(session)
            if not current.armed or current.armed_at != state.armed_at:
                return {**result, "reason": "disarmed", "stop": True}
            if reason is None:
                snapshot = risk_snapshot(session, now, balance)
                reason = self._risk_reason(snapshot, chosen)
            row = self._row(signal, chosen, now, status="skipped" if reason else "pending_submit")
            row.error = reason
            session.add(row)
        if reason is not None:
            self._count("skipped")
            return {**result, "reason": reason}
        result.update(
            {"venue": chosen.option.venue, "expected_profit": str(chosen.expected_profit)}
        )
        if chosen.option.venue == KALSHI:
            return {**result, **await self.kalshi._send(row, now)}
        return {**result, **await self._send_exchange(row, chosen, now)}

    async def _kalshi_funds(
        self, signal: Signal, size: LiveSize, now: datetime
    ) -> tuple[Decimal | None, str | None]:
        """Kalshi's balance and the market's exchange shard, as the Kalshi executor checks."""

        try:
            self.kalshi.balance, self.kalshi.shard_balances = await self.kalshi.trader.balances()
        except VenueError as error:
            if error.auth:
                self.kalshi._disarm(
                    f"trade key refused by Kalshi reading the balance: {error}", now
                )
            return None, f"could not read the Kalshi balance: {error}"
        option = size.option
        kalshi_signal = replace(signal, ticker=option.ticker, entry_price=option.ask)
        plan = Plan(
            signal=kalshi_signal,
            contract_side=contract_side_for(option.selection, option.yes_side),
            count=size.contracts,
            reason=None,
        )
        return await self.kalshi.shard_check(kalshi_signal, plan)

    @staticmethod
    def _risk_reason(snapshot: limits.RiskSnapshot, size: LiveSize) -> str | None:
        option = size.option
        if option.venue == PROPHETX:
            return limits.check_stake_order(snapshot, option.game_key, size.stake)
        return limits.check_order(
            snapshot,
            limits.OrderRequest(
                ticker=option.ticker,
                game_key=option.game_key,
                contract_price=option.ask,
                count=size.contracts,
            ),
        )

    async def book_check(self, size: LiveSize) -> str | None:
        """Reason the venue no longer offers the paper price, or None (send)."""

        option = size.option
        try:
            if option.venue == KALSHI:
                side = contract_side_for(option.selection, option.yes_side)
                if side is None:
                    return f"selection {option.selection} does not map to YES/NO"
                best, available = executable_offer(
                    await self.kalshi.trader.orderbook(option.ticker), side, option.ask
                )
            elif option.venue == NOVIG:
                best, available = nv.book_offer(
                    await self.novig.orderbook(option.ticker), str(option.outcome_id), option.ask
                )
            else:
                return None  # ProphetX: fill-or-kill at the paper price cannot fill worse
        except VenueError as error:
            return f"could not re-read the {option.venue} book: {error}"
        if available > 0:
            return None
        self._count("skipped_price_moved")
        return f"best ask {best} is above the paper price {option.ask}"

    def _row(self, signal: Signal, size: LiveSize | None, now: datetime, *, status: str):
        identity = client_order_id(signal.demo_trade_id)
        option = size.option if size else None
        venue = option.venue if option else None
        side = "yes"
        book_side, order_price = "buy", option.ask if option else signal.entry_price
        if option is not None and venue == KALSHI:
            side = contract_side_for(option.selection, option.yes_side) or "yes"
            order = order_for_contract(
                option.ticker, side, option.ask, max(size.contracts, ONE), "x"
            )
            book_side, order_price = order.book_side, order.order_price
        elif option is not None:
            side = "outcome"
        return LiveOrderRow(
            live_order_id="live_" + identity[4:36],
            client_order_id=identity,
            demo_trade_id=signal.demo_trade_id,
            strategy_id=signal.strategy_id,
            strategy_version=signal.strategy_version,
            venue_ticker=option.ticker if option else (signal.ticker or ""),
            game_key=option.game_key if option else venue_game_key(signal.ticker),
            event_id=signal.event_id,
            market_id=signal.market_id,
            selection=signal.selection,
            contract_side=side,
            book_side=book_side,
            order_price=order_price,
            contract_price=option.ask if option else signal.entry_price,
            requested_count=size.contracts if size else ZERO,
            max_cost=size.stake if size else ZERO,
            expected_profit_per_contract=size.ev_per_contract if size else signal.expected_profit,
            scheduled_start=signal.scheduled_start,
            signal_opened_at=signal.opened_at,
            signal_age_seconds=Decimal(str(round((now - signal.written_at).total_seconds(), 3))),
            status=status,
            submitted_at=now,
            position_status="none",
            venue=venue,
            venue_outcome_id=option.outcome_id if option else None,
        )

    # -- Novig / ProphetX send and confirm -----------------------------------------------------

    async def _send_exchange(self, row: LiveOrderRow, size: LiveSize, now: datetime) -> dict:
        option = size.option
        result: dict[str, Any] = {
            "ticker": option.ticker,
            "price": str(option.ask),
            "contracts": str(size.contracts),
            "sent": True,
        }
        try:  # built before anything is sent: a malformed order is a plain rejection
            if option.venue == NOVIG:
                order = nv.NovigOrder(
                    str(option.outcome_id),
                    option.ask,
                    nv.contracts_to_qty(size.contracts),
                    nv.client_id_for(row.demo_trade_id),
                )
                order.body()
            else:
                order = px.ProphetXOrder(
                    str(option.outcome_id),
                    px.american_price(option.ask, option.ask_american),
                    size.stake,
                    px.external_id_for(row.demo_trade_id),
                )
                order.body()
        except (ValueError, ArithmeticError) as error:
            refusal = VenueRefusal(f"order not built, nothing sent: {error}", status=None)
            return self.kalshi._submission_failed(row, refusal, now, result)
        try:
            if option.venue == NOVIG:
                order_id = await self.novig.create_order(order)
                response: dict[str, Any] = {"orderId": order_id, "clientId": order.client_id}
            else:
                first = await self.prophetx.create_order(order)
                order_id = first.order_id
                response = {"order_id": order_id, "status": first.status}
        except VenueError as error:
            return self.kalshi._submission_failed(row, error, now, result)
        except Exception as error:  # noqa: BLE001 - anything else after sending is ambiguous
            return self.kalshi._submission_failed(
                row, VenueError(f"{type(error).__name__}: {error}"), now, result
            )
        self.kalshi.consecutive_errors = 0
        with self._session() as session:
            stored = session.get(LiveOrderRow, row.live_order_id)
            stored.venue_order_id = order_id
            stored.acknowledged_at = datetime.now(UTC)
            stored.venue_response = _trim(response)
            stored.status = "acknowledged"
        outcome = await self.confirm(row.live_order_id, now)
        result.update(outcome)
        return result

    async def confirm(self, live_order_id: str, now: datetime) -> dict:
        """Read an acknowledged order until final (bounded); record the fill."""

        with self._session() as session:
            row = session.get(LiveOrderRow, live_order_id)
            venue, order_id, outcome_id = row.venue, row.venue_order_id, row.venue_outcome_id
        state = None
        if venue == NOVIG:
            for _ in range(NOVIG_CONFIRM_POLLS):
                await self.sleep(NOVIG_CONFIRM_SPACING)
                try:
                    state = await self.novig.order(order_id)
                except VenueError as error:
                    if error.status == 404:
                        continue  # replica lag right after the 201
                    self.last_error = f"novig order {order_id}: {error}"
                    break
                if state.terminal:
                    break
            if state is None or not state.terminal:
                return {"status": "acknowledged"}
            problem = None
            if state.filled_contracts > 0:
                # Like Kalshi: a fill counts only once the venue position shows it.
                try:
                    positions = await self.novig.positions()
                except VenueError as error:
                    self.last_error = f"novig positions: {error}"
                    return {"status": "acknowledged"}  # read again next cycle
                held = sum(
                    int(p.get("qty") or 0) for p in positions if p.get("outcomeId") == outcome_id
                )
                if held < state.qty - state.remaining:
                    problem = (
                        f"Novig position holds {held} of the {state.qty - state.remaining} "
                        "contracts (1-cent units) the order filled"
                    )
            return self._record(live_order_id, state.filled_contracts, state, now, problem)
        for _ in range(PROPHETX_CONFIRM_POLLS):
            try:
                state = await self.prophetx.order(order_id)
            except VenueError as error:
                if error.status == 404:
                    continue  # the reporting copy lags a few seconds
                self.last_error = f"prophetx order {order_id}: {error}"
                break
            if state.done:
                break
        if state is None or not state.done:
            return {"status": "acknowledged"}
        with self._session() as session:
            ask = Decimal(session.get(LiveOrderRow, live_order_id).contract_price)
        filled_stake = state.filled_quantity
        return self._record(live_order_id, filled_stake / ask if filled_stake else ZERO, state, now)

    def _record(
        self, live_order_id: str, contracts: Decimal, state, now: datetime, problem=None
    ) -> dict:
        with self._session() as session:
            row = session.get(LiveOrderRow, live_order_id)
            final = {k: (None if v is None else str(v)) for k, v in vars(state).items()}
            row.venue_response = {**(row.venue_response or {}), "final": final}
            row.filled_count = contracts
            row.fill_cost = contracts * Decimal(row.contract_price)  # at most the limit
            fees = self.fees_by_venue.get(row.venue)
            fee = None
            if row.venue == NOVIG and fees is not None and contracts > 0:
                quote = fee_for(fees, price=Decimal(row.contract_price), quantity=contracts)
                fee = None if quote is None else quote.per_contract * contracts
            row.fees = fee or ZERO  # ProphetX: commission at settlement, not at the fill
            if contracts <= 0:
                row.status, row.fills_reconciled = "no_fill", True
            else:
                full = contracts >= Decimal(row.requested_count)
                row.status = "filled" if full else "partial"
                row.position_status = "open"
                row.fills_reconciled = True  # the venue's own order record is the fill
            if contracts > Decimal(row.requested_count) * Decimal("1.0001"):
                problem = f"venue filled {contracts} on an order for {row.requested_count}"
            if problem:
                row.error = problem
        self._count("orders_" + ("filled" if contracts > 0 else "no_fill"))
        if problem:
            self.kalshi._disarm(problem, now)
            return {"status": "filled", "filled": str(contracts), "stop": True}
        return {"status": "no_fill" if contracts <= 0 else "filled", "filled": str(contracts)}

    async def settle(self, now: datetime) -> int:
        """Settle open Novig/ProphetX positions from each venue's own record (GET only)."""

        with self._session() as session:
            rows = [
                (r.live_order_id, r.venue, r.venue_ticker, r.venue_outcome_id, r.venue_order_id)
                for r in session.scalars(
                    select(LiveOrderRow)
                    .where(
                        LiveOrderRow.venue.in_((NOVIG, PROPHETX)),
                        LiveOrderRow.position_status == "open",
                        LiveOrderRow.scheduled_start <= now,
                    )
                    .order_by(LiveOrderRow.scheduled_start)
                ).all()
            ]
        changed = 0
        novig_rows = [r for r in rows if r[1] == NOVIG][:SETTLE_NOVIG_PER_PASS]
        prophetx_rows = [r for r in rows if r[1] == PROPHETX][:SETTLE_PROPHETX_PER_PASS]
        markets: dict[str, dict] = {}
        for live_order_id, _venue, market_id, outcome_id, _order_id in novig_rows:
            if self.novig is None:
                break
            try:
                if market_id not in markets:
                    markets[market_id] = await self.novig.settled_market(market_id)
            except VenueError as error:
                self.last_error = f"settle novig {market_id}: {error}"
                continue
            with self._session() as session:
                row = session.get(LiveOrderRow, live_order_id)
                result = novig_settlement(
                    markets[market_id],
                    str(outcome_id),
                    Decimal(row.filled_count),
                    Decimal(row.fill_cost),
                )
                changed += apply_settlement(row, result, now)
        for live_order_id, _venue, _ticker, _outcome, order_id in prophetx_rows:
            if self.prophetx is None or not order_id:
                break
            try:
                state = await self.prophetx.order(order_id)
            except VenueError as error:
                self.last_error = f"settle prophetx {order_id}: {error}"
                continue
            with self._session() as session:
                row = session.get(LiveOrderRow, live_order_id)
                result = prophetx_settlement(
                    state,
                    Decimal(row.filled_count),
                    Decimal(row.fill_cost),
                    self.fees_by_venue.get(PROPHETX),
                )
                changed += apply_settlement(row, result, now)
        return changed

    async def reconcile(self, now: datetime) -> int:
        """Finish orders left ``acknowledged`` by a previous cycle (bounded per cycle)."""

        with self._session() as session:
            pending = [
                (row.live_order_id, _utc(row.submitted_at))
                for row in session.scalars(
                    select(LiveOrderRow).where(
                        LiveOrderRow.venue.in_((NOVIG, PROPHETX)),
                        LiveOrderRow.status == "acknowledged",
                    )
                ).all()
            ]
        done = 0
        for live_order_id, submitted in pending[:3]:
            outcome = await self.confirm(live_order_id, now)
            if outcome.get("status") != "acknowledged":
                done += 1
            elif (now - submitted).total_seconds() > limits.LIVE_FILL_CONFIRM_SECONDS:
                with self._session() as session:
                    row = session.get(LiveOrderRow, live_order_id)
                    if row.error and "outcome not readable" in row.error:
                        continue  # disarmed once already; stays blocking until read
                    row.error = "outcome not readable within the confirmation window"
                self.kalshi._disarm(
                    f"order {live_order_id} was accepted but its outcome was not readable within "
                    f"{limits.LIVE_FILL_CONFIRM_SECONDS}s; check the venue account",
                    now,
                )
        return done


__all__ = [
    "EXECUTOR_ACTOR",
    "MULTI_EXECUTOR_VERSION",
    "BestSignal",
    "LiveSize",
    "MultiVenueExecutor",
    "VenueOption",
    "best_signals",
    "choose",
    "live_size",
    "option_from_summary",
    "rank",
    "trade_options",
]
