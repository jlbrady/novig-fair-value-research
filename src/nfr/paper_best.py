"""Best-venue $10 paper strategy ``ssd-paper-ev-best`` 1.2.0.

The same entry rules as ``ssd-paper-ev`` 2.5.0 (``nfr.paper_demo.market_eligibility`` and
``reference_eligibility``, unchanged) with a $10 stake (the Kalshi paper size; 1.0.0 used $1,
owner change 2026-12-02), across Kalshi, Novig and ProphetX, all
priced against the same Pinnacle robust fair value. Per event it opens **only the single most
lucrative** qualifying candidate, ranked by the expected profit of the whole position
(``Q × EV per contract``), ties broken by displayed liquidity, then Kalshi > Novig > ProphetX.
Every other venue's candidate on that event is recorded with the entry (``entry_alternatives``).

* Kalshi: whole contracts, ``Q = floor(10 / ask)``, fee recomputed at that ``Q`` with the
  series multiplier.
* Novig: ``Q = 10 / ask`` to the $0.01 payout unit, fee at that ``Q``.
* ProphetX: ``Q = 10 / ask`` to $0.01, expected 2% commission on net winnings at the robust
  fair. Prices come from the executor's snapshot (``nfr.venues.prophetx``); ProphetX has no
  results feed, so a position settles from the Kalshi contract on the same game, type and
  exact line (``settle_prophetx_best``), and opens only when exactly one such contract exists.
* Whole-number lines (1.2.0, owner request 2026-12-05; only ProphetX lists them): priced
  against Pinnacle's same whole-number line, whose de-vigged price is P(win | no push). A push
  refunds the stake, so the expected profit per contract is ``(1 - P(push)) x (fair - ask) -
  fee``, with ``P(push)`` from the validated line model (``nfr.line_conversion``) and the
  commission at P(win) = fair x (1 - P(push)). The position settles from the two Kalshi
  contracts either side of the line (harder: win; easier but not harder: push; else loss).
* A venue whose fee schedule is unverified, or whose league settlement rules are not
  confirmed (``config/venue_fees.yaml``), records candidates but cannot open.
* One open position per event across all venues (by Pinnacle event id **or** any venue game
  key held), 50 open; caps are this strategy's own (``open_for_strategy``), independent of
  2.5.0's. A held event never gets a second position or a venue switch.

Real money mirrors this strategy only when the server sets ``LIVE_MIRROR_STRATEGY`` to it
(``nfr.live.multi_venue``, with the per-book switches); otherwise it stays paper.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import ROUND_FLOOR, Decimal
from hashlib import sha256
from typing import Any

from nfr.paper_demo import (
    PAPER_EXECUTION_ASSUMPTION,
    _decimal,
    _trade_ticker,
    market_eligibility,
    reference_eligibility,
    venue_game_key,
)
from nfr.persistence import db
from nfr.persistence.models import EventRow, MarketRow, OpportunityRow
from nfr.persistence.repositories import TradeRepository
from nfr.services import trading
from nfr.venues import KALSHI, NOVIG, PROPHETX, VENUE_ORDER
from nfr.venues.fees import VenueFees, fee_for, load_venue_fees, settlement_fee

BEST_STRATEGY_ID = "ssd-paper-ev-best"
BEST_STRATEGY_VERSION = "1.2.0"  # 1.1.0 + ProphetX whole-number lines (2026-12-05)
BEST_STAKE = Decimal("10.00")  # matches the Kalshi paper size (1.0.0: $1)
BEST_MAX_OPEN = 50
BEST_MAX_OPEN_PER_EVENT = 1
NOVIG_CONTRACT_STEP = Decimal("0.01")  # one qty unit = $0.01 of payout
VENUE_QUOTE_MAX_AGE_SECONDS = Decimal(90)  # ProphetX snapshot prices older than this refuse
# ProphetX settles from the equivalent Kalshi contract only if Kalshi finalized it within this
# window of the scheduled start; a later result (a postponement) is left for review.
PROPHETX_SETTLE_WINDOW = timedelta(hours=48)
# A Novig position settles from the Kalshi equivalent only this long after Kalshi finalized,
# so Novig's own record (read every minute by the executor when the Novig key is installed)
# wins whenever it exists, including a Novig void the Kalshi contract cannot show.
NOVIG_FALLBACK_DELAY = timedelta(hours=2)


def row_venue(row: Mapping[str, Any]) -> str:
    return str(row.get("venue") or KALSHI).lower()


def row_ticker(row: Mapping[str, Any]) -> str | None:
    return row.get("kalshi_ticker") if row_venue(row) == KALSHI else row.get("venue_ticker")


def game_keys(row: Mapping[str, Any]) -> set[str]:
    """Venue game identities of a row: the Kalshi ticker stem, or the venue's event id."""

    venue = row_venue(row)
    if venue == KALSHI:
        key = venue_game_key(row.get("kalshi_ticker"))
        return {key} if key else set()
    event = row.get("venue_event_ticker")
    return {f"{venue.upper()}:{event}"} if event else set()


