"""Discovery-grade census of executable dislocation across the whole provider board.

    .venv/bin/python research/board_census.py --polls 20 --interval 60

Every existing measurement of dislocation is a time series on one (or two) selected markets.
That answers "how does this market behave" but not "how large does the executable gap ever get
across the population of mappable markets", which is the quantity that binds the project: the
allowance stack needs roughly 4.9-6.3 cents per $1 payout and the best single-market
observation is 1.73 cents.

This tool polls the provider's whole board once per league and Kalshi's open-market listings
once per series, then joins them with the production proposal matcher (exact aliases,
participant sets, main lines, no fuzzy approval) and the production de-vig. For every matched
contract side it records the executable ask, the fresh fair value, the modeled taker fee and
the allowance stack, so the output is a distribution rather than an anecdote.

**DIAGNOSTIC ONLY.** The Kalshi side of the join is an unsequenced REST listing, the mapping is
a proposal rather than a reviewed approval, and settlement stays UNRESOLVED. Nothing here can
produce a candidate, approve a market, or be used for execution: the review, sequencing,
settlement and fee-regime gates are untouched. A row that looks large is a reason to run a
strict capture on that market, never evidence of profit.

``--paper`` adds a separate, explicitly simulated strategy after persistence. Qualification
and sizing are frozen in ``docs/PAPER_DEMO_CONTRACT.md``; the diagnostic decision value and all
quantitative gates above are unchanged. Settlement uses only a finalized public Kalshi result.

Every finished row is also handed to the durable store through the service layer
(``nfr.pipeline.persist_scan_rows``, the parent-owned handoff required by Cycle 13 W4), where
it lands as a census observation with ``decision="DIAGNOSTIC_ONLY"`` preserved verbatim. The
store records what was observed; it is not a claim that anything was profitable.
"""

import argparse
import asyncio
import json
import os
import sys
import threading
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

from nfr.budget import BudgetExceeded, RequestBudget
from nfr.config import Risk, Settings, Strategy
from nfr.fair_value import estimate
from nfr.kalshi import KalshiClient, fee_per_contract
from nfr.live import wakeup
from nfr.owls import OwlsInsight
from nfr.pipeline import persist_scan_rows
from nfr.providers import main_line_of
from nfr.sports import PAPER_LEAGUE_PRIORITY, PROFILES, profile, proposals, settlement_policy
from nfr.storage import Store, dumps
from nfr.three_way import contract_sides as three_way_contract_sides
from nfr.three_way import is_three_way_league

ARTIFACT_ROOT = Path(os.environ.get("PAPER_ARTIFACT_DIR", "data/derived"))
ROWS = ARTIFACT_ROOT / "board_census_rows.jsonl"
# Paper-only venue rows (research.venue_census), kept apart from the Kalshi provenance file.
VENUE_ROWS = ARTIFACT_ROOT / "venue_census_rows.jsonl"
OUT = ARTIFACT_ROOT / "board_census.json"
MULTIPLIERS = ARTIFACT_ROOT / "fee_multiplier_table.json"
SERIES_CURSOR = ARTIFACT_ROOT / "paper_series_cursor.json"
LEAGUE_CURSOR = ARTIFACT_ROOT / "paper_league_cursor.json"
# Last Owls x-ratelimit-remaining-month seen by any cycle. Kept apart from OUT so a cycle
# whose Owls reads all failed, or a crashed or torn OUT, cannot turn the quota guard off.
OWLS_QUOTA = ARTIFACT_ROOT / "owls_quota.json"
# Last Owls reply per league (merged across cycles: a cycle reads only some leagues). Read by
# the System page's "Owls feed by league" check (nfr.api.system). A reply can be a valid 200
# that says the feed is down (2026-12-01: Pinnacle realtime frozen for every sport while
# requests kept succeeding), so this records the provider's own feed state, not just HTTP.
OWLS_FEED = ARTIFACT_ROOT / "owls_feed.json"
SETTLEMENT_CURSOR = ARTIFACT_ROOT / "paper_settlement_cursor.json"
DEFAULT_LEAGUES = PAPER_LEAGUE_PRIORITY
DEFAULT_OWLS_LIMIT = 6
DEFAULT_REST_LIMIT = 80
RESEARCH_POLICY_SECONDS = Decimal(120)
DECISION = "DIAGNOSTIC_ONLY"
# v2 (2026-11-14): fee is computed at the simulated paper quantity (Kalshi rounds fees up to
# the cent per order, so a 1-contract fee overstates a ~20-contract entry), and ``net_edge``
# is the strict expected profit per contract: fair - ask - fee. The allowance stack is kept
# as the separate ``allowance_adjusted_edge`` diagnostic. v1 rows (no ``scoring_version``)
# used a 1-contract fee and net_edge = raw - fee - allowances.
# v3 (2026-11-14): net_edge uses ``robust_fair_probability``, the least favourable of the
# proportional, power and Shin de-vigs. Proportional de-vig over-weights longshots, and v2's
# first live trades were almost all 8-28c longshots whose edge vanished under the other two.
SCORING_VERSION = "v3-robust-devig"
# Simulated entry size; the fee is evaluated at stake / ask contracts.
EVALUATION_STAKE = Decimal("10.00")
KALSHI_DISCOVERY_INTERVAL_SECONDS = 1.1  # pause after a failed page read
# Series listings are read concurrently (2026-12-05 reaction-time work; owner decision: the safe
# maximum in parallel, minimum safe spacing, under Kalshi's limit). Kalshi meters reads with a
# token bucket; its 429 headers show 600 tokens refilling at 200/s (x-ratelimit-reset matched
# (600 - remaining) / 200 exactly). A /markets listing costs far more than the default 10
# tokens: 50 ms spacing (20/s) drew two 429s every cycle, refused with 31-46 tokens left.
# Kalshi publishes no /markets cost, so starts are paced against that bucket at an assumed
# cost, learned from the x-ratelimit-cost header when Kalshi sends one and raised by 10 after
# any cycle with a 429 (data/derived/kalshi_listing_cost.json). A full bucket allows a burst
# (600 / cost requests), then one start per cost / 200 s. This is above the 12/s ceiling this
# project kept for Kalshi public reads (nfr.runner.KALSHI_REST_PER_SECOND_ALLOWANCE), by owner
# decision. Further pages follow each series' cursor in order. Safety net: once any listing in
# the cycle is answered 429, the remaining starts in that cycle are also spaced at least
# KALSHI_DISCOVERY_FALLBACK_SPACING_SECONDS apart (the 429 is retried once after 2 s).
KALSHI_DISCOVERY_CONCURRENCY = 32
KALSHI_DISCOVERY_SPACING_SECONDS = 0.05  # never closer than 20 starts/s
KALSHI_DISCOVERY_FALLBACK_SPACING_SECONDS = 0.25
KALSHI_READ_BUCKET_TOKENS = 600
KALSHI_READ_REFILL_PER_SECOND = 200
KALSHI_LISTING_COST_DEFAULT = 60  # tokens; refused with 46 left, so above 46
KALSHI_LISTING_COST_STEP = 10
KALSHI_LISTING_COST_MAX = 600
KALSHI_LISTING_COST_FILE = "kalshi_listing_cost.json"


def load_listing_cost(path: Path | None) -> int:
    try:
        cost = int(json.loads(Path(path).read_text())["cost"]) if path else None
    except (OSError, ValueError, KeyError, TypeError):
        cost = None
    return min(KALSHI_LISTING_COST_MAX, max(1, cost or KALSHI_LISTING_COST_DEFAULT))


def learn_listing_cost(path: Path | None, cost: int, header: str | None, throttled: bool) -> int:
    """The cost to assume next cycle: Kalshi's own header if it sent one, else this cycle's
    cost raised by a step after a 429 (never lowered without the header)."""

    learned = cost
    try:
        if header is not None:
            learned = int(float(header))
    except ValueError:
        pass
    if throttled and (header is None or learned <= cost):
        learned = max(learned, cost) + KALSHI_LISTING_COST_STEP
    learned = min(KALSHI_LISTING_COST_MAX, max(1, learned))
    if path is not None and learned != cost:
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(json.dumps({"cost": learned, "header": header}))
        except OSError:
            pass
    return learned


KALSHI_429_RETRY_DELAY_SECONDS = 2.0
KALSHI_MAX_DISCOVERY_ATTEMPTS = 2
KALSHI_MAX_PAGES_PER_SERIES = 4
ADAPTIVE_SETTLEMENT_RESERVE = 3
# Mid-cycle Kalshi re-scan (owner request 2026-12-05): run at --kalshi-rescan-at seconds into the
# cycle, but not if the main pass ends more than this much later (the next cycle starts at 60 s
# and the re-scan takes ~5-15 s).
KALSHI_RESCAN_LATE_SECONDS = 8.0
UPCOMING_PRIORITY_SECONDS = 6 * 3600
# An active opportunity not observed for this long is expired (it reactivates on the next
# qualifying row). Gaps this long between observations of a line are rare (3 of ~106k in
# a 6-hour sample on 2026-11-16), so this only catches lines that left the feed.
OPPORTUNITY_MAX_SILENCE_SECONDS = 900
# Owls allows 300,000 requests per month and reports what is left in
# x-ratelimit-remaining-month. The runner budgets only short windows, so when the previous
# cycle saw less than about one normal day (6/min x 1440) left, drop to one read per cycle
# so the most urgent league keeps flowing instead of the source going dark at exhaustion.
OWLS_MONTHLY_RESERVE = 9_000
OWLS_LOW_QUOTA_LIMIT = 1

