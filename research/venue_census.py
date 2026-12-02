"""Novig rows for the census, scored against the same Pinnacle quotes as Kalshi (paper only).

Runs inside ``research.board_census.run`` **only** when ``--venues novig`` is given (off in
production until the owner enables it). It reuses the cycle's Pinnacle quotes: no extra Owls
request. Novig reads are public (no key), GET only, capped per cycle under the persistent
budget (``novig_rest``). The Kalshi path, its rows and its scoring are untouched.

Matching is exact, as for Kalshi: league, both team names (normalized, plus an explicit alias
table), start time within ``START_WINDOW``, market type, side, and the exact half-point line.
A Pinnacle event that pairs with more than one Novig event (or vice versa) is dropped, the
doubleheader rule. A side whose Novig midpoint sits more than ``MIDPOINT_REJECT`` from the
Pinnacle fair is flagged as a mapping failure, never an edge.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from nfr.budget import BudgetExceeded
from nfr.fair_value import estimate
from nfr.sports import settlement_policy
from nfr.three_way import is_three_way_league
from nfr.venues import NOVIG
from nfr.venues.fees import VenueFees, fee_for
from nfr.venues.novig import (
    SUPPORTED_MARKET_TYPES,
    NovigReadError,
    book_asks,
    event_start,
    event_teams,
    home_abbreviation,
    outcome_sides,
)

SCORING_VERSION = "v3-robust-devig"  # same fair-value path as the Kalshi census
POSITION_STAKE = Decimal("1.00")  # rows price the fee at the real $1 position size
START_WINDOW = timedelta(hours=2)  # Novig startsTs is the real start (Kalshi's is the end)
MIDPOINT_REJECT = Decimal("0.10")  # Kalshi's median |fair - mid| is ~0.55c
# Our league code -> Novig's (GET /v3/public/types/leagues, probed 2026-12-01).
NOVIG_LEAGUES = {
    "NFL": "NFL",
    "NBA": "NBA",
    "NHL": "NHL",
    "MLB": "MLB",
    "NCAAF": "NCAAF",
    "NCAAB": "NCAAB",
    "ATP": "ATP",
    "WTA": "WTA",
    "EPL": "EPL",
    "UCL": "Champions League",
}
# Exact name variants Novig writes differently from Pinnacle (none observed yet). Never fuzzy.
NOVIG_ALIASES: dict[str, dict[str, str]] = {}
# Per-cycle caps: an events page per league, three market-type pages per matched event, one
# book per matched market. Well under Novig's public edge limits.
NOVIG_MAX_EVENTS_PER_CYCLE = 4
NOVIG_MAX_BOOKS_PER_CYCLE = 24


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(name).lower()).strip()


def same_team(pinnacle: str, novig: str, league: str) -> bool:
    alias = NOVIG_ALIASES.get(league, {}).get(pinnacle)
    return _norm(pinnacle) == _norm(novig) or (alias is not None and _norm(alias) == _norm(novig))


def match_events(markets_by_key: dict[str, Any], novig_events: list[dict]) -> dict[str, dict]:
    """``{canonical event id: Novig event}`` for exact, one-to-one event matches."""

    canonical_events = {}
    for market in markets_by_key.values():
        canonical_events[market.event.canonical_event_id] = market.event
    pairs = defaultdict(list)
    reverse = defaultdict(list)
    for event_id, event in canonical_events.items():
        if is_three_way_league(event.league):
            continue  # Novig 3-way results are separate binaries; out of scope for v1.0.0
        for venue_event in novig_events:
            if venue_event.get("league") != NOVIG_LEAGUES.get(event.league):
                continue
            teams = event_teams(venue_event)
            start = event_start(venue_event)
            if teams is None or start is None:
                continue
            away, home = teams
            if not (
                same_team(event.home_team, home, event.league)
                and same_team(event.away_team, away, event.league)
            ):
                continue
            if abs(start - event.scheduled_start) > START_WINDOW:
                continue
            pairs[event_id].append(venue_event)
            reverse[venue_event["eventId"]].append(event_id)
    return {
        event_id: matches[0]
        for event_id, matches in pairs.items()
        if len(matches) == 1 and len(reverse[matches[0]["eventId"]]) == 1
    }


def match_market(market, novig_markets: list[dict]) -> dict | None:
    """The Novig market with the same type and exact line, or None (ambiguity is None)."""

    kind = market.market_type
    found = []
    for venue_market in novig_markets:
        if venue_market.get("marketType") != kind:
            continue
        if str(venue_market.get("status") or "").upper() != "OPEN":
            continue
        strike = venue_market.get("strike")
        if kind == "MONEY":
            if market.strike is None:
                found.append(venue_market)
        elif (
            market.strike is not None
            and strike is not None
            and Decimal(str(strike)) == market.strike
        ):
            found.append(venue_market)
    return found[0] if len(found) == 1 else None


async def collect_novig(client, budget, pairs: dict[str, list], errors: list) -> list[dict]:
    """Read the Novig data needed for this cycle's matched markets (GET only, capped)."""

    markets_by_key = {key: quotes[0].market for key, quotes in pairs.items() if quotes}
    leagues = sorted({m.event.league for m in markets_by_key.values()} & set(NOVIG_LEAGUES))
    events: list[dict] = []
    for league in leagues:
        try:
            budget.reserve("novig_rest")
            events += await client.events(NOVIG_LEAGUES[league])
        except BudgetExceeded:
            break
        except NovigReadError as error:
            errors.append({"venue": NOVIG, "league": league, "error": str(error)[:80]})
    matched = match_events(markets_by_key, events)
    collected = []
    books_read = 0
    for event_id, venue_event in list(matched.items())[:NOVIG_MAX_EVENTS_PER_CYCLE]:
        venue_markets: list[dict] = []
        try:
            for kind in SUPPORTED_MARKET_TYPES:
                budget.reserve("novig_rest")
                venue_markets += await client.markets(venue_event["eventId"], kind)
        except BudgetExceeded:
            break
        except NovigReadError as error:
            errors.append(
                {"venue": NOVIG, "event": venue_event["eventId"], "error": str(error)[:80]}
            )
            continue
        targets = [
            (key, market, match_market(market, venue_markets))
            for key, market in markets_by_key.items()
            if market.event.canonical_event_id == event_id
        ]
        books = {}
        for _key, _market, venue_market in targets:
            if venue_market is None or books_read >= NOVIG_MAX_BOOKS_PER_CYCLE:
                continue
            try:
                budget.reserve("novig_rest")
                books[venue_market["marketId"]] = await client.book(venue_market["marketId"])
                books_read += 1
            except BudgetExceeded:
                break
            except NovigReadError as error:
                errors.append(
                    {"venue": NOVIG, "market": venue_market["marketId"], "error": str(error)[:80]}
                )
        collected.append(
            {"event_id": event_id, "event": venue_event, "markets": venue_markets, "books": books}
        )
    return collected


