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

Every finished row is also handed to the durable store through the service layer
(``nfr.pipeline.persist_scan_rows``, the parent-owned handoff required by Cycle 13 W4), where
it lands as a census observation with ``decision="DIAGNOSTIC_ONLY"`` preserved verbatim. The
store records what was observed; it is not a claim that anything was profitable.
"""

import argparse
import asyncio
import json
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx

from nfr.budget import RequestBudget
from nfr.config import Risk, Settings, Strategy
from nfr.fair_value import estimate
from nfr.kalshi import KalshiClient, fee_per_contract
from nfr.owls import OwlsInsight
from nfr.pipeline import persist_scan_rows
from nfr.sports import profile, proposals
from nfr.storage import Store, dumps

ROWS = Path("data/derived/board_census_rows.jsonl")
OUT = Path("data/derived/board_census.json")
MULTIPLIERS = Path("data/derived/fee_multiplier_table.json")
DEFAULT_LEAGUES = ("NFL", "MLB", "EPL", "WTA", "ATP")
RESEARCH_POLICY_SECONDS = Decimal(120)
DECISION = "DIAGNOSTIC_ONLY"

# Series observed in saved public listings (data/raw/kalshi_rest.jsonl). The sport profiles
# carry one series each, so a census that only used them would silently skip the moneyline and
# full-game total families that the same provider board already quotes.
SERIES_BY_LEAGUE = {
    "NFL": ("KXNFLSPREAD", "KXNFLGAME", "KXNFLTOTAL"),
    "MLB": ("KXMLBGAME", "KXMLBTOTAL"),
    "EPL": ("KXEPLTOTAL",),
    "WTA": ("KXWTAMATCH",),
    "ATP": ("KXATPMATCH",),
    "NBA": ("KXNBAGAME",),
    "NHL": ("KXNHLGAME",),
}
MARKETS_BY_LEAGUE = {
    "NFL": ("h2h", "spreads", "totals"),
    "MLB": ("h2h", "totals"),
    "EPL": ("totals",),
    "WTA": ("h2h",),
    "ATP": ("h2h",),
    "NBA": ("h2h",),
    "NHL": ("h2h",),
}


def census_config(league):
    """Sport profile widened to every market family the census fetches for that league."""
    base = profile(league)
    return base.model_copy(update={"markets": MARKETS_BY_LEAGUE.get(league, base.markets)})


def census_series(leagues):
    return sorted({s for league in leagues for s in SERIES_BY_LEAGUE.get(league, ())})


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


def contract_sides(market_type):
    return ("OVER", "UNDER") if market_type == "TOTAL" else ("HOME", "AWAY")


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
        for side in contract_sides(market.market_type):
            fair = estimate(quotes, side, now, risk)
            ask = executable_ask(kalshi, side, proposal["yes_side"])
            # The shared fair-value path reports one reason string for both "the reference is
            # older than the policy" and "the reference arrived after the scoring instant".
            # Record the discriminating facts here so a reader cannot misread which happened.
            latest_receipt = max((q.received_timestamp for q in quotes), default=None)
            series = series_of(kalshi["ticker"])
            multiplier = multipliers.get(series, Decimal(1))
            priced = strategy.model_copy(update={"fee_multiplier": multiplier})
            fee = fee_per_contract(ask[0], Decimal(1), priced) if ask else None
            allowance = (
                fair.uncertainty
                + strategy.latency_allowance
                + strategy.adverse_selection_allowance
                + strategy.model_risk_allowance
            )
            raw_edge = fair.probability - ask[0] if ask else None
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
                    "fee_per_contract": str(fee) if fee is not None else None,
                    "fee_multiplier": str(multiplier),
                    "allowance": str(allowance) if ask else None,
                    "raw_edge": str(raw_edge) if raw_edge is not None else None,
                    "net_edge": (
                        str(raw_edge - fee - allowance)
                        if raw_edge is not None and fee is not None
                        else None
                    ),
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
        best = max(valid, key=lambda row: Decimal(row["net_edge"]), default=None)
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
    for row in rows:
        groups[f"{row['league']}:{row['market_type']}"].append(row)
    return {
        "overall": block(rows),
        "by_family": {name: block(group) for name, group in sorted(groups.items())},
    }


def append_rows(rows, path=ROWS):
    """Append diagnostic rows; called off the event loop."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with Path(path).open("a") as handle:
        handle.writelines(dumps(row) + "\n" for row in rows)


