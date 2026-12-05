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

import json
import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from nfr import line_conversion
from nfr.budget import BudgetExceeded
from nfr.fair_value import estimate
from nfr.providers import main_line_of
from nfr.sports import settlement_policy
from nfr.three_way import is_three_way_league
from nfr.venues import NOVIG, PROPHETX
from nfr.venues.fees import VenueFees, fee_for
from nfr.venues.novig import (
    NOVIG_LEAGUES,
    SUPPORTED_MARKET_TYPES,
    NovigRateLimited,
    NovigReadError,
    book_asks,
    event_start,
    event_teams,
    home_abbreviation,
    outcome_sides,
)
from nfr.venues.prophetx import selection_ask as prophetx_selection_ask
from nfr.venues.team_names import venue_aliases, venue_name

SCORING_VERSION = "v3-robust-devig"  # same fair-value path as the Kalshi census
POSITION_STAKE = Decimal("10.00")  # rows price the fee at the real $10 position size
START_WINDOW = timedelta(hours=2)  # Novig startsTs is the real start (Kalshi's is the end)
MIDPOINT_REJECT = Decimal("0.10")  # Kalshi's median |fair - mid| is ~0.55c
# Our league code -> Novig's (GET /v3/public/types/leagues, probed 2026-12-01).
# Exact name pairs where the venue writes a team differently from Pinnacle: the reviewed
# college table (nfr.venues.team_names; pro names are identical). Never fuzzy.
NOVIG_ALIASES: dict[str, dict[str, str]] = venue_aliases()
# Per-cycle reads: an events page per league and three market-type pages per matched event
# (prices come from the listing's outcome bids: no book reads), paced by NovigClient
# (MIN_REQUEST_SPACING_SECONDS). The runner's --novig-limit (20) caps the total reads (about
# 10 s); an event cut short by that cap keeps the pages already read.
NOVIG_MAX_EVENTS_PER_CYCLE = 6


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(name).lower()).strip()


def same_team(pinnacle: str, novig: str, league: str) -> bool:
    alias = venue_name(league, pinnacle, NOVIG_ALIASES)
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


def game_identity(league, home_team, away_team, scheduled_start) -> tuple:
    """One game, the same on every venue's rows: league, participants and start (ISO)."""

    start = (
        scheduled_start.isoformat() if hasattr(scheduled_start, "isoformat") else scheduled_start
    )
    return (str(league), str(home_team), str(away_team), str(start))


def row_game(row: dict) -> tuple:
    return game_identity(
        row.get("league"), row.get("home_team"), row.get("away_team"), row.get("scheduled_start")
    )


def event_game(event) -> tuple:
    return game_identity(event.league, event.home_team, event.away_team, event.scheduled_start)


NOVIG_LISTING_TTL_SECONDS = 300  # game lists only (ids, teams, start): never prices


def _read_listing_cache(path, now: datetime) -> dict:
    """``{league: events}`` still fresh in the cache file; anything unreadable is ignored."""

    if path is None:
        return {}
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    fresh = {}
    for league, entry in (data or {}).items():
        try:
            fetched = datetime.fromisoformat(entry["fetched_at"])
        except (KeyError, TypeError, ValueError):
            continue
        if fetched.tzinfo is not None and 0 <= (now - fetched).total_seconds() <= (
            NOVIG_LISTING_TTL_SECONDS
        ):
            fresh[league] = entry
    return fresh


def _write_listing_cache(path, entries: dict) -> None:
    if path is None or not entries:
        return
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(entries))
        tmp.replace(path)
    except OSError:
        pass  # a cache that cannot be written only costs the reads next cycle