def novig_rows(
    pairs: dict[str, list],
    collected: list[dict],
    now: datetime,
    risk,
    fees: VenueFees,
) -> list[dict]:
    """Census-shaped rows for every exactly matched Novig market side (pure)."""

    rows = []
    for item in collected:
        venue_event = item["event"]
        home_abbr = home_abbreviation(
            [m for m in item["markets"] if m.get("marketType") == "SPREAD"]
        )
        for quotes in pairs.values():
            if not quotes:
                continue
            market = quotes[0].market
            if market.event.canonical_event_id != item["event_id"]:
                continue
            venue_market = match_market(market, item["markets"])
            if venue_market is None:
                continue
            sides = outcome_sides(venue_market, home_abbr)
            book = item["books"].get(venue_market["marketId"])
            if sides is None or book is None:
                continue
            asks = book_asks(book, sides)
            lifecycle, lifecycle_gap = settlement_policy(market.event.league, market.market_type)
            confirmed = fees.league_confirmed(market.event.league)
            fairs = {
                side: estimate(quotes, side, now, risk) for side in sorted(set(sides.values()))
            }
            first, second = sorted(set(sides.values()))
            mid = None
            if first in asks and second in asks:
                mid = (asks[first].ask + Decimal(1) - asks[second].ask) / 2
            latest_receipt = max((q.received_timestamp for q in quotes), default=None)
            line_source = next(
                (
                    q.provider_metadata.get("line_source")
                    for q in quotes
                    if q.provider_metadata.get("line_source")
                ),
                None,
            )
            for side in (first, second):
                fair = fairs[side]
                ask = asks.get(side)
                robust = (
                    fair.robust_probability
                    if fair.robust_probability is not None
                    else fair.probability
                )
                quantity = POSITION_STAKE / ask.ask if ask else None
                fee = (
                    fee_for(fees, price=ask.ask, quantity=quantity, robust_fair=robust)
                    if ask
                    else None
                )
                raw_edge = fair.probability - ask.ask if ask else None
                net_edge = robust - ask.ask - fee.per_contract if ask and fee else None
                gap = (
                    abs(fairs[first].probability - mid) if mid is not None and fair.valid else None
                )
                mapping_ok = gap is None or gap <= MIDPOINT_REJECT
                rows.append(
                    {
                        "received_at": now.isoformat(),
                        "venue": NOVIG,
                        "venue_ticker": venue_market["marketId"],
                        "venue_event_ticker": venue_event["eventId"],
                        "venue_outcome_id": ask.outcome_id if ask else None,
                        "venue_ids": venue_event.get("ids") or {},
                        "sport": market.event.sport,
                        "league": market.event.league,
                        "home_team": market.event.home_team,
                        "away_team": market.event.away_team,
                        "period": market.event.period,
                        "market_type": market.market_type,
                        "event_rules": market.event.rules,
                        "settlement_supported": lifecycle is not None and confirmed,
                        "settlement_policy": (
                            f"{lifecycle['period']}:{lifecycle['rules']}" if lifecycle else None
                        ),
                        "settlement_gap": (
                            lifecycle_gap
                            if lifecycle is None
                            else None
                            if confirmed
                            else "Novig settlement rules for this league are not confirmed"
                        ),
                        "strike": str(market.strike) if market.strike is not None else None,
                        "scheduled_start": market.event.scheduled_start.isoformat(),
                        "yes_side": first,
                        "side": side,
                        "ask": str(ask.ask) if ask else None,
                        "ask_size_contracts": str(ask.size_contracts) if ask else None,
                        "venue_bid": str(ask.best_bid)
                        if ask and ask.best_bid is not None
                        else None,
                        "venue_mid": str(mid) if mid is not None else None,
                        "mapping_midpoint_gap": str(gap) if gap is not None else None,
                        "mapping_ok": mapping_ok,
                        "fair_probability": str(fair.probability),
                        "robust_fair_probability": str(robust),
                        "devig_probabilities": {
                            m: str(v) for m, v in fair.method_probabilities.items()
                        },
                        "fair_valid": fair.valid,
                        "fair_reason": fair.reason,
                        "uncertainty": str(fair.uncertainty),
                        "source_age_seconds": str(
                            max(fair.source_ages.values(), default=Decimal(0))
                        ),
                        "latest_quote_received_at": latest_receipt.isoformat()
                        if latest_receipt
                        else None,
                        "scored_after_receipt": bool(latest_receipt <= now)
                        if latest_receipt
                        else None,
                        "scoring_version": SCORING_VERSION,
                        "line_source": line_source,
                        "evaluated_quantity": str(quantity) if quantity is not None else None,
                        "fee_per_contract": str(fee.per_contract) if fee else None,
                        "fee_basis": fee.basis if fee else None,
                        "fee_verified": fees.fee_verified,
                        "fee_schedule_version": fees.schedule_version,
                        "raw_edge": str(raw_edge) if raw_edge is not None else None,
                        "net_edge": str(net_edge) if net_edge is not None else None,
                        "required_threshold": "0",
                        "decision": "DIAGNOSTIC_ONLY",
                        "source": "owls_insight",
                    }
                )
    return rows