def position_quantity(venue: str, ask: Decimal, fees: VenueFees) -> Decimal:
    """Contracts the ``BEST_STAKE`` stake buys on ``venue`` (never a stake above it)."""

    raw = BEST_STAKE / ask
    if fees.whole_contracts:
        return raw.to_integral_value(rounding=ROUND_FLOOR)
    step = NOVIG_CONTRACT_STEP
    return (raw / step).to_integral_value(rounding=ROUND_FLOOR) * step


@dataclass
class Candidate:
    index: int
    venue: str
    qualified: bool
    reason: str
    ask: Decimal | None = None
    quantity: Decimal | None = None
    stake: Decimal | None = None
    fee_per_contract: Decimal | None = None
    fee_basis: str | None = None
    ev_per_contract: Decimal | None = None
    expected_profit: Decimal | None = None
    robust_fair: Decimal | None = None  # P(win | no push) on a whole-number line
    push_probability: Decimal | None = None
    liquidity: Decimal | None = None
    keys: set[str] = field(default_factory=set)

    def summary(self, row: Mapping[str, Any]) -> dict[str, Any]:
        data = {
            k: (str(v) if isinstance(v, Decimal) else v)
            for k, v in asdict(self).items()
            if k not in {"index", "keys"}
        }
        data.update(
            {
                "ticker": row_ticker(row),
                "side": row.get("side"),
                "market_type": row.get("market_type"),
                "strike": row.get("strike"),
                # What a live order on this venue needs (nfr.live.multi_venue); data only.
                "outcome_id": row.get("venue_outcome_id"),
                "ask_american": row.get("ask_american"),
                "yes_side": row.get("yes_side"),
                "settlement_ref_ticker": row.get("settlement_ref_ticker"),
                "settlement_ref_push_ticker": row.get("settlement_ref_push_ticker"),
                "push_line": row.get("push_line") is True,
                # ProphetX quotes must be fresh to trade live (multi_venue.live_size).
                "venue_quote_age_seconds": row.get("venue_quote_age_seconds"),
            }
        )
        return data