# Series observed in saved public listings (data/raw/kalshi_rest.jsonl). The sport profiles
# carry one series each, so a census that only used them would silently skip the moneyline and
# full-game total families that the same provider board already quotes.
SERIES_BY_LEAGUE = {
    "NFL": ("KXNFLSPREAD", "KXNFLGAME", "KXNFLTOTAL"),
    "MLB": ("KXMLBGAME", "KXMLBSPREAD", "KXMLBTOTAL"),
    "EPL": ("KXEPLGAME", "KXEPLSPREAD", "KXEPLTOTAL"),
    "WTA": ("KXWTAMATCH",),
    "ATP": ("KXATPMATCH",),
    "NBA": ("KXNBAGAME", "KXNBASPREAD", "KXNBATOTAL"),
    "NHL": ("KXNHLGAME", "KXNHLSPREAD", "KXNHLTOTAL"),
    "NCAAB": ("KXNCAAMBGAME", "KXNCAAMBSPREAD", "KXNCAAMBTOTAL"),
    "NCAAF": ("KXNCAAFGAME", "KXNCAAFSPREAD", "KXNCAAFTOTAL"),
    "UCL": ("KXUCLGAME", "KXUCLSPREAD", "KXUCLTOTAL"),
}
SERIES_BY_MARKET_TYPE = {
    "NFL": {"MONEY": "KXNFLGAME", "SPREAD": "KXNFLSPREAD", "TOTAL": "KXNFLTOTAL"},
    "MLB": {"MONEY": "KXMLBGAME", "SPREAD": "KXMLBSPREAD", "TOTAL": "KXMLBTOTAL"},
    "EPL": {"MONEY": "KXEPLGAME", "SPREAD": "KXEPLSPREAD", "TOTAL": "KXEPLTOTAL"},
    "WTA": {"MONEY": "KXWTAMATCH"},
    "ATP": {"MONEY": "KXATPMATCH"},
    "NBA": {"MONEY": "KXNBAGAME", "SPREAD": "KXNBASPREAD", "TOTAL": "KXNBATOTAL"},
    "NHL": {"MONEY": "KXNHLGAME", "SPREAD": "KXNHLSPREAD", "TOTAL": "KXNHLTOTAL"},
    "NCAAB": {
        "MONEY": "KXNCAAMBGAME",
        "SPREAD": "KXNCAAMBSPREAD",
        "TOTAL": "KXNCAAMBTOTAL",
    },
    "NCAAF": {
        "MONEY": "KXNCAAFGAME",
        "SPREAD": "KXNCAAFSPREAD",
        "TOTAL": "KXNCAAFTOTAL",
    },
    "UCL": {"MONEY": "KXUCLGAME", "SPREAD": "KXUCLSPREAD", "TOTAL": "KXUCLTOTAL"},
}
MARKET_TYPE_PRIORITY = {"MONEY": 0, "SPREAD": 1, "TOTAL": 2}
LEAGUE_BY_SERIES = {
    series: league for league, series_rows in SERIES_BY_LEAGUE.items() for series in series_rows
}
MARKETS_BY_LEAGUE = {
    "NFL": ("h2h", "spreads", "totals"),
    "MLB": ("h2h", "spreads", "totals"),
    "EPL": ("h2h", "spreads", "totals"),
    "WTA": ("h2h",),
    "ATP": ("h2h",),
    "NBA": ("h2h", "spreads", "totals"),
    "NHL": ("h2h", "spreads", "totals"),
    "NCAAB": ("h2h", "spreads", "totals"),
    "NCAAF": ("h2h", "spreads", "totals"),
    "UCL": ("h2h", "spreads", "totals"),
}


def census_config(league):
    """Sport profile widened to every market family the census fetches for that league."""
    base = profile(league)
    return base.model_copy(update={"markets": MARKETS_BY_LEAGUE.get(league, base.markets)})


def census_series(leagues):
    return sorted({s for league in leagues for s in SERIES_BY_LEAGUE.get(league, ())})


def league_cycle_plan(
    leagues,
    capacity,
    *,
    cursor_path=None,
    next_event_by_league=None,
    now=None,
):
    """Choose the minute's Owls reads without starving any configured league.

    A league board is one request, but reading all ten every minute would exceed the
    provider's 300k/month request allowance. Leagues with a known event inside six hours
    go first; the remaining slots rotate from a durable cursor.
    """

    configured = list(dict.fromkeys(leagues))
    capacity = max(0, min(int(capacity), len(configured)))
    path = Path(cursor_path or LEAGUE_CURSOR)
    cursor = 0
    if path.exists():
        try:
            cursor = int(json.loads(path.read_text()).get("cursor") or 0)
        except (OSError, TypeError, ValueError):
            cursor = 0
    now = now or datetime.now(UTC)
    event_starts = {}
    for league, value in (next_event_by_league or {}).items():
        if league not in configured or not value:
            continue
        try:
            started = datetime.fromisoformat(str(value))
        except ValueError:
            continue
        if started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        if now < started <= now + timedelta(seconds=UPCOMING_PRIORITY_SECONDS):
            event_starts[league] = started

    urgent = sorted(event_starts, key=event_starts.get)
    rotating = [league for league in configured if league not in urgent]
    cursor %= len(rotating) if rotating else 1
    rotated = rotating[cursor:] + rotating[:cursor]
    selected = urgent[:capacity]
    nonurgent_selected = 0
    for league in rotated:
        if len(selected) == capacity:
            break
        selected.append(league)
        nonurgent_selected += 1

    if rotating and nonurgent_selected:
        next_cursor = (cursor + nonurgent_selected) % len(rotating)
    else:
        next_cursor = cursor
    if capacity:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            dumps(
                {
                    "cursor": next_cursor,
                    "selected_at": now.isoformat(),
                    "selected": selected,
                }
            )
            + "\n"
        )
    return {
        "selected": selected,
        "configured": configured,
        "deferred": [league for league in configured if league not in selected],
        "urgent": urgent,
        "capacity": capacity,
        "cursor_before": cursor,
        "cursor_after": next_cursor,
    }


def adaptive_series_plan(quotes, leagues, rest_limit, *, cursor_path=None):
    """Select market families actually represented by fresh pregame source quotes.

    One Owls board returns every market family for a league, so there is no reason to fetch a
    Kalshi series when that family is absent. Remaining page capacity rotates across cycles so
    a full slate is covered without exceeding the short-window REST allowance.
    """

    available = {
        (quote.market.event.league, quote.market.market_type)
        for quote in quotes
        if quote.market.event.league in leagues
    }
    ordered = [
        (league, market_type, SERIES_BY_MARKET_TYPE[league][market_type])
        for league in leagues
        for market_type in sorted(
            SERIES_BY_MARKET_TYPE.get(league, {}), key=MARKET_TYPE_PRIORITY.get
        )
        if (league, market_type) in available
    ]
    capacity = max(0, min(len(ordered), int(rest_limit) - ADAPTIVE_SETTLEMENT_RESERVE))
    path = Path(cursor_path or SERIES_CURSOR)
    cursor = 0
    if path.exists():
        try:
            cursor = int(json.loads(path.read_text()).get("cursor") or 0)
        except (OSError, TypeError, ValueError):
            cursor = 0
    cursor %= len(ordered) if ordered else 1
    selected_rows = [ordered[(cursor + index) % len(ordered)] for index in range(capacity)]
    selected = [row[2] for row in selected_rows]
    if capacity:
        next_cursor = (cursor + capacity) % len(ordered)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            dumps(
                {
                    "cursor": next_cursor,
                    "selected_at": datetime.now(UTC).isoformat(),
                    "selected": selected,
                }
            )
            + "\n"
        )
    else:
        next_cursor = cursor
    return {
        "series": selected,
        "candidate_series": [row[2] for row in ordered],
        "deferred_by_league": {
            league: [
                series
                for selected_league, _, series in ordered
                if selected_league == league and series not in selected
            ]
            for league in leagues
        },
        "capacity": capacity,
        "cursor_before": cursor,
        "cursor_after": next_cursor,
        "settlement_reserve": ADAPTIVE_SETTLEMENT_RESERVE,
    }


def load_multipliers(path=MULTIPLIERS):
    """Per-series taker multipliers from the verified schedule cross-check; default is 1."""
    if not Path(path).exists():
        return {}
    payload = json.loads(Path(path).read_text())
    values = {}
    for series, row in (payload.get("cross_check") or {}).items():
        value = row.get("api_taker_multiplier")
        if value is not None:
            values[series] = Decimal(str(value))
    return values


def series_of(ticker):
    return ticker.split("-")[0]


def price_of(market, key):
    """Recorded dollar price, or ``None`` when the venue shows no quote on that side."""
    raw = market.get(key)
    if raw in (None, ""):
        return None
    value = Decimal(str(raw))
    return value if value > 0 else None


def executable_ask(market, side, yes_side):
    """Ask to buy the fair-value side, with the recorded size at that price.

    Buying the YES side pays ``yes_ask_dollars``; buying the other side pays the venue's own
    ``no_ask_dollars``, which is the complement of the YES bid after rounding. Sizes follow the
    same substitution: the NO ask sits on the YES bid.
    """
    if side == yes_side:
        price, size = price_of(market, "yes_ask_dollars"), market.get("yes_ask_size_fp")
    else:
        price, size = price_of(market, "no_ask_dollars"), market.get("yes_bid_size_fp")
    if price is None or price >= 1:
        return None
    return price, Decimal(str(size)) if size not in (None, "") else None


def contract_sides(market_type, *, league=None, yes_side=None):
    """The two sides of one Kalshi contract: YES and NO.

    A two-way market's NO is the other outcome; a soccer result contract's NO is "not this
    outcome" (``NOT_HOME``...; see ``nfr.three_way``).
    """
    if market_type == "MONEY" and is_three_way_league(league):
        return three_way_contract_sides(yes_side)
    return ("OVER", "UNDER") if market_type == "TOTAL" else ("HOME", "AWAY")


def record_closes(quotes, now, risk, database_url=None):
    """Keep this read's Pinnacle ladders for games about to start and score started trades."""

    from nfr.persistence import db
    from nfr.trade_close import (
        LADDER_WINDOW,
        ladder_snapshots,
        record_ladders,
        record_trade_closes,
    )

    snapshots = ladder_snapshots(quotes, now, risk, starting_within=LADDER_WINDOW)
    with db.session_scope(database_url) as session:
        ladders = record_ladders(session, snapshots, now)
        scored = record_trade_closes(session, now)
    return {"ladders": ladders, "scored": scored}


def _sweep_silent_opportunities(now, database_url=None):
    from nfr.persistence import db
    from nfr.services.record import expire_silent_opportunities

    with db.session_scope(database_url) as session:
        return expire_silent_opportunities(now, OPPORTUNITY_MAX_SILENCE_SECONDS, session=session)