async def run(
    polls=1,
    interval=60.0,
    leagues=DEFAULT_LEAGUES,
    owls_limit=12,
    rest_limit=24,
    max_minutes=None,
    persist=True,
    database_url=None,
):
    """Poll the board ``polls`` times; every request is reserved before it is made.

    Finished rows are appended to the JSONL provenance artifact *and* handed to the durable
    store through the service layer (``nfr.pipeline.persist_scan_rows``); the quant functions
    themselves never touch the database. ``persist=False`` keeps a run artifact-only.
    """
    settings = Settings()
    store = Store(settings.data_dir)
    risk = Risk(reference_max_age_seconds=RESEARCH_POLICY_SECONDS, book_max_age_seconds=60)
    strategy = Strategy()
    multipliers = load_multipliers()
    series = census_series(leagues)
    seconds = max_minutes * 60 if max_minutes else polls * interval + 120
    budget = RequestBudget({"owls": owls_limit, "kalshi_rest": rest_limit}, seconds)
    all_rows, errors, stored = [], [], []
    async with httpx.AsyncClient(timeout=15) as http:
        client = KalshiClient(http, settings, store)
        for index in range(polls):
            started = datetime.now(UTC)
            quotes = []
            for league in leagues:
                budget.reserve("owls")
                try:
                    quotes += await OwlsInsight(
                        settings.owls_insight_api_key.get_secret_value(),
                        census_config(league),
                        store,
                    ).record_once()
                except (RuntimeError, ValueError) as error:
                    errors.append({"poll": index, "league": league, "error": str(error)[:80]})
            markets = []
            for ticker in series:
                budget.reserve("kalshi_rest")
                try:
                    payload = await client.markets(series_ticker=ticker, status="open", limit=1000)
                except RuntimeError as error:
                    errors.append({"poll": index, "series": ticker, "error": str(error)[:80]})
                    continue
                markets += [m for m in payload.get("markets", []) if m.get("status") == "active"]
            pairs = defaultdict(list)
            for quote in quotes:
                pairs[quote.market.key].append(quote)
            scored_at = datetime.now(UTC)
            rows = dislocation_rows(pairs, markets, scored_at, risk, strategy, multipliers)
            for row in rows:
                row["poll_started_at"] = started.isoformat()
            all_rows += rows
            await asyncio.to_thread(append_rows, rows)
            if persist:
                try:
                    stored.append(
                        await asyncio.to_thread(persist_scan_rows, rows, database_url=database_url)
                    )
                # The store is a second output, not the measurement: any failure at that
                # boundary is recorded in the run artifact so a broken store is visible,
                # and the already-verified census rows are never lost.
                except Exception as error:  # noqa: BLE001
                    stored.append({"error": f"{type(error).__name__}: {str(error)[:160]}"})
            if index + 1 < polls:
                await asyncio.sleep(interval)
    summary = {
        "retrieved_at": datetime.now(UTC).isoformat(),
        "decision": DECISION,
        "polls": polls,
        "interval_seconds": interval,
        "leagues": list(leagues),
        "series": series,
        "persisted": stored,
        "requests_used": budget.counts,
        "request_limits": budget.limits,
        "reference_policy_seconds": str(RESEARCH_POLICY_SECONDS),
        "fair_value_risk": risk.model_dump(mode="json"),
        "errors": errors,
        **summarize(all_rows),
    }
    OUT.write_text(dumps(summary) + "\n")
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--polls", type=int, default=1)
    parser.add_argument("--interval", type=float, default=60.0)
    parser.add_argument("--league", action="append", default=[])
    parser.add_argument("--owls-limit", type=int, default=12)
    parser.add_argument("--rest-limit", type=int, default=24)
    parser.add_argument("--max-minutes", type=float, default=None)
    parser.add_argument(
        "--no-persist",
        action="store_true",
        help="artifact-only run: do not hand the finished rows to the durable store",
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="override DATABASE_URL for this run (scratch store during verification)",
    )
    args = parser.parse_args(argv)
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
            database_url=args.database_url,
        )
    )
    print(
        json.dumps(
            {
                **summary["overall"],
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