def assess_candidate(
    row: Mapping[str, Any], index: int, *, now: datetime, fees_by_venue: dict[str, VenueFees]
) -> Candidate:
    """The 2.5.0 qualification rules at the ``BEST_STAKE`` stake on this row's venue (pure)."""

    venue = row_venue(row)
    ask = _decimal(row.get("ask"))
    liquidity = _decimal(row.get("ask_size_contracts"))
    robust = _decimal(row.get("robust_fair_probability"))
    candidate = Candidate(
        index=index,
        venue=venue,
        qualified=False,
        reason="",
        ask=ask,
        liquidity=liquidity,
        keys=game_keys(row),
    )

    def no(reason: str) -> Candidate:
        candidate.reason = reason
        return candidate

    fees = fees_by_venue.get(venue)
    if fees is None:
        return no(f"no fee schedule for venue {venue}")
    static = market_eligibility(row, allow_whole_lines=True)
    if static is not None:
        return no(static)
    whole = row.get("push_line") is True
    push = _decimal(row.get("push_probability")) if whole else Decimal(0)
    if whole:
        if push is None or not Decimal(0) <= push < Decimal(1):
            return no("no validated push probability for this whole-number line")
        if not (row.get("settlement_ref_push_ticker") and row.get("settlement_ref_push_yes_side")):
            return no("no pair of adjacent Kalshi contracts to settle a whole-number line")
    candidate.push_probability = push if whole else None
    candidate.robust_fair = robust
    if not fees.league_confirmed(row.get("league")):
        return no(f"{venue} settlement rules for {row.get('league')} are not confirmed")
    if row.get("mapping_ok") is False:
        if row.get("mapping_midpoint_gap") is None:
            return no(
                "mapping audit: unverified (the venue did not quote both sides, or the "
                "reference fair is invalid)"
            )
        return no(f"mapping audit: venue midpoint {row.get('mapping_midpoint_gap')} from the fair")
    venue_age = _decimal(row.get("venue_quote_age_seconds"))
    if venue == PROPHETX and (venue_age is None or venue_age > VENUE_QUOTE_MAX_AGE_SECONDS):
        return no(f"venue quote age {venue_age}s exceeds {VENUE_QUOTE_MAX_AGE_SECONDS}s")
    if venue in {NOVIG, PROPHETX} and not (
        row.get("settlement_ref_ticker") and row.get("settlement_ref_yes_side")
    ):
        return no("no equivalent Kalshi contract to settle from")
    fresh = reference_eligibility(row, now)
    if fresh is not None:
        return no(fresh)
    if ask is None or not Decimal(0) < ask < Decimal(1) or robust is None:
        return no("no executable ask was observed")
    quantity = position_quantity(venue, ask, fees)
    candidate.quantity = quantity
    if quantity <= 0:
        return no(f"${BEST_STAKE} buys no whole contract at {ask}")
    candidate.stake = quantity * ask
    if liquidity is None or liquidity < quantity:
        return no(f"displayed ask size does not cover the ${BEST_STAKE} quantity")
    no_push = Decimal(1) - push
    fee = fee_for(
        fees,
        price=ask,
        quantity=quantity,
        robust_fair=robust * no_push,  # P(win): a push wins nothing and pays no commission
        kalshi_multiplier=(
            Decimal(1)
            if _decimal(row.get("fee_multiplier")) is None
            else _decimal(row.get("fee_multiplier"))
        ),
    )
    if fee is None:
        return no(f"fee could not be computed at the ${BEST_STAKE} quantity")
    candidate.fee_per_contract, candidate.fee_basis = fee.per_contract, fee.basis
    candidate.ev_per_contract = no_push * (robust - ask) - fee.per_contract
    candidate.expected_profit = quantity * candidate.ev_per_contract
    if not fees.fee_verified:
        return no(f"{venue} fee schedule {fees.schedule_version} is not verified")
    if candidate.ev_per_contract <= 0:
        return no(f"expected profit {candidate.ev_per_contract} per contract is not above zero")
    candidate.qualified = True
    candidate.reason = "most lucrative qualifying venue for the event"
    return candidate


def rank_key(candidate: Candidate):
    """Higher position profit first, then more liquidity, then the fixed venue order."""

    return (
        -(candidate.expected_profit or Decimal(-1)),
        -(candidate.liquidity or Decimal(0)),
        VENUE_ORDER.index(candidate.venue) if candidate.venue in VENUE_ORDER else 99,
    )


def best_key(row: Mapping[str, Any]) -> str:
    raw = "|".join(
        [
            row_venue(row),
            str(row_ticker(row) or ""),
            str(row.get("venue_outcome_id") or ""),
            str(row.get("side") or "").upper(),
            BEST_STRATEGY_ID,
            BEST_STRATEGY_VERSION,
        ]
    )
    return "paperbest:" + sha256(raw.encode()).hexdigest()[:48]


def held_identities(scoped) -> tuple[set[str], set[str], int]:
    """(event ids, venue game keys, count) of this strategy's open, resolvable positions."""

    trades = [
        t
        for t in TradeRepository(scoped).open_for_strategy(BEST_STRATEGY_ID)
        if t.settlement_status != "unresolved"
    ]
    events = {t.event_id for t in trades}
    keys: set[str] = set()
    for t in trades:
        keys |= set((t.venue_ref or {}).get("game_keys") or [])
        stem = venue_game_key(_trade_ticker(scoped, t)) if (t.venue or KALSHI) == KALSHI else None
        if stem:
            keys.add(stem)
    return events, keys, len(trades)