async def novig_listing(
    client, budget, pairs: dict[str, list], errors: list, *, cache=None, now=None
) -> dict:
    """List Novig's pregame games for this cycle's leagues (one GET per league) and match them.

    ``cache``: a JSON file of each league's game list, reused for NOVIG_LISTING_TTL_SECONDS
    (latency, 2026-12-03). It holds game ids, teams and start times only; prices always come
    from the per-game market reads. Games that have started are dropped from a cached list.
    Returns ``{"markets_by_key", "matched", "stopped", "read", "listing_reads"}``; ``stopped``
    means no more Novig reads this cycle (rate limited or out of budget)."""

    now = now or datetime.now(UTC)
    markets_by_key = {key: quotes[0].market for key, quotes in pairs.items() if quotes}
    leagues = sorted({m.event.league for m in markets_by_key.values()} & set(NOVIG_LEAGUES))
    cached = _read_listing_cache(cache, now)
    entries = dict(cached)
    events: list[dict] = []
    state = {
        "markets_by_key": markets_by_key,
        "matched": {},
        "stopped": False,
        "read": [],
        "listing_reads": 0,
    }
    for league in leagues:
        if league in cached:
            events += [
                e for e in cached[league].get("events") or [] if (event_start(e) or now) > now
            ]
            continue
        try:
            budget.reserve("novig_rest")
            listed = await client.events(NOVIG_LEAGUES[league])
            state["listing_reads"] += 1
            events += listed
            entries[league] = {"fetched_at": now.isoformat(), "events": listed}
        except BudgetExceeded:
            break
        except NovigRateLimited as error:
            errors.append({"venue": NOVIG, "league": league, "error": str(error)[:80]})
            state["stopped"] = True
            _write_listing_cache(cache, entries)
            return state  # rate limited: no more Novig reads this cycle
        except NovigReadError as error:
            errors.append({"venue": NOVIG, "league": league, "error": str(error)[:80]})
    _write_listing_cache(cache, entries)
    state["matched"] = match_events(markets_by_key, events)
    return state


async def novig_read_events(client, budget, state: dict, errors: list, games=None) -> list[dict]:
    """Read the markets of matched Novig events (GET, paced by the client), at most
    ``NOVIG_MAX_EVENTS_PER_CYCLE`` events per cycle across calls. ``games``: only events of
    these games (``game_identity``); None = every matched event not yet read. Events already
    read (``state["read"]``) are never read twice."""

    collected: list[dict] = []
    if state["stopped"]:
        return collected
    markets_by_key = state["markets_by_key"]
    events_by_id = {m.event.canonical_event_id: m.event for m in markets_by_key.values() if m.event}
    for event_id, venue_event in state["matched"].items():
        if len(state["read"]) >= NOVIG_MAX_EVENTS_PER_CYCLE:
            break
        if event_id in state["read"]:
            continue
        if games is not None and event_game(events_by_id[event_id]) not in games:
            continue
        state["read"].append(event_id)
        venue_markets: list[dict] = []
        exhausted = False
        try:
            for kind in SUPPORTED_MARKET_TYPES:
                budget.reserve("novig_rest")
                venue_markets += await client.markets(venue_event["eventId"], kind)
        except BudgetExceeded:
            exhausted = True  # keep the market pages already read for this event
        except NovigRateLimited as error:
            errors.append(
                {"venue": NOVIG, "event": venue_event["eventId"], "error": str(error)[:80]}
            )
            state["stopped"] = True
            break  # rate limited: no more Novig reads this cycle
        except NovigReadError as error:
            errors.append(
                {"venue": NOVIG, "event": venue_event["eventId"], "error": str(error)[:80]}
            )
            continue
        collected.append(_collected(event_id, venue_event, venue_markets, markets_by_key))
        if exhausted:
            state["stopped"] = True
            break
    return collected


def _collected(event_id, venue_event, venue_markets, markets_by_key, fetched_at=None) -> dict:
    """One matched event's markets and books, as ``novig_rows`` reads them.

    Top of book from the market listing itself: each outcome carries its best bid and its
    quantity, equal to the book's top level (checked 2026-12-02), so no per-market book read
    is needed (they were what tripped Novig's rate limit)."""

    books = {
        venue_market["marketId"]: listing_book(venue_market)
        for market in markets_by_key.values()
        if market.event.canonical_event_id == event_id
        for venue_market in [match_market(market, venue_markets)]
        if venue_market is not None
    }
    item = {"event_id": event_id, "event": venue_event, "markets": venue_markets, "books": books}
    if fetched_at:
        item["fetched_at"] = fetched_at
    return item


def novig_board_collect(pairs: dict[str, list], board: dict) -> list[dict]:
    """Every matched event's markets from the executor's signed board snapshot
    (``nfr.venues.novig.NovigBoard``): no request, no per-cycle event cap (pure)."""

    markets_by_key = {key: quotes[0].market for key, quotes in pairs.items() if quotes}
    matched = match_events(markets_by_key, list(board.get("events") or []))
    by_event = board.get("markets_by_event") or {}
    return [
        _collected(
            event_id,
            venue_event,
            list(by_event.get(str(venue_event.get("eventId"))) or []),
            markets_by_key,
            fetched_at=board.get("fetched_at"),
        )
        for event_id, venue_event in matched.items()
    ]


