"""Best-venue $1 paper strategy ``ssd-paper-ev-best`` 1.0.0 (paper only, never mirrored live).

The same entry rules as ``ssd-paper-ev`` 2.5.0 (``nfr.paper_demo.market_eligibility`` and
``reference_eligibility``, unchanged) with a $1 stake, across Kalshi, Novig and ProphetX, all
priced against the same Pinnacle robust fair value. Per event it opens **only the single most
lucrative** qualifying candidate, ranked by the expected profit of the whole position
(``Q × EV per contract``), ties broken by displayed liquidity, then Kalshi > Novig > ProphetX.
Every other venue's candidate on that event is recorded with the entry (``entry_alternatives``).

* Kalshi: whole contracts, ``Q = floor(1 / ask)``, fee recomputed at that ``Q`` with the
  series multiplier (the census keeps its $10 value unchanged).
* Novig: ``Q = 1 / ask`` to the $0.01 payout unit, fee at that ``Q``.
* ProphetX: expected commission at the robust fair (fixtures only; not wired into the runner).
* A venue whose fee schedule is unverified, or whose league settlement rules are not
  confirmed (``config/venue_fees.yaml``), records candidates but cannot open.
* One open position per event across all venues (by Pinnacle event id **or** any venue game
  key held), 50 open; caps are this strategy's own (``open_for_strategy``), independent of
  2.5.0's. A held event never gets a second position or a venue switch.

The live executor mirrors only ``ssd-paper-ev``; this strategy is never sent to a venue.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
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
from nfr.venues import KALSHI, NOVIG, VENUE_ORDER
from nfr.venues.fees import VenueFees, fee_for, load_venue_fees

BEST_STRATEGY_ID = "ssd-paper-ev-best"
BEST_STRATEGY_VERSION = "1.0.0"
BEST_STAKE = Decimal("1.00")
BEST_MAX_OPEN = 50
BEST_MAX_OPEN_PER_EVENT = 1
NOVIG_CONTRACT_STEP = Decimal("0.01")  # one qty unit = $0.01 of payout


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
    """Contracts the $1 stake buys on ``venue`` (never a stake above $1)."""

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
            }
        )
        return data


def assess_candidate(
    row: Mapping[str, Any], index: int, *, now: datetime, fees_by_venue: dict[str, VenueFees]
) -> Candidate:
    """The 2.5.0 qualification rules at a $1 stake on this row's venue (pure)."""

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
    static = market_eligibility(row)
    if static is not None:
        return no(static)
    if not fees.league_confirmed(row.get("league")):
        return no(f"{venue} settlement rules for {row.get('league')} are not confirmed")
    if row.get("mapping_ok") is False:
        return no(f"mapping audit: venue midpoint {row.get('mapping_midpoint_gap')} from the fair")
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
        return no("displayed ask size does not cover the $1 quantity")
    fee = fee_for(
        fees,
        price=ask,
        quantity=quantity,
        robust_fair=robust,
        kalshi_multiplier=_decimal(row.get("fee_multiplier")) or Decimal(1),
    )
    if fee is None:
        return no("fee could not be computed at the $1 quantity")
    candidate.fee_per_contract, candidate.fee_basis = fee.per_contract, fee.basis
    candidate.ev_per_contract = robust - ask - fee.per_contract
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
    """Open at most one $1 position per event across venues for one scan.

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
                            if (c is chosen and blocked)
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
    become ``unresolved`` (never guessed); a market still open after ``PAPER_UNRESOLVED_AFTER``
    stays pending until it settles or the operator reviews it.
    """

    from nfr.venues.novig import NovigReadError, outcome_payout

    now = now or datetime.now(UTC)
    with db.session_scope(database_url) as scoped:
        pending = []
        for trade in TradeRepository(scoped).open_for_strategy(BEST_STRATEGY_ID):
            if trade.venue != NOVIG:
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
    for trade_id, market_id, outcome_id, started in pending[:max_markets]:
        try:
            record = await client.settled_market(market_id)
        except NovigReadError:
            counts["errors"] += 1
            continue
        state, payout = outcome_payout(record, outcome_id)
        with db.session_scope(database_url) as scoped:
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
        counts[state] += 1
    return counts