def process_best(
    rows: list[Mapping[str, Any]],
    outcomes: list[Mapping[str, Any]],
    *,
    now: datetime | None = None,
    database_url: str | None = None,
    fees_by_venue: dict[str, VenueFees] | None = None,
    session=None,
) -> dict[str, Any]:
    """Open at most one ``BEST_STAKE`` position per event across venues for one scan.

    ``outcomes`` are the store's per-row outcomes (opportunity and observation ids), aligned
    with ``rows``; Kalshi and venue rows may come from separate ``record_scan`` calls.
    """

    now = now or datetime.now(UTC)
    fees_by_venue = fees_by_venue or load_venue_fees()
    if len(outcomes) != len(rows):
        raise ValueError("outcomes do not align with rows")

    def run(scoped) -> dict[str, Any]:
        candidates = [
            assess_candidate(row, i, now=now, fees_by_venue=fees_by_venue)
            for i, row in enumerate(rows)
        ]
        # Group by the venue-independent Pinnacle event id, then merge groups that share a
        # venue game key (same game seen under two event identities).
        event_of: dict[int, str | None] = {}
        for c in candidates:
            opportunity_id = outcomes[c.index].get("opportunity_id")
            opportunity = scoped.get(OpportunityRow, opportunity_id) if opportunity_id else None
            event_of[c.index] = opportunity.event_id if opportunity is not None else None
        groups: dict[str, list[Candidate]] = defaultdict(list)
        for c in candidates:
            if event_of[c.index] is not None:
                groups[event_of[c.index]].append(c)
        group_keys = {
            event: set().union(*(c.keys for c in members)) for event, members in groups.items()
        }
        held_events, held_keys, open_count = held_identities(scoped)
        opened, decisions = 0, []
        for event_id in sorted(groups, key=lambda e: min(rank_key(c) for c in groups[e])):
            members = sorted(groups[event_id], key=rank_key)
            keys = group_keys[event_id]
            qualified = [c for c in members if c.qualified]
            chosen = qualified[0] if qualified else None
            blocked = None
            if chosen is not None:
                if event_id in held_events or keys & held_keys:
                    blocked = "event already held by this strategy (one position per event)"
                elif open_count >= BEST_MAX_OPEN:
                    blocked = f"{BEST_MAX_OPEN} open positions"
            for c in members:
                decisions.append(
                    {
                        **c.summary(rows[c.index]),
                        "row": c.index,
                        "event_id": event_id,
                        "outcome": "opened" if c is chosen and blocked is None else "rejected",
                        "reason": (
                            blocked
                            if (c.qualified and blocked)
                            else f"{chosen.venue} offered a more lucrative position on this event"
                            if (c.qualified and chosen is not None and c is not chosen)
                            else c.reason
                        ),
                    }
                )
            if chosen is None or blocked is not None:
                continue
            row = rows[chosen.index]
            outcome = outcomes[chosen.index]
            alternatives = [c.summary(rows[c.index]) for c in members if c is not chosen]
            trading.open_demo_trade(
                outcome["opportunity_id"],
                observation_id=outcome.get("observation_id"),
                stake=chosen.stake,
                strategy_id=BEST_STRATEGY_ID,
                strategy_version=BEST_STRATEGY_VERSION,
                opened_at=now,
                paper_key=best_key(row),
                entry_source=str(row.get("source") or "owls_insight"),
                execution_assumption=PAPER_EXECUTION_ASSUMPTION,
                entry_observed_at=_aware_or_none(row),
                entry_quote_age_seconds=_decimal(row.get("source_age_seconds")),
                entry_available_liquidity=chosen.liquidity,
                entry_line_source=row.get("line_source"),
                entry_expected_return=chosen.ev_per_contract,
                entry_fee_per_contract=chosen.fee_per_contract,
                venue=chosen.venue,
                fee_basis=chosen.fee_basis,
                venue_ref={
                    "ticker": row_ticker(row),
                    "venue_event_id": row.get("venue_event_ticker")
                    or row.get("kalshi_event_ticker"),
                    "outcome_id": row.get("venue_outcome_id"),
                    "side": row.get("side"),
                    "game_keys": sorted(keys),
                    "fee_schedule_version": fees_by_venue[chosen.venue].schedule_version,
                    "expected_profit": str(chosen.expected_profit),
                    "ask_american": row.get("ask_american"),
                    "venue_quote_age_seconds": row.get("venue_quote_age_seconds"),
                    "settlement_ref_ticker": row.get("settlement_ref_ticker"),
                    "settlement_ref_yes_side": row.get("settlement_ref_yes_side"),
                    # Whole-number line (1.2.0): the easier adjacent contract, the push model
                    # and the conditional fair the live engine re-prices with.
                    "settlement_ref_push_ticker": row.get("settlement_ref_push_ticker"),
                    "settlement_ref_push_yes_side": row.get("settlement_ref_push_yes_side"),
                    "push_probability": (
                        str(chosen.push_probability)
                        if chosen.push_probability is not None
                        else None
                    ),
                    "robust_fair": str(chosen.robust_fair),
                },
                entry_alternatives=alternatives,
                session=scoped,
            )
            opened += 1
            open_count += 1
            held_events.add(event_id)
            held_keys |= keys
        return {
            "strategy_id": BEST_STRATEGY_ID,
            "strategy_version": BEST_STRATEGY_VERSION,
            "rows": len(rows),
            "opened": opened,
            "decisions": sorted(decisions, key=lambda d: d["row"]),
        }

    if session is not None:
        return run(session)
    with db.session_scope(database_url) as scoped:
        return run(scoped)


