"""Multi-venue real-money mirror of ``ssd-paper-ev-best`` (docs/LIVE_MULTI_VENUE.md).

Switched off. ``serve`` builds this engine only when the owner's server ``.env`` sets
``LIVE_MIRROR_STRATEGY=ssd-paper-ev-best``; otherwise the executor mirrors the Kalshi-only
``ssd-paper-ev`` strategy as before. Remaining go-live items are in the doc.

What it does, per paper signal of the best-venue strategy:

1. **Options.** The paper trade names the venue with the most expected profit and stores the
   other venues' qualified candidates (``entry_alternatives``). Each becomes a venue option.
2. **Selection (best +EV).** Every option is re-priced at the live size ($10,
   ``limits.LIVE_STAKE``) with that venue's fee at that size. Options on venues not enabled for
   real money (``LIVE_VENUES``, Kalshi only by default) or not positive at the live size are
   dropped. The rest are ranked by expected profit per position, then displayed liquidity,
   then the fixed venue order (Kalshi, Novig, ProphetX).
3. **Pre-send check.** The best option's book is re-read (Kalshi, Novig); if the price moved
   past the paper price, the next-best option is tried. Never chased. ProphetX has no cheap
   book read (one request per second per endpoint), and its fill-or-kill limit order cannot
   fill worse than the paper price, so a stale price just doesn't fill.
4. **Limits.** Every venue shares one risk book: the existing $10 bet size, 50 open positions,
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
   realized P&L on every venue. Settled positions are re-read for 7 days: a venue that
   re-grades a market (a stat correction, a void) is picked up and recorded as a correction.
8. **Unclear orders.** An order whose create answer was lost is looked up by the id we sent
   (Novig ``clientId`` in the order list; ProphetX ``external_id`` in the order history), then
   confirmed like any other. Not found within the venue's window: no order was placed.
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
from nfr.live.venue import VenueError, executable_offer, order_for_contract
from nfr.paper_best import BEST_STRATEGY_ID
from nfr.paper_demo import contract_side_for, venue_game_key
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow, EventRow, LiveOrderRow, MarketRow
from nfr.safety import live_venues
from nfr.venues import KALSHI, NOVIG, PROPHETX, VENUE_ORDER
from nfr.venues.fees import VenueFees, fee_for, settlement_fee

logger = logging.getLogger(__name__)

MULTI_EXECUTOR_VERSION = "live-best-0.4.0"  # 0.4.0: a book short of funds falls through
# ProphetX is sent without a pre-send book read, so its paper quote must be recent.
PROPHETX_MAX_QUOTE_AGE_SECONDS = Decimal(30)
NOVIG_CONFIRM_POLLS = 10  # x 0.5 s
# An order with a lost create answer: how long the venue may take to list it before we
# conclude it was never placed (ProphetX's reporting copy can lag tens of seconds).
UNKNOWN_LOOKUP_SECONDS = {"novig": 120, "prophetx": 300}
NOVIG_LOOKUP_STATUSES = ("FILLED", "CANCELED", "REJECTED", "OPEN", "PENDING")
# Novig refuses orders when the key holder's phone hasn't geolocated within 3 days (451).
# Novig is skipped for this long; Kalshi and ProphetX keep trading.
VENUE_PAUSE = timedelta(minutes=30)
# Novig's trading subaccount, read once a minute for the Live page, is trusted for routing
# while this recent; older, the order is sent and a refusal for funds pauses Novig.
NOVIG_BALANCE_MAX_AGE = timedelta(minutes=5)
# A charged fee above the model's by more than this disarms (config/venue_fees.yaml is wrong).
FEE_TOLERANCE = Decimal("0.01")
NOVIG_LOCATION_HELP = (
    "Novig's location check failed (451): open the Novig app on your phone so it "
    "geolocates (Novig needs a check at least every 3 days to place orders)"
)
NOVIG_BALANCE_HELP = (
    "Novig refused the order for insufficient balance: add funds to the sillysportsdash-live "
    "subaccount in Novig (Novig is skipped meanwhile; the other books keep trading)"
)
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


def _same_line(a: Any, b: Any) -> bool:
    """Two market lines (strikes) are the same line; both absent counts (moneyline)."""

    if a in (None, "") and b in (None, ""):
        return True
    left, right = _dec(a), _dec(b)
    return left is not None and right is not None and left == right


def option_from_summary(
    summary: dict,
    *,
    selection: str,
    yes_side: str | None,
    market_type: str | None = None,
    strike: Any = None,
) -> VenueOption | None:
    """A qualified paper alternative (``Candidate.summary``) as a venue option, or None.

    Only the SAME bet as the paper trade counts: same side, same market type and same line.
    The paper strategy records every candidate on the event (moneyline, spreads and totals at
    every line); an Under 219.5 is not an Under 221.5 and must never be bought in its place.
    """

    if not summary.get("qualified"):
        return None
    venue = str(summary.get("venue") or "").lower()
    ask, ev, fee = (_dec(summary.get(k)) for k in ("ask", "ev_per_contract", "fee_per_contract"))
    ticker = summary.get("ticker")
    if venue not in VENUE_ORDER or None in (ask, ev, fee) or not ticker:
        return None
    if str(summary.get("side") or "").upper() != str(selection).upper():
        return None  # a different outcome of the event: not this signal's position
    if str(summary.get("market_type") or "").upper() != str(market_type or "").upper():
        return None  # a spread or total is not the moneyline (and vice versa)
    if not _same_line(summary.get("strike"), strike):
        return None  # same market type at another line: a different bet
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
        quote_age_seconds=_dec(summary.get("venue_quote_age_seconds")),
    )


def live_size(option: VenueOption, fees: VenueFees | None) -> LiveSize:
    """The option at the live $10 size, with that venue's fee at that size (pure)."""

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
    if ev <= 0 or ev < limits.LIVE_MIN_EV_PER_CONTRACT:
        return LiveSize(
            option,
            contracts,
            stake,
            fee,
            ev,
            expected,
            f"expected profit {ev:.4f}/contract at the live size is not positive"
            if ev <= 0
            else f"expected profit {ev:.4f}/contract at the live size is below the "
            f"{(limits.LIVE_MIN_EV_PER_CONTRACT * 100).normalize()}c minimum",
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
        option = option_from_summary(
            summary,
            selection=trade.selection,
            yes_side=market.yes_side,
            market_type=market.market_type,
            strike=market.strike,
        )
        if option is not None and option.venue != venue:
            options.append(option)
    return options


# -- settlement (pure) ------------------------------------------------------------------------

SETTLE_NOVIG_PER_PASS = 5
SETTLE_PROPHETX_PER_PASS = 3  # get_order is paced 1.1 s apart
# Each started ProphetX position is asked about at most this often (owner request 2026-12-05). It
# was every 5 s executor cycle: with games in progress, 3 get_order reads per cycle used most of
# the key's one request a second and pushed the price reads into 429s. A game takes hours, so a
# settlement is recorded within 5 minutes of ProphetX grading it.
PROPHETX_SETTLE_EVERY = timedelta(minutes=5)
STUCK_AFTER = timedelta(hours=48)
RECHECK_FOR = timedelta(days=7)  # re-read settled positions this long for re-grades
RECHECK_EVERY = timedelta(hours=6)
RECHECK_PER_PASS = 2  # per venue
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


def novig_charged(fills: list[dict]) -> tuple[int, Decimal, Decimal]:
    """``(qty in 1-cent units, cost $, fee $)`` summed over Novig fill records."""

    qty, cost, fee = 0, ZERO, ZERO
    for fill in fills:
        qty += int(fill.get("qty") or 0)
        cost += _dec(fill.get("cost")) or ZERO
        fee += _dec(fill.get("fee")) or ZERO  # absent on an uncharged fill
    return qty, cost, fee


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


def _recheck_due(last: Any, now: datetime) -> bool:
    if not last:
        return True
    try:
        moment = datetime.fromisoformat(str(last))
    except ValueError:
        return True
    return now - _utc(moment) >= RECHECK_EVERY


def apply_regrade(row: LiveOrderRow, result: Settlement, now: datetime) -> int:
    """Compare a re-read with a settled position; write a correction; 1 if it changed."""

    row.venue_response = {**(row.venue_response or {}), "recheck_at": now.isoformat()}
    if result.state != "settled":
        note = result.note or "the venue no longer reports this position as settled"
        if note not in (row.error or ""):
            row.error = f"{row.error} | re-check: {note}" if row.error else f"re-check: {note}"
        return 0
    fees = Decimal(row.fees) if result.fees is None else Decimal(result.fees)
    payout = Decimal(result.payout)
    if (
        result.result == row.market_result
        and payout == Decimal(row.payout or 0)
        and fees == Decimal(row.fees)
    ):
        return 0
    old_pnl = Decimal(row.net_pnl or 0)
    new_pnl = payout - Decimal(row.fill_cost) - fees
    correction = {
        "at": now.isoformat(),
        "from": {"result": row.market_result, "payout": str(row.payout), "net_pnl": str(old_pnl)},
        "to": {"result": result.result, "payout": str(payout), "net_pnl": str(new_pnl)},
    }
    row.venue_response = {
        **row.venue_response,
        "corrections": [*(row.venue_response.get("corrections") or []), correction],
    }
    note = (
        f"re-graded by the venue {now:%Y-%m-%d %H:%MZ}: {row.market_result} -> {result.result}, "
        f"P&L {old_pnl:+.2f} -> {new_pnl:+.2f}"
    )
    row.error = f"{row.error} | {note}" if row.error else note
    row.market_result, row.payout, row.fees, row.net_pnl = result.result, payout, fees, new_pnl
    # settled_at stays: the change (correction "at" now) counts toward today's realized P&L
    # (nfr.live.executor.realized_pnl_today), the old result stays on its own day.
    return 1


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
    paused: dict[str, tuple[datetime, str]] = field(default_factory=dict)  # until, why
    # Last time a venue refused for the owner's location (Novig 451): shown on the website.
    location_failed_at: dict[str, datetime] = field(default_factory=dict)
    pause_kinds: dict[str, str] = field(default_factory=dict)  # location | balance
    # Books the owner switched on (nfr.live.control.read_books), re-read every trading cycle.
    books: frozenset[str] = control.DEFAULT_BOOKS
    version: str = MULTI_EXECUTOR_VERSION
    # live_order_id -> when its settlement was last asked of ProphetX (PROPHETX_SETTLE_EVERY).
    prophetx_settle_checked: dict[str, datetime] = field(default_factory=dict)
    # Stakes (with fees) sent to Novig since its subaccount was last read (_novig_available).
    novig_sent: list[tuple[datetime, Decimal]] = field(default_factory=list)

    @property
    def database_url(self):
        return self.kalshi.database_url

    def _session(self):
        return db.session_scope(self.database_url)

    def _count(self, key: str) -> None:
        self.counters[key] = self.counters.get(key, 0) + 1

    def pause_for_location(self, venue: str, now: datetime) -> None:
        """The venue refused because of the owner's location (Novig 451): skip it for
        ``VENUE_PAUSE``; the other books keep trading. Never an order error."""

        self.paused[venue] = (now + VENUE_PAUSE, NOVIG_LOCATION_HELP)
        self.pause_kinds[venue] = "location"
        self.location_failed_at[venue] = now
        self._count("location_pauses")

    def pause_for_balance(self, venue: str, now: datetime) -> None:
        """Novig refused for insufficient balance (it has no balance read we may sign): skip it
        for ``VENUE_PAUSE`` and say why; never an order error."""

        self.paused[venue] = (now + VENUE_PAUSE, NOVIG_BALANCE_HELP)
        self.pause_kinds[venue] = "balance"
        self._count("balance_pauses")

    def enabled(self, now: datetime | None = None) -> frozenset[str]:
        """Books switched on by the owner, allowed in LIVE_VENUES, with a client, not paused."""

        present = {
            KALSHI: self.kalshi.trader is not None,
            NOVIG: self.novig is not None,
            PROPHETX: self.prophetx is not None,
        }
        now = now or datetime.now(UTC)
        return frozenset(
            v
            for v in live_venues(self.environ)
            if v in self.books
            and present.get(v)
            and not (v in self.paused and self.paused[v][0] > now)
        )

    def venue_status(self, now: datetime | None = None) -> dict[str, dict[str, Any]]:
        """Per venue, for the heartbeat and the website: wanted, ready, why not."""

        now = now or datetime.now(UTC)
        wanted = live_venues(self.environ)
        clients = {
            KALSHI: self.kalshi.trader is not None,
            NOVIG: self.novig is not None,
            PROPHETX: self.prophetx is not None,
        }
        enabled = self.enabled(now)
        out = {}
        for venue in VENUE_ORDER:
            pause = self.paused.get(venue)
            paused = pause is not None and pause[0] > now
            located = self.location_failed_at.get(venue)
            out[venue] = {
                "pause_kind": self.pause_kinds.get(venue) if paused else None,
                "location_failed_at": located.isoformat() if located else None,
                "switched_on": venue in self.books,
                "in_live_venues": venue in wanted,
                "client_ready": clients[venue],
                "trading": venue in enabled,
                "problem": (
                    f"paused until {pause[0].isoformat()}: {pause[1]}"
                    if paused
                    else None
                    if clients[venue]
                    else self.problems.get(venue)
                    or ("Kalshi trade key not loaded" if venue == KALSHI else "no client")
                ),
            }
        return out

    async def trade(self, state: control.ControlState, now: datetime, summary: dict) -> None:
        with self._session() as session:
            self.books = control.read_books(session)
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
        if signal.scheduled_start - now > limits.LIVE_MAX_TIME_TO_START:
            return f"event starts more than {limits.LIVE_MAX_TIME_TO_START.days} days ahead"
        age = Decimal(str((now - signal.written_at).total_seconds()))
        if age > limits.LIVE_MAX_SIGNAL_AGE_SECONDS:
            return f"signal is {age:.1f}s old (limit {limits.LIVE_MAX_SIGNAL_AGE_SECONDS}s)"
        quote_age = Decimal(str((now - signal.opened_at).total_seconds()))
        if quote_age > limits.LIVE_MAX_QUOTE_AGE_SECONDS:
            return f"scan is {quote_age:.0f}s old (limit {limits.LIVE_MAX_QUOTE_AGE_SECONDS}s)"
        return None

    async def execute(self, best: BestSignal, state: control.ControlState, now: datetime) -> dict:
        signal = best.base
        ranked, considered = choose(list(best.options), self.enabled(now), self.fees_by_venue)
        result: dict[str, Any] = {
            "demo_trade_id": signal.demo_trade_id,
            "paper_venue": best.paper_venue,
            "considered": [s.summary() for s in considered],
        }
        reason = self._static_reason(signal, now)
        chosen: LiveSize | None = None
        balance = None
        if reason is None and not ranked:
            reason = "no enabled venue offers positive expected profit at the live size"
        if reason is None:
            # Best first. A book whose price moved, or that lacks the cash for this order, is
            # passed over for the next qualifying one (owner request 2026-12-07); nothing is
            # ever chased to a worse price, and every book's own checks still apply.
            for size in ranked:
                moved = await self.book_check(size)
                if moved is not None:
                    result.setdefault("price_moved", []).append({size.option.venue: moved})
                    continue
                balance, reason, short = await self._funds(signal, size, now)
                if short:
                    self._count("skipped_short_of_funds")
                    result.setdefault("short_of_funds", []).append({size.option.venue: reason})
                    balance, reason = None, None
                    continue
                chosen = size
                break
            if chosen is None:
                # Keep what each book showed, so the skip explains itself on the Live page.
                passed = "; ".join(
                    f"{venue}: {why}"
                    for key in ("price_moved", "short_of_funds")
                    for item in result.get(key, [])
                    for venue, why in item.items()
                )
                reason = (
                    f"no qualifying venue has the funds or the price; not sent ({passed})"
                    if result.get("short_of_funds")
                    else f"price moved on every qualifying venue; not chased ({passed})"
                )
        with self._session() as session:
            current = control.read_control(session)
            if not current.armed or current.armed_at != state.armed_at:
                return {**result, "reason": "disarmed", "stop": True}
            if chosen is not None and chosen.option.venue not in control.read_books(session):
                # switched off since the cycle began: nothing is sent there
                reason = f"the {chosen.option.venue} book was switched off"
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

    async def _funds(
        self, signal: Signal, size: LiveSize, now: datetime
    ) -> tuple[Decimal | None, str | None, bool]:
        """``(balance for the limits, reason to skip, short of funds)`` for this book.

        ``short`` means the book lacks the cash for this order: the next qualifying book is
        tried instead. A balance that cannot be read is a skip as before, never a fallback.
        Kalshi and ProphetX: the balance read before every order (the limits check it again).
        Novig: the trading key reads no balance, so the trading subaccount as last read for
        the Live page (``nfr.live.balances``, once a minute) less what was sent to Novig since;
        when that read is missing or old the order is sent and a refusal pauses Novig.
        """

        venue = size.option.venue
        if venue == KALSHI:
            balance, reason = await self._kalshi_funds(signal, size, now)
            if reason is not None:
                # shard_check returns a balance with its reason only when the market's
                # exchange shard cannot cover the order; read failures carry no balance.
                return balance, reason, balance is not None
        elif venue == PROPHETX:
            balance, reason = await self._prophetx_funds(now)
            if reason is not None:
                return None, reason, False
        else:
            available = self._novig_available(now)
            needed = size.stake + size.contracts * size.fee_per_contract
            if available is not None and available < needed:
                return None, f"Novig subaccount ${available} does not cover ${needed:.2f}", True
            return None, None, False
        if balance is not None and balance < size.stake:
            return balance, f"venue balance ${balance} does not cover ${size.stake}", True
        return balance, None, False

    def _novig_available(self, now: datetime) -> Decimal | None:
        """Novig's trading subaccount as last read (if recent) less stakes sent since."""

        watch = getattr(self.kalshi, "balance_watch", None)
        book = (getattr(watch, "books", None) or {}).get(NOVIG) or {}
        value, read_at = _dec(book.get("subaccount")), book.get("subaccount_read_at")
        if value is None or not read_at:
            return None
        try:
            read = datetime.fromisoformat(read_at)
        except (TypeError, ValueError):
            return None
        if read.tzinfo is None:
            read = read.replace(tzinfo=UTC)
        if now - read > NOVIG_BALANCE_MAX_AGE:
            return None
        self.novig_sent = [(at, stake) for at, stake in self.novig_sent if at >= read]
        return value - sum((stake for _, stake in self.novig_sent), ZERO)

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

    async def _prophetx_funds(self, now: datetime) -> tuple[Decimal | None, str | None]:
        """ProphetX's balance before sending (an allowed GET)."""

        try:
            balance = await self.prophetx.balance(urgent=True)
        except VenueError as error:
            if error.auth:
                self.kalshi._disarm(
                    f"ProphetX refused the trade key reading the balance: {error}", now
                )
            return None, f"could not read the ProphetX balance: {error}"
        if balance is None:
            return None, "ProphetX balance unreadable"
        return balance, None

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
        }
        name = "Novig" if option.venue == NOVIG else "ProphetX"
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
            # Nothing was sent: a skip, never an order error or a sent order.
            reason = f"order not built, nothing sent: {error}"
            with self._session() as session:
                stored = session.get(LiveOrderRow, row.live_order_id)
                stored.status, stored.error, stored.fills_reconciled = "skipped", reason, True
            self._count("skipped")
            return {**result, "reason": reason}
        result["sent"] = True
        if option.venue == NOVIG:
            # Counted against the last subaccount read until the next one (_novig_available).
            self.novig_sent.append((now, size.stake + size.contracts * size.fee_per_contract))
        try:
            if option.venue == NOVIG:
                order_id = await self.novig.create_order(order)
                response: dict[str, Any] = {"orderId": order_id, "clientId": order.client_id}
            else:
                first = await self.prophetx.create_order(order)
                order_id = first.order_id
                response = {"order_id": order_id, "status": first.status}
        except VenueError as error:
            if option.venue == NOVIG and error.status == 451:
                self.pause_for_location(NOVIG, now)
                return self.kalshi._submission_failed(
                    row, error, now, result, name, count_error=False
                )
            if option.venue == NOVIG and getattr(error, "code", None) == "INSUFFICIENT_BALANCE":
                self.pause_for_balance(NOVIG, now)
                return self.kalshi._submission_failed(
                    row, error, now, result, name, count_error=False
                )
            return self.kalshi._submission_failed(row, error, now, result, name)
        except Exception as error:  # noqa: BLE001 - anything else after sending is ambiguous
            return self.kalshi._submission_failed(
                row, VenueError(f"{type(error).__name__}: {error}"), now, result, name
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
                except Exception as error:  # noqa: BLE001 - read again next cycle
                    self.last_error = f"novig order {order_id}: {type(error).__name__}: {error}"
                    break
                if state.terminal:
                    break
            if state is None or not state.terminal:
                return {"status": "acknowledged"}
            problem = None
            charged = None
            if state.filled_contracts > 0:
                # The fills as Novig charged them (cost may beat the limit; the fee is Novig's),
                # and, like Kalshi, a fill counts only once the venue position shows it.
                try:
                    fills = await self.novig.fills(order_id=order_id)
                    positions = await self.novig.positions()
                except Exception as error:  # noqa: BLE001 - read again next cycle
                    self.last_error = f"novig fills/positions: {error}"
                    return {"status": "acknowledged"}  # read again next cycle
                filled_qty = state.qty - state.remaining
                if not fills:
                    return {"status": "acknowledged"}  # the fills copy can lag the order
                charged = novig_charged(fills)
                if charged[0] != filled_qty:
                    problem = (
                        f"Novig fills total {charged[0]} of the {filled_qty} contracts "
                        "(1-cent units) the order reports filled"
                    )
                held = sum(
                    int(p.get("qty") or 0) for p in positions if p.get("outcomeId") == outcome_id
                )
                if problem is None and held < filled_qty:
                    problem = (
                        f"Novig position holds {held} of the {filled_qty} "
                        "contracts (1-cent units) the order filled"
                    )
            return self._record(
                live_order_id, state.filled_contracts, state, now, problem, charged=charged
            )
        for _ in range(PROPHETX_CONFIRM_POLLS):
            try:
                state = await self.prophetx.order(order_id, urgent=True)
            except VenueError as error:
                if error.status == 404:
                    continue  # the reporting copy lags a few seconds
                self.last_error = f"prophetx order {order_id}: {error}"
                break
            except Exception as error:  # noqa: BLE001 - read again next cycle
                self.last_error = f"prophetx order {order_id}: {type(error).__name__}: {error}"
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
        self,
        live_order_id: str,
        contracts: Decimal,
        state,
        now: datetime,
        problem=None,
        *,
        charged: tuple[int, Decimal, Decimal] | None = None,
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
            if charged is not None:
                # Novig's own fill records: what was paid and the fee actually charged.
                _qty, cost, charged_fee = charged
                row.venue_response = {
                    **row.venue_response,
                    "charged": {"cost": str(cost), "fee": str(charged_fee), "model_fee": str(fee)},
                }
                if problem is None and fee is not None and charged_fee > fee + FEE_TOLERANCE:
                    problem = (
                        f"Novig charged a fee of ${charged_fee} where the fee model expected "
                        f"${fee:.5f}; check config/venue_fees.yaml before trading Novig again"
                    )
                row.fill_cost, fee = cost, charged_fee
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
        started_prophetx = [r for r in rows if r[1] == PROPHETX]
        open_ids = {r[0] for r in started_prophetx}
        for live_order_id in list(self.prophetx_settle_checked):
            if live_order_id not in open_ids:
                del self.prophetx_settle_checked[live_order_id]
        prophetx_rows = [
            r
            for r in started_prophetx
            if now - self.prophetx_settle_checked.get(r[0], datetime.min.replace(tzinfo=UTC))
            >= PROPHETX_SETTLE_EVERY
        ][:SETTLE_PROPHETX_PER_PASS]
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
            self.prophetx_settle_checked[live_order_id] = now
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
        return changed + await self.recheck_settled(now)

    async def resolve_unknown(self, live_order_id: str, now: datetime) -> int:
        """Find an order whose create answer was lost, by the id we sent; 1 if resolved.

        Found: it becomes ``acknowledged`` with the venue's order id and is confirmed like any
        other (fills, fee, position). Not found within ``UNKNOWN_LOOKUP_SECONDS``: nothing was
        placed, so it is ``no_fill``. Real money stays off either way until the owner turns it
        back on (the ambiguous answer already disarmed).
        """

        with self._session() as session:
            row = session.get(LiveOrderRow, live_order_id)
            venue, outcome_id = row.venue, str(row.venue_outcome_id or "")
            demo_trade_id, submitted = row.demo_trade_id, _utc(row.submitted_at)
        found: dict | None = None
        if venue == NOVIG:
            if self.novig is None:
                return 0
            client_id = nv.client_id_for(demo_trade_id)
            for status in NOVIG_LOOKUP_STATUSES:
                found = next(
                    (
                        o
                        for o in await self.novig.orders(outcome_id, status)
                        if o.get("clientId") == client_id
                    ),
                    None,
                )
                if found:
                    break
            if found is None:  # an order listing gap must not hide a fill
                found = next(
                    (
                        {"orderId": f.get("orderId")}
                        for f in await self.novig.fills(outcome_id=outcome_id)
                        if f.get("clientId") == client_id and f.get("orderId")
                    ),
                    None,
                )
            order_id = str(found["orderId"]) if found and found.get("orderId") else None
        else:
            if self.prophetx is None:
                return 0
            external_id = px.external_id_for(demo_trade_id)
            history = await self.prophetx.order_history(int(submitted.timestamp()) - 60)
            found = next((o for o in history if o.get("external_id") == external_id), None)
            order_id = str(found["order_id"]) if found and found.get("order_id") else None
        name = "Novig" if venue == NOVIG else "ProphetX"
        if order_id:
            with self._session() as session:
                row = session.get(LiveOrderRow, live_order_id)
                row.venue_order_id = order_id
                row.status = "acknowledged"
                row.venue_response = {**(row.venue_response or {}), "lookup": _trim(found)}
                row.error = f"{row.error} | found at {name} by lookup" if row.error else None
            self._count("unknown_found")
            await self.confirm(live_order_id, now)
            return 1
        window = UNKNOWN_LOOKUP_SECONDS[venue]
        if (now - submitted).total_seconds() < window:
            return 0
        with self._session() as session:
            row = session.get(LiveOrderRow, live_order_id)
            row.status, row.position_status = "no_fill", "none"
            row.fills_reconciled = True
            note = f"not found at {name} after {window} s: no order was placed"
            row.error = f"{row.error} | {note}" if row.error else note
        self._count("unknown_not_placed")
        return 1

    async def recheck_settled(self, now: datetime) -> int:
        """Re-read settled Novig/ProphetX positions for ``RECHECK_FOR``; record re-grades.

        A venue can grade a market again after it settled (a stat correction, a void): Novig
        marks the position ``resettled``, ProphetX rewrites ``winning_status``/``fee`` in place.
        A changed result is written as a correction (old and new kept). A correction that lowers
        P&L counts its change (not the new total) toward today's daily limit.
        """

        with self._session() as session:
            rows = [
                r
                for r in session.scalars(
                    select(LiveOrderRow)
                    .where(
                        LiveOrderRow.venue.in_((NOVIG, PROPHETX)),
                        LiveOrderRow.position_status == "settled",
                        LiveOrderRow.settled_at >= now - RECHECK_FOR,
                    )
                    .order_by(LiveOrderRow.settled_at)
                ).all()
                if _recheck_due((r.venue_response or {}).get("recheck_at"), now)
            ]
            due = [
                (r.live_order_id, r.venue, r.venue_ticker, r.venue_outcome_id, r.venue_order_id)
                for r in rows
            ]
        changed = 0
        for venue, limit in ((NOVIG, RECHECK_PER_PASS), (PROPHETX, RECHECK_PER_PASS)):
            for live_order_id, _v, market_id, outcome_id, order_id in [
                d for d in due if d[1] == venue
            ][:limit]:
                try:
                    if venue == NOVIG:
                        if self.novig is None:
                            break
                        record = await self.novig.settled_market(market_id)
                    else:
                        if self.prophetx is None or not order_id:
                            break
                        record = await self.prophetx.order(order_id)
                except VenueError as error:
                    self.last_error = f"recheck {venue} {live_order_id}: {error}"
                    continue
                with self._session() as session:
                    row = session.get(LiveOrderRow, live_order_id)
                    if venue == NOVIG:
                        result = novig_settlement(
                            record,
                            str(outcome_id),
                            Decimal(row.filled_count),
                            Decimal(row.fill_cost),
                        )
                    else:
                        result = prophetx_settlement(
                            record,
                            Decimal(row.filled_count),
                            Decimal(row.fill_cost),
                            self.fees_by_venue.get(PROPHETX),
                        )
                    changed += apply_regrade(row, result, now)
        if changed:
            self._count("regraded")
        return changed

    async def reconcile(self, now: datetime) -> int:
        """Finish orders left ``acknowledged`` by a previous cycle and look up ``unknown`` ones
        (bounded per cycle)."""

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
            unknown = [
                row.live_order_id
                for row in session.scalars(
                    select(LiveOrderRow).where(
                        LiveOrderRow.venue.in_((NOVIG, PROPHETX)),
                        LiveOrderRow.status == "unknown",
                    )
                ).all()
            ]
        done = 0
        for live_order_id in unknown[:2]:
            try:
                done += await self.resolve_unknown(live_order_id, now)
            except Exception as error:  # noqa: BLE001 - the order stays unclear and blocking
                self.last_error = f"lookup {live_order_id}: {error}"
                # Say so on the order (once): it blocks every book until it can be looked up.
                note = "lookup failing; trading stays blocked until the venue can be read"
                with self._session() as session:
                    row = session.get(LiveOrderRow, live_order_id)
                    if row is not None and note not in (row.error or ""):
                        row.error = (
                            f"{row.error} | {note}: {error}"[:500]
                            if row.error
                            else (f"{note}: {error}"[:500])
                        )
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