def dislocation_rows(pairs, markets, now, risk, strategy, multipliers):
    """Diagnostic rows for every proposal whose two-sided source pair is fresh and coherent.

    ``pairs`` maps a market key to that market's quotes.

    ``now`` must be the **scoring** instant, taken after the quotes were received. Passing the
    poll-start time instead makes every freshly received quote look like it arrived from the
    future and marks the whole board stale, which is exactly the defect this signature
    documents.
    """
    rows = []
    for proposal in proposals([q for pair in pairs.values() for q in pair], markets):
        market, kalshi = proposal["market"], proposal["kalshi_market"]
        quotes = pairs.get(market.key, [])
        lifecycle, lifecycle_gap = settlement_policy(market.event.league, market.market_type)
        for side in contract_sides(
            market.market_type, league=market.event.league, yes_side=proposal["yes_side"]
        ):
            fair = estimate(quotes, side, now, risk)
            ask = executable_ask(kalshi, side, proposal["yes_side"])
            # The shared fair-value path reports one reason string for both "the reference is
            # older than the policy" and "the reference arrived after the scoring instant".
            # Record the discriminating facts here so a reader cannot misread which happened.
            latest_receipt = max((q.received_timestamp for q in quotes), default=None)
            series = series_of(kalshi["ticker"])
            multiplier = multipliers.get(series, Decimal(1))
            priced = strategy.model_copy(update={"fee_multiplier": multiplier})
            quantity = EVALUATION_STAKE / ask[0] if ask else None
            fee = fee_per_contract(ask[0], quantity, priced) if ask else None
            line_source = next(
                (
                    q.provider_metadata.get("line_source")
                    for q in quotes
                    if q.provider_metadata.get("line_source")
                ),
                None,
            )
            allowance = (
                fair.uncertainty
                + strategy.latency_allowance
                + strategy.adverse_selection_allowance
                + strategy.model_risk_allowance
            )
            raw_edge = fair.probability - ask[0] if ask else None
            robust_fair = (
                fair.robust_probability
                if fair.robust_probability is not None
                else (fair.probability)
            )
            net_edge = (
                robust_fair - ask[0] - fee if raw_edge is not None and fee is not None else None
            )
            rows.append(
                {
                    "received_at": now.isoformat(),
                    "decision": DECISION,
                    # Identity keys for the durable store (docs/PERSISTENCE_AND_API_SPEC.md
                    # section 4a). Without participants and start time a row cannot be
                    # recorded: the store fails closed rather than inventing a placeholder.
                    "sport": market.event.sport,
                    "league": market.event.league,
                    "home_team": market.event.home_team,
                    "away_team": market.event.away_team,
                    "period": market.event.period,
                    "market_type": market.market_type,
                    "event_rules": market.event.rules,
                    "settlement_supported": lifecycle is not None,
                    "settlement_policy": (
                        f"{lifecycle['period']}:{lifecycle['rules']}"
                        if lifecycle is not None
                        else None
                    ),
                    "settlement_gap": lifecycle_gap,
                    "strike": str(market.strike) if market.strike is not None else None,
                    "scheduled_start": market.event.scheduled_start.isoformat(),
                    "kalshi_ticker": kalshi["ticker"],
                    "series_ticker": series,
                    "yes_side": proposal["yes_side"],
                    "side": side,
                    "ask": str(ask[0]) if ask else None,
                    "ask_size_contracts": str(ask[1]) if ask and ask[1] is not None else None,
                    # Recorded venue quotes, so a reader can verify that ``ask`` really is the
                    # venue's ask for this side and see the spread it sits in.
                    "venue_yes_bid": kalshi.get("yes_bid_dollars"),
                    "venue_yes_ask": kalshi.get("yes_ask_dollars"),
                    "venue_no_bid": kalshi.get("no_bid_dollars"),
                    "venue_no_ask": kalshi.get("no_ask_dollars"),
                    "fair_probability": str(fair.probability),
                    "robust_fair_probability": str(robust_fair),
                    "devig_probabilities": {
                        method: str(value) for method, value in fair.method_probabilities.items()
                    },
                    "fair_valid": fair.valid,
                    "fair_reason": fair.reason,
                    "uncertainty": str(fair.uncertainty),
                    "source_age_seconds": str(max(fair.source_ages.values(), default=Decimal(0))),
                    "latest_quote_received_at": (
                        latest_receipt.isoformat() if latest_receipt else None
                    ),
                    "scored_after_receipt": (
                        bool(latest_receipt <= now) if latest_receipt else None
                    ),
                    "scoring_version": SCORING_VERSION,
                    "line_source": line_source,
                    # Where Pinnacle\'s main line stood at this read (nfr.trade_close line move).
                    "main_line": main_line_of(quotes),
                    "evaluated_quantity": str(quantity) if quantity is not None else None,
                    "fee_per_contract": str(fee) if fee is not None else None,
                    "fee_multiplier": str(multiplier),
                    "allowance": str(allowance) if ask else None,
                    "raw_edge": str(raw_edge) if raw_edge is not None else None,
                    # Strict expected profit per $1-payout contract after the real fee, under
                    # the least favourable de-vig.
                    "net_edge": str(net_edge) if net_edge is not None else None,
                    "allowance_adjusted_edge": (
                        str(net_edge - allowance) if net_edge is not None else None
                    ),
                    "required_threshold": "0",
                }
            )
    return rows


def quantile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(fraction * (len(ordered) - 1) + 0.5))
    return ordered[index]


def summarize(rows):
    """Distribution of raw and net edge, overall and per league/market type."""

    def block(selected):
        with_ask = [row for row in selected if row["raw_edge"] is not None]
        valid = [row for row in with_ask if row["fair_valid"]]
        raw = [Decimal(row["raw_edge"]) for row in valid]
        net = [Decimal(row["net_edge"]) for row in valid if row["net_edge"] is not None]
        net_valid = [row for row in valid if row["net_edge"] is not None]
        best = max(net_valid, key=lambda row: Decimal(row["net_edge"]), default=None)
        return {
            "observations": len(selected),
            # Repeated polls of one contract are one market, not many experiments.
            "distinct_contract_sides": len(
                {(row["kalshi_ticker"], row["side"]) for row in selected}
            ),
            "valid_contract_sides": len({(row["kalshi_ticker"], row["side"]) for row in valid}),
            "with_ask": len(with_ask),
            "valid_references": len(valid),
            "max_raw_edge": str(max(raw)) if raw else None,
            "median_raw_edge": str(quantile(raw, 0.5)) if raw else None,
            "p90_raw_edge": str(quantile(raw, 0.9)) if raw else None,
            "max_net_edge": str(max(net)) if net else None,
            "raw_edge_above_fee": sum(
                Decimal(row["raw_edge"]) > Decimal(row["fee_per_contract"]) for row in valid
            ),
            "net_positive": sum(Decimal(row["net_edge"]) > 0 for row in valid),
            "invalid_reasons": sorted(
                {row["fair_reason"] for row in with_ask if not row["fair_valid"]}
            ),
            "best": best,
        }

    groups = defaultdict(list)
    league_groups = defaultdict(list)
    for row in rows:
        groups[f"{row['league']}:{row['market_type']}"].append(row)
        league_groups[row["league"]].append(row)
    return {
        "overall": block(rows),
        "by_family": {name: block(group) for name, group in sorted(groups.items())},
        "by_league": {name: block(group) for name, group in sorted(league_groups.items())},
    }


def coverage_by_league(
    leagues,
    quotes,
    rows,
    paper=None,
    errors=None,
    polls=1,
    provider_events=None,
    provider_failures=None,
    requested_series=None,
    deferred_by_league=None,
):
    """Per-league ingestion, eligibility and paper evidence for one bounded cycle."""

    paper = paper or {}
    errors = errors or []
    provider_events = provider_events or {}
    provider_failures = provider_failures or {}
    requested_series = list(requested_series) if requested_series is not None else None
    deferred_by_league = deferred_by_league or {}
    decisions = paper.get("decisions", [])
    result = {}
    for league in leagues:
        league_quotes = [quote for quote in quotes if quote.market.event.league == league]
        league_rows = [row for row in rows if row.get("league") == league]
        league_decisions = [row for row in decisions if row.get("league") == league]
        fresh_rows = [
            row
            for row in league_rows
            if row.get("fair_valid") is True
            and row.get("scored_after_receipt") is True
            and Decimal(str(row.get("source_age_seconds") or "Infinity")) <= RESEARCH_POLICY_SECONDS
        ]
        eligible = [
            row
            for row in fresh_rows
            if row.get("settlement_supported") is True
            and row.get("ask") is not None
            and row.get("fee_per_contract") is not None
            and Decimal(str(row.get("ask_size_contracts") or 0))
            >= Decimal(10) / Decimal(str(row["ask"]))
        ]
        positive = [
            row
            for row in eligible
            if row.get("net_edge") is not None and Decimal(str(row["net_edge"])) > 0
        ]
        event_count = int(provider_events.get(league) or 0)
        if not event_count:
            event_count = len(
                {
                    (row.get("home_team"), row.get("away_team"), row.get("scheduled_start"))
                    for row in league_rows
                }
            )
        rejection_counts = Counter(
            _coverage_reason(row.get("reason"))
            for row in league_decisions
            if row.get("outcome") == "rejected"
        )
        rejection_counts.update(
            _coverage_reason(failure.get("reason")) for failure in provider_failures.get(league, [])
        )
        requested_for_league = [
            series
            for series in (
                requested_series
                if requested_series is not None
                else SERIES_BY_LEAGUE.get(league, ())
            )
            if LEAGUE_BY_SERIES.get(series) == league
        ]
        deferred_for_league = list(deferred_by_league.get(league, []))
        gaps = [
            error.get("error")
            for error in errors
            if error.get("league") == league
            or any(series in str(error.get("series", "")) for series in SERIES_BY_LEAGUE[league])
        ]
        if not league_quotes:
            gaps.append(
                "provider events were present but none normalized as pregame supported quotes"
                if event_count
                else "provider returned no events or the source was unavailable"
            )
        if league_rows and not any(row.get("settlement_supported") for row in league_rows):
            gaps.append("no row had a supported full-game settlement lifecycle")
        if not league_rows:
            if requested_for_league:
                gaps.append(
                    "no exact source-to-venue proposal was found in this cycle "
                    "(aliases or venue listing coverage)"
                )
            elif deferred_for_league:
                gaps.append("venue series deferred by the adaptive request budget")
            elif event_count:
                gaps.append("no supported pregame market family was available from the source")
        if event_count and not league_rows:
            gaps.append("provider events had no exact supported venue market match")
        result[league] = {
            "sport": PROFILES[league][2] if league in PROFILES else "unknown",
            "events": event_count,
            "observations": len(league_rows),
            "fresh_observations": len(fresh_rows),
            "fresh_eligible_markets": len(
                {(row.get("kalshi_ticker"), row.get("side")) for row in eligible}
            ),
            "positive_net_ev_candidates": len(
                {(row.get("kalshi_ticker"), row.get("side")) for row in positive}
            ),
            "paper_entries_created": sum(
                row.get("outcome") == "opened" for row in league_decisions
            ),
            "paper_duplicates": sum(row.get("outcome") == "duplicate" for row in league_decisions),
            "paper_rejections": sum(row.get("outcome") == "rejected" for row in league_decisions),
            "rejection_reasons": dict(rejection_counts),
            "source_market_types": sorted({row.get("market_type") for row in league_rows}),
            "venue_series": requested_for_league,
            "supported_venue_series": list(SERIES_BY_LEAGUE.get(league, ())),
            "deferred_venue_series": deferred_for_league,
            # Every selected league receives exactly one Owls attempt per poll; series
            # discovery is explicit so the budget allocation is auditable.
            "owls_request_attempts": polls,
            "kalshi_series_request_attempts": len(requested_for_league) * polls,
            "coverage_gaps": sorted(set(gaps)),
        }
    return result