def _aware_or_none(row):
    from nfr.paper_demo import _aware

    return _aware(row.get("latest_quote_received_at") or row.get("received_at"))


async def settle_novig_best(
    client, *, database_url: str | None = None, now: datetime | None = None, max_markets: int = 10
) -> dict[str, Any]:
    """Settle open Novig positions of this strategy from Novig's own finalized results (GET).

    Only ``WIN``/``LOSS`` on a settled market settle; ``PUSH`` and fair-market-value voids
    become ``unresolved`` (never guessed), as does a market still unsettled
    ``PAPER_UNRESOLVED_AFTER`` after the start (a postponement: Novig voids those at fair
    value). Unresolved positions are not read again, and reads go earliest start first, so a
    stuck market cannot starve the others of the ``max_markets`` reads.
    """

    from nfr.paper_demo import PAPER_UNRESOLVED_AFTER
    from nfr.venues.novig import NovigReadError, outcome_payout

    now = now or datetime.now(UTC)
    with db.session_scope(database_url) as scoped:
        pending = []
        for trade in TradeRepository(scoped).open_for_strategy(BEST_STRATEGY_ID):
            if trade.venue != NOVIG or trade.settlement_status == "unresolved":
                continue
            event = scoped.get(EventRow, trade.event_id)
            market = scoped.get(MarketRow, trade.market_id)
            if event is None or market is None or event.scheduled_start > now:
                continue
            pending.append(
                (
                    trade.demo_trade_id,
                    market.venue_ticker,
                    (trade.venue_ref or {}).get("outcome_id"),
                    event.scheduled_start,
                )
            )
    counts = {"settled": 0, "unresolved": 0, "pending": 0, "errors": 0}
    pending.sort(key=lambda item: (item[3], str(item[1])))
    for trade_id, market_id, outcome_id, started in pending[:max_markets]:
        try:
            record = await client.settled_market(market_id)
        except NovigReadError:
            counts["errors"] += 1
            continue
        state, payout = outcome_payout(record, outcome_id)
        stuck = state == "pending" and now - started > PAPER_UNRESOLVED_AFTER
        try:
            state = _apply_novig(trade_id, market_id, state, payout, stuck, now, database_url)
        except Exception:  # noqa: BLE001 - one bad record must not stop the pass
            state = "errors"
        counts[state] = counts.get(state, 0) + 1
    return counts


def _still_open(scoped, trade_id: str) -> bool:
    from nfr.persistence.models import DemoTradeRow

    trade = scoped.get(DemoTradeRow, trade_id)
    return trade is not None and trade.status == "open"