async def collect_novig(client, budget, pairs: dict[str, list], errors: list) -> list[dict]:
    """Read the Novig data needed for this cycle's matched markets (GET only, capped)."""

    state = await novig_listing(client, budget, pairs, errors)
    return await novig_read_events(client, budget, state, errors)


def listing_book(venue_market: dict) -> dict:
    """A one-level, bids-only book (``book_asks`` shape) from a market listing's outcome bids."""

    orders = {}
    for outcome in venue_market.get("outcomes") or []:
        bid = outcome.get("bid") or {}
        outcome_id = outcome.get("outcomeId")
        try:
            qty = Decimal(str(bid.get("qty")))
        except (ArithmeticError, ValueError):
            continue
        if outcome_id is None or bid.get("price") is None or not qty.is_finite() or qty <= 0:
            continue
        if qty != qty.to_integral_value():
            continue  # qty is whole $0.01 payout units; anything else is not a usable level
        orders[outcome_id] = [{"price": bid["price"], "qty": int(qty)}]
    return {"marketId": venue_market.get("marketId"), "orders": orders}


def novig_rows(
    pairs: dict[str, list],
    collected: list[dict],
    now: datetime,
    risk,
    fees: VenueFees,
    kalshi_rows: list[dict] | None = None,
) -> list[dict]:
    """Census-shaped rows for every exactly matched Novig market side (pure).

    Each row carries the one equivalent Kalshi contract (``kalshi_rows``): Novig's public
    catalog drops a market once it settles (HTTP 404, 2026-12-02), so without the Novig key a
    position settles from that contract (``nfr.paper_best.settle_from_kalshi_equivalent``).
    """

    references = kalshi_references(kalshi_rows or [])

    rows = []
    for item in collected:
        venue_event = item["event"]
        # From the executor's board snapshot: how old its prices are (public reads: fresh).
        quote_age = _age(item.get("fetched_at"), now) if item.get("fetched_at") else None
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
            reference = references.get(market_identity(market))
            gap_reason = venue_gap("Novig", market, fees, reference)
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
                # One verdict per market: the first side's fair against the venue midpoint.
                gap = (
                    abs(fairs[first].probability - mid)
                    if mid is not None and fairs[first].valid
                    else None
                )
                # Both sides must be priced to verify the mapping: a one-sided book (or an
                # invalid fair) cannot show that the sides were not swapped.
                mapping_ok = gap is not None and gap <= MIDPOINT_REJECT
                rows.append(
                    {
                        "received_at": now.isoformat(),
                        "venue_quote_age_seconds": None if quote_age is None else str(quote_age),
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
                        "settlement_supported": lifecycle is not None and gap_reason is None,
                        "settlement_policy": (
                            f"{lifecycle['period']}:{lifecycle['rules']}" if lifecycle else None
                        ),
                        "settlement_gap": lifecycle_gap if lifecycle is None else gap_reason,
                        "settlement_ref_ticker": reference[0] if reference else None,
                        "settlement_ref_yes_side": reference[1] if reference else None,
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
                        # Where Pinnacle\'s main line stood at this read (nfr.trade_close line move).
                        "main_line": main_line_of(quotes),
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


# -- ProphetX (prices from the executor's snapshot; nfr.venues.prophetx) ----------------------

PROPHETX_ALIASES: dict[str, dict[str, str]] = venue_aliases()  # same school names as Novig


def _prophetx_same_team(pinnacle: str, venue: str, league: str) -> bool:
    alias = venue_name(league, pinnacle, PROPHETX_ALIASES)
    return _norm(pinnacle) == _norm(venue) or (alias is not None and _norm(alias) == _norm(venue))


def match_prophetx_events(markets_by_key: dict[str, Any], snapshot: dict) -> dict[str, dict]:
    """``{canonical event id: ProphetX event}`` for exact, one-to-one matches (as Novig)."""

    canonical = {m.event.canonical_event_id: m.event for m in markets_by_key.values()}
    pairs = defaultdict(list)
    reverse = defaultdict(list)
    for event_id, event in canonical.items():
        if is_three_way_league(event.league):
            continue
        for venue_event in (snapshot.get("leagues") or {}).get(event.league) or []:
            try:
                start = datetime.fromisoformat(str(venue_event["scheduled"]))
            except (KeyError, ValueError):
                continue
            if not (
                _prophetx_same_team(event.home_team, venue_event.get("home_team"), event.league)
                and _prophetx_same_team(event.away_team, venue_event.get("away_team"), event.league)
            ):
                continue
            if abs(start - event.scheduled_start) > START_WINDOW:
                continue
            pairs[event_id].append(venue_event)
            reverse[venue_event["event_id"]].append(event_id)
    return {
        event_id: found[0]
        for event_id, found in pairs.items()
        if len(found) == 1 and len(reverse[found[0]["event_id"]]) == 1
    }


def prophetx_line(market, venue_event: dict) -> dict | None:
    """The ProphetX line with the same type and exact strike (ambiguity is None)."""

    found = []
    for line in venue_event.get("lines") or []:
        if line.get("market_type") != market.market_type:
            continue
        if market.market_type == "MONEY":
            if market.strike is None:
                found.append(line)
        elif (
            market.strike is not None
            and line.get("strike") is not None
            and Decimal(str(line["strike"])) == market.strike
        ):
            found.append(line)
    return found[0] if len(found) == 1 else None


def kalshi_references(rows: list[dict]) -> dict[tuple, tuple[str, str] | None]:
    """``{market identity: (Kalshi ticker, YES side)}`` from this cycle's Kalshi rows.

    ProphetX publishes no results, so a ProphetX paper position settles from the Kalshi
    contract on the same game, type and exact line (both include overtime: ProphetX's CFTC
    filings and nfr.sports). Two tickers for one identity is ambiguous: None.
    """

    out: dict[tuple, tuple[str, str] | None] = {}
    for row in rows:
        ticker, yes_side = row.get("kalshi_ticker"), row.get("yes_side")
        if not ticker or not yes_side:
            continue
        key = (
            row.get("league"),
            row.get("home_team"),
            row.get("away_team"),
            row.get("scheduled_start"),
            row.get("market_type"),
            row.get("strike"),
        )
        ref = (str(ticker), str(yes_side))
        out[key] = ref if out.get(key, ref) == ref else None
    return out


HALF = Decimal("0.5")


def adjacent_lines(market_type: str, strike: Decimal) -> dict[str, Decimal]:
    """The half-point lines around a whole-number line, for its first side (HOME / OVER).

    HOME at home strike ``s`` wins when ``margin + s > 0``: it wins at ``s`` exactly when it
    covers the harder line ``s - 0.5``, pushes when it covers only the easier ``s + 0.5``, and
    loses otherwise. OVER at ``k``: harder ``k + 0.5``, easier ``k - 0.5``.
    """

    if market_type == "SPREAD":
        return {"harder": strike - HALF, "easier": strike + HALF}
    return {"harder": strike + HALF, "easier": strike - HALF}


def push_settlement_refs(push_pairs: dict[str, list], markets: list[dict]) -> dict[tuple, dict]:
    """``{market identity: {"harder": (ticker, YES side), "easier": (...)}}`` (pure).

    A whole-number line settles from the two Kalshi contracts either side of it (Kalshi lists
    half-point lines only). They are found by the census's own matcher (``nfr.sports.proposals``:
    exact rule text, start window, one-to-one) on the same quotes moved to each adjacent line,
    so they are mapped exactly as every Kalshi row is. Both must be found, else no entry.
    """

    from nfr.sports import proposals

    origin: dict[str, tuple] = {}
    moved_quotes = []
    for quotes in push_pairs.values():
        if not quotes:
            continue
        market = quotes[0].market
        if market.market_type not in ("SPREAD", "TOTAL") or market.strike is None:
            continue
        for role, line in adjacent_lines(market.market_type, market.strike).items():
            moved = market.model_copy(update={"strike": line})
            origin[moved.key] = (market_identity(market), role)
            moved_quotes += [q.model_copy(update={"market": moved}) for q in quotes]
    found: dict[tuple, dict] = defaultdict(dict)
    for proposal in proposals(moved_quotes, markets):
        identity, role = origin[proposal["market"].key]
        ref = (str(proposal["kalshi_market"]["ticker"]), str(proposal["yes_side"]))
        found[identity][role] = ref if found[identity].get(role, ref) == ref else None
    return {
        identity: refs
        for identity, refs in found.items()
        if refs.get("harder") and refs.get("easier")
    }


def game_totals(pairs: dict[str, list]) -> dict[str, Decimal]:
    """Pinnacle's main game total per event (``line_conversion``'s sigma scales with it)."""

    out = {}
    for quotes in pairs.values():
        if quotes and quotes[0].market.market_type == "TOTAL":
            main = main_line_of(quotes)
            if main not in (None, "None"):
                out[quotes[0].market.event.canonical_event_id] = Decimal(main)
    return out


def market_identity(market) -> tuple:
    return (
        market.event.league,
        market.event.home_team,
        market.event.away_team,
        market.event.scheduled_start.isoformat(),
        market.market_type,
        str(market.strike) if market.strike is not None else None,
    )


def venue_gap(name: str, market, fees: VenueFees, reference) -> str | None:
    """Why a Novig/ProphetX side cannot enter paper trading, beyond the shared rules, or None.

    Both settle from the equivalent Kalshi contract when they publish no result to us, so an
    NFL moneyline is refused: a tie pays $0.50 (Novig) or voids (ProphetX), which the Kalshi
    contract cannot show.
    """

    if not fees.league_confirmed(market.event.league):
        return f"{name} settlement rules for this league are not confirmed"
    if market.event.league == "NFL" and market.market_type == "MONEY":
        return f"{name} settles an NFL tie differently; the Kalshi equivalent cannot show one"
    if reference is None:
        return "no single equivalent Kalshi contract to settle from"
    return None


def prophetx_gap(market, fees: VenueFees, reference) -> str | None:
    return venue_gap("ProphetX", market, fees, reference)


def _age(stamp, now: datetime) -> Decimal | None:
    """Seconds since an ISO time (never negative), or None if absent or unreadable."""

    try:
        read = datetime.fromisoformat(str(stamp))
    except ValueError:
        return None
    if read.tzinfo is None:
        return None
    return max(Decimal(0), Decimal(str((now - read).total_seconds())))


def prophetx_rows(
    pairs: dict[str, list],
    snapshot: dict | None,
    now: datetime,
    risk,
    fees: VenueFees,
    kalshi_rows: list[dict],
    push_pairs: dict[str, list] | None = None,
    push_refs: dict[tuple, dict] | None = None,
) -> list[dict]:
    """Census-shaped rows for every exactly matched ProphetX line side (pure).

    ``push_pairs`` are Pinnacle's whole-number lines (``normalize(push_lines=...)``): a
    ProphetX whole-number line is priced against the same whole-number line, whose de-vigged
    price is P(win | no push), and its row carries ``push_probability`` (``nfr.line_conversion``)
    and the two adjacent Kalshi contracts it settles from (``push_refs``).
    """

    if not snapshot:
        return []
    push_pairs = push_pairs or {}
    snapshot_age = _age(snapshot.get("fetched_at"), now)
    markets_by_key = {
        key: quotes[0].market for key, quotes in {**pairs, **push_pairs}.items() if quotes
    }
    matched = match_prophetx_events(markets_by_key, snapshot)
    references = kalshi_references(kalshi_rows)
    totals = game_totals({**pairs, **push_pairs})
    rows = []
    for quotes in list(pairs.values()) + list(push_pairs.values()):
        if not quotes:
            continue
        market = quotes[0].market
        whole = any(q.provider_metadata.get("push_line") for q in quotes)
        venue_event = matched.get(market.event.canonical_event_id)
        if venue_event is None:
            continue
        line = prophetx_line(market, venue_event)
        if line is None:
            continue
        # When this event's prices were read (2026-12-03); older snapshots: the whole pass.
        quote_age = _age(venue_event.get("fetched_at"), now)
        quote_age = snapshot_age if quote_age is None else quote_age
        sides = line.get("sides") or {}
        if sorted(sides) not in (["AWAY", "HOME"], ["OVER", "UNDER"]):
            continue
        asks = {side: prophetx_selection_ask(sides[side], side) for side in sides}
        lifecycle, lifecycle_gap = settlement_policy(market.event.league, market.market_type)
        first, second = sorted(sides)
        fairs = {side: estimate(quotes, side, now, risk) for side in (first, second)}
        push_probability = push_ref = None
        if whole:
            push_ref = (push_refs or {}).get(market_identity(market))
            reference = push_ref["harder"] if push_ref else None
            push_probability = line_conversion.push_probability(
                market.event.league,
                market.market_type,
                strike=market.strike,
                first_side_probability=fairs[first].probability,
                game_total=totals.get(market.event.canonical_event_id),
            )
            gap_reason = prophetx_gap(market, fees, reference)
            if gap_reason == "no single equivalent Kalshi contract to settle from":
                gap_reason = "no pair of adjacent Kalshi contracts to settle a whole-number line"
            if gap_reason is None and push_probability is None:
                gap_reason = (
                    f"no validated push model for {market.event.league} {market.market_type}"
                )
        else:
            reference = references.get(market_identity(market))
            gap_reason = prophetx_gap(market, fees, reference)
        mid = None
        if asks[first] is not None and asks[second] is not None:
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
            ask = asks[side]
            robust = (
                fair.robust_probability if fair.robust_probability is not None else fair.probability
            )
            quantity = POSITION_STAKE / ask.ask if ask else None
            # A whole-number line refunds the stake on a push: P(win) = fair x (1 - P(push))
            # and the expected profit per contract is (1 - P(push)) x (fair - ask) - fee.
            no_push = Decimal(1) - (push_probability or Decimal(0))
            fee = (
                fee_for(fees, price=ask.ask, quantity=quantity, robust_fair=robust * no_push)
                if ask
                else None
            )
            raw_edge = fair.probability - ask.ask if ask else None
            net_edge = no_push * (robust - ask.ask) - fee.per_contract if ask and fee else None
            gap = (
                abs(fairs[first].probability - mid)
                if mid is not None and fairs[first].valid
                else None
            )
            # Both sides must be quoted: a lone, far-off maker offer on a thin alternate
            # line is not evidence of a correct mapping (unlike Novig's two-sided book).
            mapping_ok = gap is not None and gap <= MIDPOINT_REJECT
            rows.append(
                {
                    "received_at": now.isoformat(),
                    "venue": PROPHETX,
                    "venue_ticker": f"{venue_event['event_id']}:{line.get('market_id')}:"
                    f"{line.get('strike') or 'ML'}",
                    "venue_event_ticker": str(venue_event["event_id"]),
                    "venue_outcome_id": ask.strike_id if ask else None,
                    "venue_ids": {"prophetx_event_id": venue_event["event_id"]},
                    "sport": market.event.sport,
                    "league": market.event.league,
                    "home_team": market.event.home_team,
                    "away_team": market.event.away_team,
                    "period": market.event.period,
                    "market_type": market.market_type,
                    "event_rules": market.event.rules,
                    "settlement_supported": lifecycle is not None and gap_reason is None,
                    "settlement_policy": (
                        f"{lifecycle['period']}:{lifecycle['rules']}" if lifecycle else None
                    ),
                    "settlement_gap": lifecycle_gap if lifecycle is None else gap_reason,
                    "settlement_ref_ticker": reference[0] if reference else None,
                    "settlement_ref_yes_side": reference[1] if reference else None,
                    # Whole-number line: settles from the harder (above) and easier (below)
                    # adjacent Kalshi contracts; a push refunds the stake.
                    "push_line": whole,
                    "push_probability": (
                        str(push_probability) if push_probability is not None else None
                    ),
                    "settlement_ref_push_ticker": push_ref["easier"][0] if push_ref else None,
                    "settlement_ref_push_yes_side": push_ref["easier"][1] if push_ref else None,
                    "strike": str(market.strike) if market.strike is not None else None,
                    "scheduled_start": market.event.scheduled_start.isoformat(),
                    "yes_side": first,
                    "side": side,
                    "ask": str(ask.ask) if ask else None,
                    "ask_american": str(ask.american) if ask else None,
                    "ask_size_contracts": str(ask.size_contracts) if ask else None,
                    "venue_quote_age_seconds": str(quote_age),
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
                    "source_age_seconds": str(max(fair.source_ages.values(), default=Decimal(0))),
                    "latest_quote_received_at": latest_receipt.isoformat()
                    if latest_receipt
                    else None,
                    "scored_after_receipt": bool(latest_receipt <= now) if latest_receipt else None,
                    "scoring_version": SCORING_VERSION,
                    "line_source": line_source,
                    # Where Pinnacle\'s main line stood at this read (nfr.trade_close line move).
                    "main_line": main_line_of(quotes),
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