def _coverage_reason(reason):
    text = str(reason or "unspecified")
    if text.startswith("net edge ") and "does not clear the positive" in text:
        return "net edge below positive requirement"
    return text


def append_rows(rows, path=ROWS):
    """Append diagnostic rows; called off the event loop."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with Path(path).open("a") as handle:
        handle.writelines(dumps(row) + "\n" for row in rows)


def monthly_remaining_of(rate_limits) -> int | None:
    values = []
    for headers in (rate_limits or {}).values():
        try:
            values.append(int((headers or {}).get("x-ratelimit-remaining-month")))
        except (TypeError, ValueError):
            continue
    return min(values) if values else None


def stored_owls_monthly_remaining(path=OUT, quota_path=None):
    """Lowest x-ratelimit-remaining-month the previous cycle observed, else the last one any
    cycle observed (``quota_path``), or ``None`` (bug hunt M1: the guard must fail closed)."""

    try:
        payload = json.loads(Path(path).read_text())
        found = monthly_remaining_of(payload.get("provider_rate_limits"))
        if found is not None:
            return found
    except (OSError, TypeError, ValueError, AttributeError):
        pass
    try:
        return int(json.loads(Path(quota_path or OWLS_QUOTA).read_text())["remaining"])
    except (OSError, TypeError, ValueError, KeyError):
        return None


def owls_feed_entry(checked_at: str, source=None, error: str | None = None) -> dict:
    """One league's Owls feed state for OWLS_FEED (no payload, no credentials)."""
    meta = getattr(source, "last_meta", None) or {}
    feed = meta.get("feed") if isinstance(meta.get("feed"), dict) else {}
    fresh = meta.get("freshness") if isinstance(meta.get("freshness"), dict) else {}
    return {
        "checked_at": checked_at,
        "usable": getattr(source, "last_usable", None) if error is None else False,
        "available": meta.get("available"),
        "events": meta.get("events"),
        "provider_timestamp": meta.get("timestamp"),
        "feed_state": feed.get("state"),
        "stale": fresh.get("stale"),
        "error": error,
    }


def merge_owls_feed(path, updates: dict[str, dict]) -> None:
    if not updates:
        return
    try:
        current = json.loads(Path(path).read_text())
        leagues = current.get("leagues") if isinstance(current, dict) else None
    except (OSError, ValueError):
        leagues = None
    leagues = dict(leagues or {})
    leagues.update(updates)
    write_atomic(path, json.dumps({"schema": 1, "leagues": leagues}, sort_keys=True) + "\n")


def write_atomic(path, text: str) -> None:
    """Write via a unique temp file and ``os.replace`` so a reader never sees a torn file."""

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temp.write_text(text)
    os.replace(temp, path)


def owls_limit_for_quota(owls_limit, monthly_remaining):
    if monthly_remaining is not None and monthly_remaining < OWLS_MONTHLY_RESERVE:
        return min(owls_limit, OWLS_LOW_QUOTA_LIMIT)
    return owls_limit


def stored_next_events(path=OUT):
    """Read the prior cycle's earliest starts for urgency-first league rotation."""

    try:
        payload = json.loads(Path(path).read_text())
    except (OSError, TypeError, ValueError):
        return {}
    values = payload.get("next_event_by_league")
    return dict(values) if isinstance(values, dict) else {}


async def _read_market_page(client, budget, ticker, cursor, index, errors, retries):
    """One ``/markets`` page of an open series, with one 429 retry; ``None`` on failure."""

    params = {"series_ticker": ticker, "status": "open", "limit": 1000}
    if cursor:
        params["cursor"] = cursor
    for attempt in range(KALSHI_MAX_DISCOVERY_ATTEMPTS):
        try:
            budget.reserve("kalshi_rest")
            return await client.markets(**params)
        except BudgetExceeded as error:
            errors.append({"poll": index, "series": ticker, "error": f"budget: {error}"[:100]})
            return None
        except RuntimeError as error:
            message = str(error)
            if "HTTP 429" in message and attempt + 1 < KALSHI_MAX_DISCOVERY_ATTEMPTS:
                retries.append(
                    {
                        "poll": index,
                        "series": ticker,
                        "attempt": attempt + 1,
                        "delay_seconds": KALSHI_429_RETRY_DELAY_SECONDS,
                        "error": message[:80],
                    }
                )
                await asyncio.sleep(KALSHI_429_RETRY_DELAY_SECONDS)
                continue
            errors.append({"poll": index, "series": ticker, "error": message[:80]})
            await asyncio.sleep(KALSHI_DISCOVERY_INTERVAL_SECONDS)
            return None
    return None


async def _discover_markets(
    client,
    budget,
    series,
    index,
    errors,
    retries,
    *,
    concurrency=KALSHI_DISCOVERY_CONCURRENCY,
    spacing=KALSHI_DISCOVERY_SPACING_SECONDS,
    listing_cost=None,
    cost_path=None,
    bucket_tokens=KALSHI_READ_BUCKET_TOKENS,
    refill=KALSHI_READ_REFILL_PER_SECOND,
):
    """Every active market of ``series``, in series order, reading series concurrently and
    pacing starts against Kalshi's read bucket (see KALSHI_READ_BUCKET_TOKENS).

    Follows each listing cursor (bug hunt H4: full college slates exceed one 1000-market page).
    A further page is read only while reads remain for every series whose first page is not
    yet read plus the settlement reserve, and at most KALSHI_MAX_PAGES_PER_SERIES pages; a
    cut-short listing is reported.
    """

    loop = asyncio.get_running_loop()
    gate = asyncio.Semaphore(max(1, concurrency))
    first_pending = set(range(len(series)))
    out_of_budget = object()
    retries_before = len(retries)
    cost = load_listing_cost(cost_path) if listing_cost is None else listing_cost
    # Local mirror of Kalshi's bucket, assumed full at the cycle start (the previous listings
    # were ~60 s ago) less one request's margin. Starts are scheduled serially, so a start
    # only ever takes tokens that will be there.
    bucket = {"tokens": float(max(0, bucket_tokens - cost)), "at": loop.time()}
    schedule = {"next": loop.time()}

    def take_slot() -> float:
        """The time this request may start (reserves its tokens)."""
        now = loop.time()
        start = max(now, schedule["next"])
        tokens = min(bucket_tokens, bucket["tokens"] + (start - bucket["at"]) * refill)
        if tokens < cost:
            start += (cost - tokens) / refill
            tokens = cost
        bucket["tokens"], bucket["at"] = tokens - cost, start
        throttled = len(retries) > retries_before  # a 429 was seen this cycle
        gap = max(spacing, KALSHI_DISCOVERY_FALLBACK_SPACING_SECONDS) if throttled else spacing
        schedule["next"] = start + gap
        return start

    async def paced_page(position, ticker, cursor, page):
        async with gate:
            start = take_slot()
            if start > loop.time():
                await asyncio.sleep(start - loop.time())
            # The budget check and _read_market_page's reservation run with no await between
            # them, so concurrent series can never both take the last spare read.
            if page:
                remaining = budget.limits["kalshi_rest"] - budget.counts["kalshi_rest"]
                if remaining <= ADAPTIVE_SETTLEMENT_RESERVE + len(first_pending):
                    return out_of_budget
            else:
                first_pending.discard(position)
            return await _read_market_page(client, budget, ticker, cursor, index, errors, retries)

    async def one_series(position, ticker):
        found, cursor = [], None
        for page in range(KALSHI_MAX_PAGES_PER_SERIES):
            payload = await paced_page(position, ticker, cursor, page)
            if payload is out_of_budget:
                errors.append(
                    {
                        "poll": index,
                        "series": ticker,
                        "error": "Kalshi discovery pagination incomplete: read budget",
                    }
                )
                return found
            if payload is None:
                return found
            found += [m for m in payload.get("markets", []) if m.get("status") == "active"]
            cursor = payload.get("cursor") or None
            if not cursor:
                return found
        errors.append(
            {
                "poll": index,
                "series": ticker,
                "error": "Kalshi discovery pagination incomplete: page cap",
            }
        )
        return found

    listed = await asyncio.gather(*(one_series(i, t) for i, t in enumerate(series)))
    header = (
        (getattr(client, "rate_limits", None) or {}).get("/markets", {}).get("x-ratelimit-cost")
    )
    learn_listing_cost(cost_path, cost, header, len(retries) > retries_before)
    return [market for found in listed for market in found]


def paper_candidate_rows(rows: list[dict]) -> list[int]:
    """Indexes of the rows the taker paper strategy could open (2026-12-02 latency review).

    ``nfr.paper_demo.assess_row`` rejects any row without a valid reference or with expected
    profit <= 0, so these are a superset of its entries; the strategy ranks entries within a
    scan by expected profit, so deciding them first yields the same positions, seconds sooner.
    """

    from nfr.paper_demo import expected_profit_per_contract

    return [
        i
        for i, row in enumerate(rows)
        if row.get("fair_valid") is True and (expected_profit_per_contract(row) or Decimal(0)) > 0
    ]


def remaining_scan(rows: list[dict], summary: dict, decided: set[int]) -> tuple[list[dict], dict]:
    """The rows the fast path did not decide, with their aligned store outcomes."""

    if not decided:
        return rows, summary
    keep = [i for i in range(len(rows)) if i not in decided]
    outcomes = summary.get("outcomes") or []
    if len(outcomes) != len(rows):
        raise ValueError("scan summary outcomes do not align with the scan rows")
    return [rows[i] for i in keep], {**summary, "outcomes": [outcomes[i] for i in keep]}