def _apply_novig(trade_id, market_id, state, payout, stuck, now, database_url) -> str:
    """Apply one Novig record to one position; returns the resulting state."""

    with db.session_scope(database_url) as scoped:
        if not _still_open(scoped, trade_id):
            return "settled_elsewhere"  # the Kalshi-equivalent reader finalized it first
        if stuck:
            trading.mark_demo_trade_unresolved(
                trade_id,
                note="Novig market still unsettled 48 h after the start (postponed?)",
                observed_at=now,
                session=scoped,
            )
            return "unresolved"
        if state == "settled":
            trading.settle_demo_trade(
                trade_id,
                result="won" if payout == 1 else "lost",
                settlement_price=payout,
                closed_at=now,
                settlement_source="novig_market_result",
                settlement_observed_at=now,
                settlement_note=f"Novig settled market {market_id}",
                session=scoped,
            )
        elif state == "unresolved":
            trading.mark_demo_trade_unresolved(
                trade_id,
                note="Novig market voided (PUSH or fair-market-value) or outcome missing",
                observed_at=now,
                session=scoped,
            )
        return state


async def settle_prophetx_best(client, **kwargs) -> dict[str, Any]:
    return await settle_from_kalshi_equivalent(client, venues=(PROPHETX,), **kwargs)


async def settle_from_kalshi_equivalent(
    client,
    *,
    venues: tuple[str, ...] = (PROPHETX, NOVIG),
    budget=None,
    database_url: str | None = None,
    now: datetime | None = None,
    max_markets: int = 5,
    fees_by_venue: dict[str, VenueFees] | None = None,
) -> dict[str, Any]:
    """Settle open Novig/ProphetX positions from the equivalent Kalshi contract's result (GET).

    ProphetX publishes no results, and Novig's public catalog drops a market once it settles
    (its own record needs the Novig key; ``settle_novig_best`` uses it when installed, and the
    first finalized result wins). Each position stored the one Kalshi contract on the same
    game, market type and exact half-point line; all three venues settle full-game lines
    including overtime (CFTC filings; ``nfr.sports``). Only a Kalshi ``yes``/``no`` finalized
    within ``PROPHETX_SETTLE_WINDOW`` of the start settles; a scalar, late or missing result is
    ``unresolved`` (never guessed). ProphetX's 2% commission is charged on the realized net
    winnings (``nfr.venues.fees.settlement_fee``); Novig's fee was charged at the fill.
    """

    from nfr.budget import BudgetExceeded
    from nfr.paper_demo import _aware, _market_payload, _yes_payout

    now = now or datetime.now(UTC)
    fees_by_venue = fees_by_venue or load_venue_fees()
    with db.session_scope(database_url) as scoped:
        pending = []
        for trade in TradeRepository(scoped).open_for_strategy(BEST_STRATEGY_ID):
            if trade.venue not in venues or trade.settlement_status == "unresolved":
                continue
            event = scoped.get(EventRow, trade.event_id)
            if event is None or event.scheduled_start > now:
                continue
            ref = trade.venue_ref or {}
            if trade.venue == NOVIG and not ref.get("settlement_ref_ticker"):
                continue  # no Kalshi equivalent recorded: Novig's own record only
            market = scoped.get(MarketRow, trade.market_id)
            pending.append(
                {
                    "trade_id": trade.demo_trade_id,
                    "venue": trade.venue,
                    "ticker": ref.get("settlement_ref_ticker"),
                    "yes_side": ref.get("settlement_ref_yes_side"),
                    # Whole-number line: the easier adjacent contract (push when only it pays).
                    "push_ticker": ref.get("settlement_ref_push_ticker"),
                    "push_yes_side": ref.get("settlement_ref_push_yes_side"),
                    "market_type": market.market_type if market is not None else None,
                    "selection": trade.selection,
                    "stake": Decimal(trade.stake),
                    "quantity": Decimal(trade.quantity),
                    "started_at": event.scheduled_start,
                }
            )
    counts = {"settled": 0, "unresolved": 0, "pending": 0, "errors": 0, "requests_used": 0}
    pending.sort(key=lambda item: (item["started_at"], str(item["ticker"])))
    # Earliest start first. Anything still unsettled 48 h after its start turns unresolved
    # below, so a postponed game can never hold one of the ``max_markets`` reads for long.
    # A whole-number line needs both of its contracts in the same pass: never split a pair.
    tickers: list[str] = []
    for item in pending:
        needed = [t for t in (item["ticker"], item.get("push_ticker")) if t and t not in tickers]
        if len(tickers) + len(needed) <= max_markets:
            tickers += needed
    results: dict[str, tuple] = {}
    for item in [i for i in pending if not i["ticker"]]:
        with db.session_scope(database_url) as scoped:
            trading.mark_demo_trade_unresolved(
                item["trade_id"],
                note="no equivalent Kalshi contract recorded to settle from",
                observed_at=now,
                session=scoped,
            )
        counts["unresolved"] += 1
    for ticker in tickers:
        if budget is not None:
            try:
                budget.reserve("kalshi_rest")
            except BudgetExceeded:
                counts["errors"] += 1
                break
        counts["requests_used"] += 1
        try:
            market = _market_payload(await client.market(ticker))
        except Exception:  # noqa: BLE001 - a transient read failure stays pending
            counts["errors"] += 1
            continue
        result = str(market.get("result") or "").lower()
        status = str(market.get("status") or "").lower()
        settled_at = _aware(market.get("settlement_ts"))
        yes_payout = _yes_payout(market, result) if result in {"yes", "no"} else None
        results[ticker] = (result, status, settled_at, yes_payout)
        for item in [i for i in pending if i["ticker"] == ticker and not i.get("push_ticker")]:
            try:
                state = _apply_equivalent(
                    item,
                    ticker,
                    result,
                    status,
                    settled_at,
                    yes_payout,
                    now,
                    fees_by_venue,
                    database_url,
                )
            except Exception:  # noqa: BLE001 - one bad record must not stop the pass
                state = "errors"
            counts[state] = counts.get(state, 0) + 1
    for item in [i for i in pending if i["ticker"] and i.get("push_ticker")]:
        if item["ticker"] not in results or item["push_ticker"] not in results:
            continue  # one of the two was not read this pass
        try:
            state = _apply_whole_line(item, results, now, fees_by_venue, database_url)
        except Exception:  # noqa: BLE001 - one bad record must not stop the pass
            state = "errors"
        counts[state] = counts.get(state, 0) + 1
    return counts


def whole_line_result(
    market_type: str, selection: str, harder: tuple[str, str], easier: tuple[str, str]
) -> str | None:
    """``won`` / ``push`` / ``lost`` of a whole-number line from its adjacent contracts (pure).

    ``harder`` / ``easier`` are ``(Kalshi result "yes"|"no", YES side)`` of the half-point lines
    above and below the line for its first side (HOME / OVER;
    ``research.venue_census.adjacent_lines``). None when they cannot both be true.
    """

    first = "OVER" if market_type == "TOTAL" else "HOME"

    def covers(contract: tuple[str, str]) -> bool | None:
        result, yes_side = contract
        if result not in {"yes", "no"}:
            return None
        return (result == "yes") == (str(yes_side).upper() == first)

    hard, easy = covers(harder), covers(easier)
    if hard is None or easy is None or (hard and not easy):
        return None  # covering the harder line but not the easier one is impossible
    outcome = "won" if hard else "push" if easy else "lost"
    if str(selection).upper() != first:
        outcome = {"won": "lost", "lost": "won"}.get(outcome, outcome)
    return outcome


def _apply_whole_line(item, results, now, fees_by_venue, database_url) -> str:
    """Settle, mark unresolved, or leave pending one whole-number-line position."""

    from nfr.paper_demo import PAPER_UNRESOLVED_AFTER

    label = "ProphetX" if item["venue"] == PROPHETX else "Novig"
    hard_ticker, easy_ticker = item["ticker"], item["push_ticker"]
    hard, easy = results[hard_ticker], results[easy_ticker]
    finalized = hard[1] == "finalized" and easy[1] == "finalized"
    with db.session_scope(database_url) as scoped:
        if not _still_open(scoped, item["trade_id"]):
            return "settled_elsewhere"
        if finalized and hard[3] is not None and easy[3] is not None:
            settled_at = max(t for t in (hard[2], easy[2]) if t) if hard[2] or easy[2] else None
            if settled_at and settled_at - item["started_at"] > PROPHETX_SETTLE_WINDOW:
                trading.mark_demo_trade_unresolved(
                    item["trade_id"],
                    note=f"Kalshi {hard_ticker}/{easy_ticker} settled more than 48h after the "
                    f"start (postponement); {label}'s disposition is not known",
                    observed_at=now,
                    session=scoped,
                )
                return "unresolved"
            outcome = whole_line_result(
                item.get("market_type") or "",
                item["selection"],
                (hard[0], item["yes_side"]),
                (easy[0], item["push_yes_side"]),
            )
            if outcome is not None and settled_at is not None:
                price = {"won": Decimal(1), "lost": Decimal(0)}.get(outcome)
                payout = (
                    price * item["quantity"] if price is not None else item["stake"]
                )  # a push refunds the stake
                fee_total = None
                if item["venue"] == PROPHETX:
                    fee_total = settlement_fee(
                        fees_by_venue[PROPHETX],
                        stake=item["stake"],
                        payout=payout,
                        quoted_total=Decimal(0),
                    )
                trading.settle_demo_trade(
                    item["trade_id"],
                    result=outcome,
                    settlement_price=price,
                    closed_at=settled_at,
                    settlement_source="kalshi_adjacent_contract_results",
                    settlement_observed_at=now,
                    settlement_note=f"{label} whole-number line settled from Kalshi "
                    f"{hard_ticker} result={hard[0]} and {easy_ticker} result={easy[0]}: "
                    f"{outcome}" + (f"; commission {fee_total}" if fee_total is not None else ""),
                    fee_total=fee_total,
                    session=scoped,
                )
                return "settled"
        if finalized or now - item["started_at"] > PAPER_UNRESOLVED_AFTER:
            trading.mark_demo_trade_unresolved(
                item["trade_id"],
                note=f"Kalshi {hard_ticker}/{easy_ticker} give no consistent yes/no results "
                f"for {label}'s whole-number line ({hard[0] or 'none'}/{easy[0] or 'none'})",
                observed_at=now,
                session=scoped,
            )
            return "unresolved"
        return "pending"