async def _fast_paper_step(
    rows: list[dict],
    database_url: str | None,
    now: datetime,
    paper_entries: list,
    errors: list,
    index: int,
) -> set[int]:
    """Record and decide the few paper candidates before the bulk store, then wake the live
    executor (``nfr.live.wakeup``). Returns the rows decided; on failure none (the full pass
    decides every row as before, only later)."""

    from nfr.paper_demo import process_scan_rows

    chosen = paper_candidate_rows(rows)
    if not chosen:
        return set()
    candidates = [rows[i] for i in chosen]
    try:
        summary = await asyncio.to_thread(
            persist_scan_rows, candidates, database_url=database_url, skip_unchanged=True
        )
        result = await asyncio.to_thread(
            process_scan_rows,
            candidates,
            scan_summary=summary,
            database_url=database_url,
            now=now,
        )
    except Exception as error:  # noqa: BLE001 - the full pass still decides these rows
        errors.append(
            {"poll": index, "step": "paper_fast", "error": f"{type(error).__name__}: {error}"[:200]}
        )
        return set()
    result["fast_path"] = True
    paper_entries.append(result)
    if result.get("opened"):
        wakeup.notify()
    return set(chosen)


NOVIG_FIRST_GAMES = 2  # games whose Novig markets are read before the first decision


def candidate_games(
    rows: list[dict], novig_fees=None, limit: int = NOVIG_FIRST_GAMES
) -> set[tuple]:
    """The few games read on Novig first and decided at once (latency, 2026-12-03).

    A game counts when some Kalshi or ProphetX side (valid reference) is profitable after its
    own book's fee, or after Novig's fee at the same price (Novig would qualify if it offers
    that price). The best ``limit`` games by that expected profit per contract are kept; every
    other game is still read and decided in the second pass, as before.
    (``fair > ask`` alone matched ~33 of 77 games, more than Novig's 6-event cap, so the
    first pass was the whole census and nothing got faster.)
    """

    from nfr.paper_demo import PAPER_ADVERSE_DRIFT, _decimal
    from nfr.venues.fees import fee_for, load_venue_fees
    from research.venue_census import row_game

    novig_fees = novig_fees or load_venue_fees()["novig"]
    best: dict[tuple, Decimal] = {}
    for row in rows:
        fair, ask = _decimal(row.get("robust_fair_probability")), _decimal(row.get("ask"))
        if row.get("fair_valid") is not True or fair is None or ask is None:
            continue
        if not Decimal(0) < ask < Decimal(1):
            continue
        fees = [_decimal(row.get("fee_per_contract"))]
        quote = fee_for(novig_fees, price=ask, quantity=Decimal(1))
        fees.append(None if quote is None else quote.per_contract)
        for fee in fees:
            if fee is None:
                continue
            profit = fair - PAPER_ADVERSE_DRIFT - ask - fee
            if profit > 0:
                game = row_game(row)
                best[game] = max(best.get(game, profit), profit)
    ranked = sorted(best, key=lambda g: best[g], reverse=True)
    return set(ranked[:limit])


@dataclass
class VenuePrep:
    """Started when the scan is scored (latency, 2026-12-03): ProphetX rows (from the
    executor's snapshot, no request), the candidate games, and the Novig reads for those games
    first, running while the Kalshi rows are stored."""

    prophetx_rows: list = field(default_factory=list)
    candidates: set = field(default_factory=set)
    novig_state: dict | None = None
    novig_first: asyncio.Future | None = None
    # From the executor's signed board snapshot: the other games' Novig data, already in hand
    # (phase 2 makes no request). None: phase 2 reads the public catalog as before.
    novig_rest: list | None = None
    novig_source: str | None = None  # "board" | "public"
    error: str | None = None

    def cancel(self) -> None:
        if self.novig_first is not None and not self.novig_first.done():
            self.novig_first.cancel()


NOVIG_LISTING_CACHE = "novig_listing_cache.json"
# With the executor's board snapshot no Novig request waits, so the first pass can take every
# profitable candidate, not just the best two (it still stores only their Kalshi rows first).
BOARD_FIRST_GAMES = 12


async def _start_venue_reads(
    http,
    store,
    budget,
    pairs,
    rows,
    scored_at,
    risk,
    venues,
    errors,
    listing_cache=None,
    board_requested_at=None,
):
    from nfr.venues.fees import load_venue_fees
    from nfr.venues.novig import NovigClient, wait_for_board
    from nfr.venues.prophetx import read_snapshot
    from research.venue_census import (
        event_game,
        novig_board_collect,
        novig_listing,
        novig_read_events,
        prophetx_rows,
    )

    prep = VenuePrep()
    try:
        if "prophetx" in venues:
            # Prices from the executor's snapshot (the key never leaves the executor): no
            # request from the runner. A missing or stale snapshot is reported, not guessed.
            snapshot = await asyncio.to_thread(read_snapshot, now=scored_at)
            if snapshot is None:
                errors.append({"venue": "prophetx", "error": "snapshot missing or stale"})
            prep.prophetx_rows = prophetx_rows(
                pairs, snapshot, scored_at, risk, load_venue_fees()["prophetx"], list(rows)
            )
        board = None
        if "novig" in venues:
            # Prices from the executor's signed board read (no request from the runner): the
            # one it read on this cycle's request (``board_requested_at``), waiting briefly; a
            # missing or stale board falls back to the public catalog, as before.
            # (venue_runs[-1]["novig_source"] says which; /system watches the board's age.)
            board = await wait_for_board(board_requested_at, now=scored_at)
        limit = BOARD_FIRST_GAMES if board is not None else NOVIG_FIRST_GAMES
        prep.candidates = candidate_games(list(rows) + prep.prophetx_rows, limit=limit)
        if board is not None:
            events = {
                q[0].market.event.canonical_event_id: q[0].market.event for q in pairs.values() if q
            }
            collected = novig_board_collect(pairs, board)
            first = [c for c in collected if event_game(events[c["event_id"]]) in prep.candidates]
            prep.novig_rest = [c for c in collected if c not in first]
            done = asyncio.get_running_loop().create_future()
            done.set_result((None, first))
            prep.novig_first, prep.novig_source = done, "board"
        elif "novig" in venues:
            prep.novig_source = "public"
            client = NovigClient(http, store)

            async def first_pass():
                state = await novig_listing(client, budget, pairs, errors, cache=listing_cache)
                prep.novig_state = state
                collected = await novig_read_events(
                    client, budget, state, errors, games=prep.candidates
                )
                return client, collected

            prep.novig_first = asyncio.create_task(first_pass())
    except Exception as error:  # noqa: BLE001 - a venue never fails the Kalshi steps silently
        prep.error = f"{type(error).__name__}: {str(error)[:160]}"
    return prep


STORE_BATCH_ROWS = 50  # rows per transaction in the bulk Kalshi store (~0.3 s each)
STORE_YIELD_MAX_SECONDS = 30.0  # the bulk store never pauses longer than this in a cycle


def _wait_for(writing, deadline: float) -> None:
    """Pause the bulk store while the first pass is writing (``writing`` is set). SQLite has
    no writer fairness: without this pause the bulk thread takes the lock again right after
    each commit and the first pass waits for the whole store (seen in a test, 2026-12-03)."""

    while writing is not None and writing.is_set() and time.monotonic() < deadline:
        time.sleep(0.005)


def store_in_batches(
    rows, database_url=None, done=None, batch=STORE_BATCH_ROWS, writing=None
) -> dict:
    """The bulk Kalshi store in short transactions, so the best-venue first pass (running at
    the same time) waits for one batch at most, not the whole store (latency, 2026-12-03).

    ``writing``: a ``threading.Event`` the first pass sets while it writes; the store pauses
    between batches while it is set. ``done``: a summary already stored for some rows, ``{"indexes": [...], "summary": {...}}``
    (the candidate games' rows, stored first by ``BestRun``); those rows are not stored again.
    Returns one summary in ``persist_scan_rows``' shape, outcomes aligned with ``rows``. A
    failing batch raises (the cycle's store counts as failed, as before); batches already
    committed stay stored, which is safe because recording is idempotent per row.
    """

    rows = list(rows)
    outcomes: list = [None] * len(rows)
    parts = []
    if done:
        for i, outcome in zip(done["indexes"], done["summary"]["outcomes"], strict=True):
            outcomes[i] = outcome
        parts.append(done["summary"])
    todo = [i for i in range(len(rows)) if outcomes[i] is None]
    deadline = time.monotonic() + STORE_YIELD_MAX_SECONDS
    for start in range(0, len(todo), batch):
        _wait_for(writing, deadline)
        chunk = todo[start : start + batch]
        summary = persist_scan_rows(
            [rows[i] for i in chunk], database_url=database_url, skip_unchanged=True
        )
        for i, outcome in zip(chunk, summary["outcomes"], strict=True):
            outcomes[i] = outcome
        parts.append(summary)
    if not parts:
        parts.append(persist_scan_rows([], database_url=database_url))
    return _merge_summaries(parts, outcomes)


def _merge_summaries(parts: list[dict], outcomes: list[dict]) -> dict:
    statuses = [o.get("status") for o in outcomes]
    merged = dict(parts[0])
    merged.update(
        rows=len(outcomes),
        recorded=statuses.count("recorded"),
        duplicates=statuses.count("duplicate"),
        rejected=statuses.count("rejected"),
        unchanged=statuses.count("unchanged"),
        events=len({o["event_id"] for o in outcomes if o.get("event_id")}),
        markets=len({o["market_id"] for o in outcomes if o.get("market_id")}),
        opportunities=len({o["opportunity_id"] for o in outcomes if o.get("opportunity_id")}),
        opportunities_created=sum(
            1 for o in outcomes if o.get("opportunity_id") and o.get("created_opportunity")
        ),
        observations=statuses.count("recorded"),
        rejections=[r for part in parts for r in part.get("rejections") or []],
        outcomes=outcomes,
    )
    return merged