def _apply_equivalent(
    item, ticker, result, status, settled_at, yes_payout, now, fees_by_venue, database_url
) -> str:
    """Settle, mark unresolved, or leave pending one position; returns the state."""

    from nfr.paper_demo import PAPER_UNRESOLVED_AFTER, contract_side_for

    venue = item["venue"]
    label = "ProphetX" if venue == PROPHETX else "Novig"
    with db.session_scope(database_url) as scoped:
        if not _still_open(scoped, item["trade_id"]):
            return "settled_elsewhere"  # the other reader finalized it first
        side = contract_side_for(item["selection"], item["yes_side"])
        if status == "finalized" and yes_payout is not None and settled_at and side:
            if settled_at - item["started_at"] > PROPHETX_SETTLE_WINDOW:
                trading.mark_demo_trade_unresolved(
                    item["trade_id"],
                    note=f"Kalshi {ticker} settled more than 48h after the start "
                    f"(postponement); {label}'s disposition is not known",
                    observed_at=now,
                    session=scoped,
                )
                return "unresolved"
            if venue == NOVIG and now - settled_at < NOVIG_FALLBACK_DELAY:
                return "pending"  # Novig's own record (executor, with the key) goes first
            price = yes_payout if side == "yes" else Decimal(1) - yes_payout
            fee_total = None
            if venue == PROPHETX:
                fee_total = settlement_fee(
                    fees_by_venue[PROPHETX],
                    stake=item["stake"],
                    payout=price * item["quantity"],
                    quoted_total=Decimal(0),
                )
            trading.settle_demo_trade(
                item["trade_id"],
                result="won" if price == 1 else "lost",
                settlement_price=price,
                closed_at=settled_at,
                settlement_source="kalshi_equivalent_contract_result",
                settlement_observed_at=now,
                settlement_note=f"{label} position settled from Kalshi {ticker} "
                f"result={result} (same game, type and line)"
                + (f"; commission {fee_total}" if fee_total is not None else ""),
                fee_total=fee_total,
                session=scoped,
            )
            return "settled"
        if (status == "finalized" and (yes_payout is None or not side)) or (
            now - item["started_at"] > PAPER_UNRESOLVED_AFTER
        ):
            trading.mark_demo_trade_unresolved(
                item["trade_id"],
                note=f"Kalshi {ticker} has no yes/no result usable for {label} "
                f"(result={result or 'none'}, status={status or 'none'})",
                observed_at=now,
                session=scoped,
            )
            return "unresolved"
        return "pending"