class BestRun:
    """Paper-only venues and the best-venue strategy for one scan, in two phases; failures
    never touch the Kalshi steps.

    Phase 1 (``phase_one``, latency 2026-12-03): the candidate games (``candidate_games``).
    Their Kalshi rows are stored on their own, before the bulk store, and they are decided as
    soon as their Novig markets are read; the live executor is then woken. Phase 2
    (``phase_two``, after the bulk store): the rest of the Novig census and every other game.
    ``process_best`` keeps one position per game and the phases hold disjoint games, so the
    positions are the ones a single pass would open (only the order across games differs,
    which matters only at the open-position cap). Storing the candidate rows twice is safe:
    the store is idempotent for identical rows.
    """

    def __init__(
        self, http, budget, pairs, rows, scored_at, risk, venues, best, database_url,
        errors, venue_runs, best_runs, step_errors, index, prep: VenuePrep,
    ):  # fmt: skip
        self.http, self.budget, self.pairs, self.rows = http, budget, pairs, list(rows)
        self.scored_at, self.risk, self.venues, self.best = scored_at, risk, venues, best
        self.database_url, self.errors, self.venue_runs = database_url, errors, venue_runs
        self.best_runs, self.step_errors, self.index, self.prep = (
            best_runs,
            step_errors,
            index,
            prep,
        )
        self.games: set = set(prep.candidates)
        self.client = None
        self.carry: list = []  # venue rows read in phase 1 but decided in phase 2
        self.persisted = self.all_rows = 0
        self.stored_candidates: dict | None = None  # {"indexes", "summary"} once stored
        self.writing = threading.Event()  # set while phase 1 writes: the bulk store pauses
        self._stored = False
        if prep.error:
            venue_runs.append({"error": prep.error})
            step_errors.append({"poll": index, "step": "venues", "error": prep.error})

    def _fail(self, step: str, phase: int, error: Exception, runs: list) -> None:
        message = f"{type(error).__name__}: {str(error)[:160]}"
        runs.append({"phase": phase, "error": message})
        self.step_errors.append({"poll": self.index, "step": step, "error": message})

    def _novig_rows(self, collected) -> list:
        from nfr.venues.fees import load_venue_fees
        from research.venue_census import novig_rows

        return novig_rows(
            self.pairs, collected, self.scored_at, self.risk, load_venue_fees()["novig"], self.rows
        )

    async def _decide(self, venue_rows, kalshi_rows, kalshi_outcomes, phase) -> None:
        if phase == 1:
            self.writing.set()
        try:
            await self._decide_now(venue_rows, kalshi_rows, kalshi_outcomes, phase)
        finally:
            self.writing.clear()

    async def _decide_now(self, venue_rows, kalshi_rows, kalshi_outcomes, phase) -> None:
        summary = {"outcomes": []}
        try:
            if self.venues:
                await asyncio.to_thread(append_rows, venue_rows, VENUE_ROWS)
                summary = await asyncio.to_thread(
                    persist_scan_rows,
                    venue_rows,
                    database_url=self.database_url,
                    skip_unchanged=True,
                )
            self.persisted += summary.get("observations") or 0
            self.all_rows += len(venue_rows)
        except Exception as error:  # noqa: BLE001
            self._fail("venues", phase, error, self.venue_runs)
            venue_rows, summary = [], {"outcomes": []}
        if not self.best or kalshi_outcomes is None:
            return
        batch = list(kalshi_rows) + list(venue_rows)
        if not batch:
            return
        try:
            from nfr.paper_best import process_best

            result = await asyncio.to_thread(
                process_best,
                batch,
                list(kalshi_outcomes) + list(summary["outcomes"]),
                now=self.scored_at,
                database_url=self.database_url,
            )
            self.best_runs.append({**result, "phase": phase})
            if (result or {}).get("opened"):
                wakeup.notify()  # the live executor mirrors this strategy: send it now
        except Exception as error:  # noqa: BLE001
            self._fail("best", phase, error, self.best_runs)

    async def store_candidates(self) -> dict | None:
        """Store the candidate games' Kalshi rows on their own (one short transaction, while
        their Novig markets are still being read). ``None`` when there was nothing to store,
        or it failed: phase 1 then cannot decide, every game moves to phase 2, and the bulk
        store takes those rows."""

        from research.venue_census import row_game

        if self._stored:
            return self.stored_candidates
        self._stored = True
        indexes = [i for i, row in enumerate(self.rows) if row_game(row) in self.games]
        if not self.best or not indexes:
            return None  # nothing to store here: the bulk store takes every row
        try:
            summary = await asyncio.to_thread(
                persist_scan_rows,
                [self.rows[i] for i in indexes],
                database_url=self.database_url,
                skip_unchanged=True,
            )
            self.stored_candidates = {"indexes": indexes, "summary": summary}
        except Exception as error:  # noqa: BLE001 - phase 2 decides these games instead
            self._fail("persist", 1, error, self.best_runs)
        return self.stored_candidates

    async def phase_one(self, stored_summary: dict | None = None) -> None:
        """Decide the candidate games. ``stored_summary``: the bulk store's outcomes if it
        already ran; otherwise the candidate games' stored rows (``store_candidates``)."""

        from research.venue_census import row_game

        if stored_summary is None and self.best:
            await self.store_candidates()
        first_novig: list = []
        try:
            if self.prep.novig_first is not None:
                self.client, collected = await self.prep.novig_first
                first_novig = self._novig_rows(collected)
        except Exception as error:  # noqa: BLE001
            self._fail("venues", 1, error, self.venue_runs)
        keep = [i for i, row in enumerate(self.rows) if row_game(row) in self.games]
        kalshi_rows = [self.rows[i] for i in keep]
        outcomes = None
        if stored_summary is not None:
            outcomes = [stored_summary["outcomes"][i] for i in keep]
        elif not kalshi_rows:
            outcomes = []
        elif self.stored_candidates is not None:
            outcomes = list(self.stored_candidates["summary"]["outcomes"])
        if outcomes is None and self.best:
            # Without stored Kalshi rows phase 1 cannot decide: every game moves to phase 2.
            self.carry, self.games = list(first_novig), set()
            return
        px = [r for r in self.prep.prophetx_rows if row_game(r) in self.games]
        await self._decide(px + first_novig, kalshi_rows, outcomes, 1)

    async def phase_two(self, stored_summary: dict | None) -> None:
        """The rest of the Novig census and every other game (after the bulk store)."""

        from research.venue_census import novig_read_events, row_game

        second_novig: list = []
        try:
            if self.prep.novig_rest is not None:
                second_novig = self._novig_rows(self.prep.novig_rest)
            elif self.client is not None and self.prep.novig_state is not None:
                collected = await novig_read_events(
                    self.client, self.budget, self.prep.novig_state, self.errors
                )
                second_novig = self._novig_rows(collected)
        except Exception as error:  # noqa: BLE001
            self._fail("venues", 2, error, self.venue_runs)
        keep = [i for i, row in enumerate(self.rows) if row_game(row) not in self.games]
        outcomes = None
        if stored_summary is not None:
            outcomes = [stored_summary["outcomes"][i] for i in keep]
        px = [r for r in self.prep.prophetx_rows if row_game(r) not in self.games]
        await self._decide(
            px + self.carry + second_novig, [self.rows[i] for i in keep], outcomes, 2
        )
        self.venue_runs.append(
            {
                "rows": self.all_rows,
                "persisted": self.persisted,
                "candidate_games": len(self.games),
                "novig_source": self.prep.novig_source,
            }
        )


async def _venue_and_best_step(
    http,
    store,
    budget,
    pairs,
    rows,
    stored_summary,
    scored_at,
    risk,
    venues,
    best,
    database_url,
    errors,
    venue_runs,
    best_runs,
    step_errors,
    index,
    prep: VenuePrep | None = None,
):
    """Both phases after the bulk store (``BestRun``); the runner itself calls phase one
    before the bulk store."""

    if prep is None:
        prep = await _start_venue_reads(
            http, store, budget, pairs, rows, scored_at, risk, venues, errors
        )
    step = BestRun(
        http, budget, pairs, rows, scored_at, risk, venues, best, database_url,
        errors, venue_runs, best_runs, step_errors, index, prep,
    )  # fmt: skip
    try:
        await step.phase_one(stored_summary)
        await step.phase_two(stored_summary)
    finally:
        prep.cancel()


async def run(
    polls=1,
    interval=60.0,
    leagues=DEFAULT_LEAGUES,
    owls_limit=DEFAULT_OWLS_LIMIT,
    rest_limit=DEFAULT_REST_LIMIT,
    max_minutes=None,
    persist=True,
    paper=False,
    database_url=None,
    venues=(),
    novig_limit=0,
    best=False,
    kalshi_rescan_at=None,
):
    """Poll the board ``polls`` times; every request is reserved before it is made.

    ``venues`` (e.g. ``("novig",)``) adds paper-only venue rows priced against the same
    Pinnacle quotes, capped by ``novig_limit`` reads; ``best`` runs the $1 best-venue paper
    strategy (``nfr.paper_best``). Both default off, leaving the Kalshi cycle as it was.

    ``kalshi_rescan_at`` (seconds from the poll's start, e.g. 30): after the main pass, read
    Kalshi again and score it against the same Pinnacle quotes (``kalshi_pass``). Skipped when
    the main pass ends more than KALSHI_RESCAN_LATE_SECONDS after that point. Default off.

    Finished rows are appended to the JSONL provenance artifact *and* handed to the durable
    store through the service layer (``nfr.pipeline.persist_scan_rows``); the quant functions
    themselves never touch the database. ``persist=False`` keeps a run artifact-only.
    """
    settings = Settings()
    store = Store(settings.data_dir)
    owls_monthly_remaining = stored_owls_monthly_remaining()
    requested_owls_limit = owls_limit
    owls_limit = owls_limit_for_quota(owls_limit, owls_monthly_remaining)
    risk = Risk(reference_max_age_seconds=RESEARCH_POLICY_SECONDS, book_max_age_seconds=60)
    strategy = Strategy()
    multipliers = load_multipliers()
    configured_leagues = list(dict.fromkeys(leagues))
    supported_series = census_series(configured_leagues)
    seconds = max_minutes * 60 if max_minutes else polls * interval + 120
    limits = {"owls": owls_limit, "kalshi_rest": rest_limit}
    if "novig" in venues:
        limits["novig_rest"] = novig_limit
    budget = RequestBudget(limits, seconds)
    venue_runs: list = []
    best_runs: list = []
    all_rows, all_quotes, errors, retries, stored = [], [], [], [], []
    provider_events = {}
    provider_failures = {}
    provider_rate_limits = {}
    league_request_counts = Counter()
    league_plans = []
    scanned_leagues = []
    prior_next_events = stored_next_events()
    requested_series = []
    deferred_series_by_league = {}
    adaptive_runs = []
    paper_entries, settlements, maker_cycles, closes = [], [], [], []
    sweeps: list = []
    rescans: list[dict] = []
    # Seconds from each poll's start to each step's end (reaction-time work, 2026-12-05).
    phase_marks: list[dict] = []
    step_errors: list[dict[str, Any]] = []
    owls_feed: dict[str, dict] = {}
    async with httpx.AsyncClient(timeout=15) as http:
        client = KalshiClient(http, settings, store)
        for index in range(polls):
            started = datetime.now(UTC)
            remaining_polls = max(1, polls - index)
            poll_owl_limit = owls_limit // remaining_polls + (
                1 if owls_limit % remaining_polls else 0
            )
            league_plan = league_cycle_plan(
                configured_leagues,
                poll_owl_limit,
                next_event_by_league=prior_next_events,
                now=started,
            )
            league_plans.append(league_plan)
            poll_leagues = league_plan["selected"]
            scanned_leagues.extend(
                league for league in poll_leagues if league not in scanned_leagues
            )
            t0 = time.monotonic()
            marks: dict[str, float] = {}
            phase_marks.append(marks)

            def mark(name: str, marks=marks, t0=t0) -> None:
                marks[name] = round(time.monotonic() - t0, 2)

            quotes = []
            # Whole-number main lines: trade-close anchors only, never priced (nfr.trade_close).
            push_quotes = []
            # Every league's budget is reserved first (in priority order, stopping at the first
            # refusal, as before); the reads then run concurrently (~2 s -> ~0.4 s).
            reserved_leagues = []
            for league in poll_leagues:
                try:
                    budget.reserve("owls")
                except BudgetExceeded:
                    break
                league_request_counts[league] += 1
                reserved_leagues.append(league)

            async def read_league(league):
                source = None
                try:
                    source = OwlsInsight(
                        settings.owls_insight_api_key.get_secret_value(),
                        census_config(league),
                        store,
                    )
                    return source, await source.record_once(), None
                except (RuntimeError, ValueError) as failure:
                    return source, None, failure

            league_reads = await asyncio.gather(*(read_league(lg) for lg in reserved_leagues))
            for league, (source, league_quotes, league_error) in zip(
                reserved_leagues, league_reads, strict=True
            ):
                if league_error is None:
                    quotes += league_quotes
                    push_quotes += getattr(source, "last_push_quotes", [])
                    provider_events[league] = source.last_provider_events
                    provider_failures[league] = source.last_failures
                    owls_feed[league] = owls_feed_entry(datetime.now(UTC).isoformat(), source)
                else:
                    errors.append(
                        {"poll": index, "league": league, "error": str(league_error)[:80]}
                    )
                    owls_feed[league] = owls_feed_entry(
                        datetime.now(UTC).isoformat(), source, str(league_error)[:80]
                    )
                # Headers are captured even when the read itself failed (e.g. a 429 as the
                # quota runs out); the quota guard needs exactly those.
                if source is not None and getattr(source, "last_rate_limit", None):
                    provider_rate_limits[league] = dict(source.last_rate_limit)
            mark("owls")
            plan = adaptive_series_plan(quotes, poll_leagues, rest_limit)
            series = plan["series"]
            requested_series.extend(series)
            deferred_series_by_league = plan["deferred_by_league"]
            adaptive_runs.append(plan)
            pairs = defaultdict(list)
            for quote in quotes:
                pairs[quote.market.key].append(quote)
            all_quotes += quotes

            async def kalshi_pass(
                rescan: bool,
                index=index,
                mark=mark,
                started=started,
                series=series,
                pairs=pairs,
            ):
                """Kalshi listings -> scored rows -> stored -> paper/best decisions.

                ``rescan`` (owner request 2026-12-05): the same Pinnacle quotes against a
                fresh read of Kalshi, mid-cycle, so a Kalshi-side price move is acted on
                ~30 s sooner. It skips the sweep and the maker step; settlement and closes
                run once, after the main pass. Paper keys are time-independent, so a
                re-scan never opens a trade the main pass already opened.
                """
                tag = "rescan_" if rescan else ""
                markets = await _discover_markets(
                    client,
                    budget,
                    series,
                    index,
                    errors,
                    retries,
                    cost_path=settings.data_dir / "derived" / KALSHI_LISTING_COST_FILE,
                )
                mark(f"{tag}kalshi")
                # Ask the executor for this cycle's Novig board now: it is read while the Kalshi
                # rows below are scored and saved, then waited for in _start_venue_reads.
                board_requested_at = None
                if persist and "novig" in venues:
                    from nfr.venues.novig import request_board

                    board_requested_at = request_board()
                scored_at = datetime.now(UTC)
                rows = dislocation_rows(pairs, markets, scored_at, risk, strategy, multipliers)
                mark(f"{tag}scored")
                for row in rows:
                    row["poll_started_at"] = started.isoformat()
                all_rows.extend(rows)
                await asyncio.to_thread(append_rows, rows)
                mark(f"{tag}rows_written")
                # Start the venue reads now (ProphetX rows, then Novig for the candidate games
                # first) so they run while the Kalshi rows are stored (latency, 2026-12-03).
                prep = best_step = None
                if persist and (venues or best):
                    prep = await _start_venue_reads(
                        http,
                        store,
                        budget,
                        pairs,
                        rows,
                        scored_at,
                        risk,
                        venues,
                        errors,
                        listing_cache=settings.data_dir / "derived" / NOVIG_LISTING_CACHE,
                        board_requested_at=board_requested_at,
                    )
                    best_step = BestRun(
                        http, budget, pairs, rows, scored_at, risk, venues, best, database_url,
                        errors, venue_runs, best_runs, step_errors, index, prep,
                    )  # fmt: skip
                    mark(f"{tag}venue_prep")
                fast_rows: set[int] = set()
                if persist and paper:
                    fast_rows = await _fast_paper_step(
                        rows, database_url, scored_at, paper_entries, errors, index
                    )
                    mark(f"{tag}paper_fast")
                # The best-venue strategy (mirrored by the live executor) decides its candidate
                # games first: their Kalshi rows are stored on their own, then the bulk store runs
                # in short batches *alongside* the first pass, so neither waits for the other
                # beyond one batch (latency, 2026-12-03).
                store_task = None
                if best_step is not None:
                    try:
                        await best_step.store_candidates()
                    except Exception as error:  # noqa: BLE001 - the bulk store takes the rows
                        message = f"{type(error).__name__}: {str(error)[:160]}"
                        step_errors.append({"poll": index, "step": "persist", "error": message})
                    mark(f"{tag}candidates_stored")
                if persist:
                    done = best_step.stored_candidates if best_step is not None else None
                    store_task = asyncio.create_task(
                        asyncio.to_thread(
                            store_in_batches,
                            rows,
                            database_url,
                            done,
                            writing=best_step.writing if best_step is not None else None,
                        )
                    )
                if best_step is not None:
                    try:
                        await best_step.phase_one()
                    except Exception as error:  # noqa: BLE001 - phase 2 still runs
                        message = f"{type(error).__name__}: {str(error)[:160]}"
                        step_errors.append({"poll": index, "step": "best", "error": message})
                    mark(f"{tag}best_first_pass")
                if persist:
                    # Each step has its own failure boundary (bug hunt H2): one failing step is
                    # recorded in ``step_errors`` (the runner counts the cycle as failed) and never
                    # skips the others. Settlement does not depend on this cycle's rows, so it runs
                    # even when recording them failed.
                    stored_summary = None
                    try:
                        stored_summary = await store_task
                        stored.append(stored_summary)
                    except Exception as error:  # noqa: BLE001
                        message = f"{type(error).__name__}: {str(error)[:160]}"
                        stored.append({"error": message})
                        step_errors.append({"poll": index, "step": "persist", "error": message})
                    mark(f"{tag}stored")
                    # Then every other game, right after the bulk store: the sweep, the full Kalshi
                    # paper pass and the maker step don't feed it and used to delay it by ~10 s.
                    if best_step is not None:
                        try:
                            await best_step.phase_two(stored_summary)
                        finally:
                            prep.cancel()
                        mark(f"{tag}best_second_pass")
                    if not rescan:
                        # Lines that stop being observed (a withdrawn Pinnacle alternate, a market
                        # that delists) never get a row that moves them out of "active", and nothing
                        # else expires opportunities whose event has started. Sweep both every cycle.
                        try:
                            sweeps.append(
                                await asyncio.to_thread(
                                    _sweep_silent_opportunities, scored_at, database_url
                                )
                            )
                        except Exception as error:  # noqa: BLE001
                            message = f"{type(error).__name__}: {str(error)[:160]}"
                            sweeps.append(f"error: {message}")
                            step_errors.append({"poll": index, "step": "sweep", "error": message})
                    if paper:
                        from nfr.paper_demo import process_scan_rows
                        from nfr.paper_maker import process_maker_cycle

                        if stored_summary is not None:
                            try:
                                # The fast path already decided its rows (all that could qualify);
                                # the rest are decided here, so no row is counted twice.
                                rest_rows, rest_summary = remaining_scan(
                                    rows, stored_summary, fast_rows
                                )
                                full = await asyncio.to_thread(
                                    process_scan_rows,
                                    rest_rows,
                                    scan_summary=rest_summary,
                                    database_url=database_url,
                                    now=scored_at,
                                )
                                paper_entries.append(full)
                                if full.get("opened"):
                                    wakeup.notify()
                            except Exception as error:  # noqa: BLE001
                                message = f"{type(error).__name__}: {str(error)[:160]}"
                                paper_entries.append({"error": message})
                                step_errors.append(
                                    {"poll": index, "step": "paper", "error": message}
                                )
                            if not rescan:
                                # The maker strategy reads only this cycle's rows and /markets pages.
                                # Its failure never blocks taker entries or settlement.
                                try:
                                    maker_cycles.append(
                                        await asyncio.to_thread(
                                            process_maker_cycle,
                                            rows,
                                            markets,
                                            scan_summary=stored_summary,
                                            database_url=database_url,
                                            now=scored_at,
                                        )
                                    )
                                except Exception as error:  # noqa: BLE001
                                    message = f"{type(error).__name__}: {str(error)[:160]}"
                                    maker_cycles.append({"error": message})
                                    step_errors.append(
                                        {"poll": index, "step": "maker", "error": message}
                                    )
                        mark(f"{tag}paper_full_and_maker")
                return scored_at

            scored_at = await kalshi_pass(False)
            if persist and paper:
                from nfr.paper_best import BEST_STRATEGY_ID
                from nfr.paper_demo import PAPER_STRATEGY_ID, settle_open_paper_trades
                from nfr.paper_maker import MAKER_STRATEGY_ID

                strategy_ids = (PAPER_STRATEGY_ID, MAKER_STRATEGY_ID) + (
                    (BEST_STRATEGY_ID,) if best else ()
                )
                try:
                    settlements.append(
                        await settle_open_paper_trades(
                            client,
                            budget=budget,
                            database_url=database_url,
                            now=scored_at,
                            cursor_path=SETTLEMENT_CURSOR,
                            strategy_ids=strategy_ids,
                        )
                    )
                except Exception as error:  # noqa: BLE001
                    message = f"{type(error).__name__}: {str(error)[:160]}"
                    settlements.append({"error": message})
                    step_errors.append({"poll": index, "step": "settlement", "error": message})
                if best:
                    from nfr.paper_best import settle_from_kalshi_equivalent

                    try:
                        settlements.append(
                            {
                                "strategy_id": BEST_STRATEGY_ID,
                                "venues": ["novig", "prophetx"],
                                **await settle_from_kalshi_equivalent(
                                    client,
                                    budget=budget,
                                    database_url=database_url,
                                    now=scored_at,
                                ),
                            }
                        )
                    except Exception as error:  # noqa: BLE001
                        message = f"{type(error).__name__}: {str(error)[:160]}"
                        settlements.append({"venues": ["novig", "prophetx"], "error": message})
                        step_errors.append(
                            {"poll": index, "step": "venue_settlement", "error": message}
                        )
                # Closing ladders and trade closes (nfr.trade_close): this cycle's quotes
                # only, no extra request. Its own failure boundary.
                try:
                    closes.append(
                        await asyncio.to_thread(
                            record_closes,
                            quotes + push_quotes,
                            scored_at,
                            risk,
                            database_url,
                        )
                    )
                except Exception as error:  # noqa: BLE001
                    message = f"{type(error).__name__}: {str(error)[:160]}"
                    closes.append({"error": message})
                    step_errors.append({"poll": index, "step": "close", "error": message})
            mark("done")
            if kalshi_rescan_at is not None:
                elapsed = time.monotonic() - t0
                if elapsed > kalshi_rescan_at + KALSHI_RESCAN_LATE_SECONDS:
                    rescans.append(
                        {"poll": index, "skipped": f"main pass ended at {elapsed:.1f} s"}
                    )
                else:
                    await asyncio.sleep(max(0.0, kalshi_rescan_at - elapsed))
                    before = budget.counts.get("kalshi_rest", 0)
                    try:
                        await kalshi_pass(True)
                    except Exception as error:  # noqa: BLE001 - the main pass stands
                        message = f"{type(error).__name__}: {str(error)[:160]}"
                        step_errors.append({"poll": index, "step": "rescan", "error": message})
                    rescans.append(
                        {
                            "poll": index,
                            "kalshi_requests": budget.counts.get("kalshi_rest", 0) - before,
                        }
                    )
                    mark("rescan_done")
            if index + 1 < polls:
                await asyncio.sleep(interval)
    # Retain urgency hints for leagues deferred this cycle; replace hints for every
    # league actually scanned so an expired event cannot keep priority indefinitely.
    next_event_by_league = dict(prior_next_events)
    for league in scanned_leagues:
        next_event_by_league.pop(league, None)
    for quote in all_quotes:
        league = quote.market.event.league
        start = quote.market.event.scheduled_start.isoformat()
        current = next_event_by_league.get(league)
        if current is None or start < current:
            next_event_by_league[league] = start
    summary = {
        "retrieved_at": datetime.now(UTC).isoformat(),
        "decision": DECISION,
        "polls": polls,
        "interval_seconds": interval,
        "leagues": configured_leagues,
        "league_priority": configured_leagues,
        "scanned_leagues": scanned_leagues,
        "deferred_leagues": [
            league for league in configured_leagues if league not in scanned_leagues
        ],
        "league_rotation": league_plans,
        "league_request_counts": dict(league_request_counts),
        "next_event_by_league": next_event_by_league,
        "provider_rate_limits": provider_rate_limits,
        "owls_quota_guard": {
            "previous_monthly_remaining": owls_monthly_remaining,
            "reserve": OWLS_MONTHLY_RESERVE,
            "requested_owls_limit": requested_owls_limit,
            "applied_owls_limit": owls_limit,
            "throttled": owls_limit < requested_owls_limit,
        },
        "series": list(dict.fromkeys(requested_series)),
        "supported_series": supported_series,
        "adaptive_series": adaptive_runs,
        "persisted": stored,
        "kalshi_rescans": rescans,
        "paper": paper_entries,
        "maker": maker_cycles,
        **({"venues": venue_runs} if venues else {}),
        **({"best": best_runs} if best else {}),
        "opportunity_sweeps": sweeps,
        "settlements": settlements,
        "trade_closes": closes,
        # Any failed store/paper/settlement step fails the cycle for the runner (bug hunt H2).
        "step_errors": step_errors,
        "cycle_ok": not step_errors,
        "requests_used": budget.counts,
        "request_limits": budget.limits,
        "reference_policy_seconds": str(RESEARCH_POLICY_SECONDS),
        "fair_value_risk": risk.model_dump(mode="json"),
        "errors": errors,
        "retries": retries,
        "discovery_concurrency": KALSHI_DISCOVERY_CONCURRENCY,
        "discovery_spacing_seconds": KALSHI_DISCOVERY_SPACING_SECONDS,
        "discovery_fallback_spacing_seconds": KALSHI_DISCOVERY_FALLBACK_SPACING_SECONDS,
        "discovery_listing_cost_next_cycle": load_listing_cost(
            settings.data_dir / "derived" / KALSHI_LISTING_COST_FILE
        ),
        "phase_seconds": phase_marks,
        "coverage_by_league": coverage_by_league(
            scanned_leagues,
            all_quotes,
            all_rows,
            {
                "decisions": [
                    decision
                    for paper_run in paper_entries
                    for decision in paper_run.get("decisions", [])
                ]
            },
            errors,
            polls,
            provider_events=provider_events,
            provider_failures=provider_failures,
            requested_series=list(dict.fromkeys(requested_series)),
            deferred_by_league=deferred_series_by_league,
        ),
        "coverage_policy": {
            "full_game_only": True,
            "pregame_only": True,
            "provider_discovery_window": (
                "one provider realtime slate per league per cycle; the SDK route has no "
                "date or cursor parameter"
            ),
            "venue_pagination": (
                f"up to {KALSHI_MAX_PAGES_PER_SERIES} 1000-market pages per selected series "
                "while reads remain for the other series and settlement; a cut-short listing "
                "is reported in errors"
            ),
            "integer_and_quarter_lines": "unsupported (push/split lifecycle)",
            "soccer_three_way": "unsupported (draw payout not modeled)",
            "exceptional_settlement": "tracked as unresolved, never inferred",
            "budget_allocation": (
                "one Owls request per rotated league, capped by --owls-limit; events within "
                f"{UPCOMING_PRIORITY_SECONDS // 3600}h are prioritized"
            ),
            "kalshi_allocation": (
                "market families present in fresh pregame quotes; up to rest_limit minus "
                f"{ADAPTIVE_SETTLEMENT_RESERVE} settlement reads, rotated across cycles"
            ),
        },
        **summarize(all_rows),
    }
    write_atomic(OUT, dumps(summary) + "\n")
    try:
        merge_owls_feed(OWLS_FEED, owls_feed)
    except OSError:
        pass  # monitoring only; never fail the research cycle over it
    remaining = monthly_remaining_of(provider_rate_limits)
    if remaining is not None:
        write_atomic(
            OWLS_QUOTA,
            json.dumps({"remaining": remaining, "observed_at": summary["retrieved_at"]}) + "\n",
        )
    return summary


def wait_for_go() -> bool:
    """Pre-started by the runner (``nfr.runner.WORKER_GO_ENV``): load what a cycle imports
    lazily, then wait for "go" on stdin. Nothing before "go" makes a request. Returns False
    (exit quietly) if the runner closes stdin instead, e.g. when it stops."""

    import importlib

    for module in (
        "nfr.paper_best",
        "nfr.paper_demo",
        "nfr.paper_maker",
        "nfr.persistence",
        "nfr.services.record",
        "nfr.trade_close",
        "nfr.venues.fees",
        "nfr.venues.novig",
        "nfr.venues.prophetx",
        "research.venue_census",
    ):
        importlib.import_module(module)
    return sys.stdin.readline().strip() == "go"


def main(argv=None):
    from nfr.runner import WORKER_GO_ENV

    if os.environ.get(WORKER_GO_ENV) == "1" and not wait_for_go():
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--polls", type=int, default=1)
    parser.add_argument(
        "--kalshi-rescan-at",
        type=float,
        default=None,
        help="seconds into each poll to re-read Kalshi against the same Pinnacle quotes",
    )
    parser.add_argument("--interval", type=float, default=60.0)
    parser.add_argument("--league", action="append", default=[])
    parser.add_argument("--owls-limit", type=int, default=DEFAULT_OWLS_LIMIT)
    parser.add_argument("--rest-limit", type=int, default=DEFAULT_REST_LIMIT)
    parser.add_argument("--max-minutes", type=float, default=None)
    parser.add_argument(
        "--no-persist",
        action="store_true",
        help="artifact-only run: do not hand the finished rows to the durable store",
    )
    parser.add_argument(
        "--paper",
        action="store_true",
        help="after persistence, apply ssd-paper-ev and poll open paper settlements",
    )
    parser.add_argument(
        "--venues",
        default="",
        help="paper-only venues priced against the same Pinnacle quotes: novig, prophetx",
    )
    parser.add_argument("--novig-limit", type=int, default=0, help="Novig reads per cycle")
    parser.add_argument(
        "--best",
        action="store_true",
        help="run the $1 best-venue paper strategy ssd-paper-ev-best (needs --paper)",
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="override DATABASE_URL for this run (scratch store during verification)",
    )
    args = parser.parse_args(argv)
    unknown = {v for v in args.venues.split(",") if v} - {"novig", "prophetx"}
    if unknown:
        parser.error(f"unknown venue(s) {sorted(unknown)}; paper venues are novig, prophetx")
    if args.best and not args.paper:
        parser.error("--best runs inside the paper step; add --paper")
    if args.paper and args.no_persist:
        parser.error("--paper requires durable persistence; do not combine it with --no-persist")
    leagues = tuple(args.league) or DEFAULT_LEAGUES
    summary = asyncio.run(
        run(
            polls=args.polls,
            interval=args.interval,
            leagues=leagues,
            owls_limit=args.owls_limit,
            rest_limit=args.rest_limit,
            max_minutes=args.max_minutes,
            persist=not args.no_persist,
            paper=args.paper,
            database_url=args.database_url,
            venues=tuple(v for v in args.venues.split(",") if v),
            novig_limit=args.novig_limit,
            best=args.best,
            kalshi_rescan_at=args.kalshi_rescan_at,
        )
    )
    print(
        json.dumps(
            {
                **summary["overall"],
                "cycle_ok": summary["cycle_ok"],
                "step_errors": summary["step_errors"],
                "requests_used": summary["requests_used"],
                "request_limits": summary["request_limits"],
            },
            indent=2,
            default=str,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
