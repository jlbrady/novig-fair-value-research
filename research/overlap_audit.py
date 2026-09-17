"""Bounded discovery diagnostics. Never approves mappings or emits trade candidates."""

import argparse
import asyncio
import json
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from time import monotonic

import httpx

from nfr.config import Settings, load_config
from nfr.domain import Quote
from nfr.kalshi import KalshiClient
from nfr.owls import OwlsInsight
from nfr.storage import Store, dumps

# Explicit diagnostic aliases, not reviewed event identity or executable mapping approval.
ALIASES = {
    "Atlanta Falcons": "Atlanta",
    "Carolina Panthers": "Carolina",
    "Buffalo Bills": "Buffalo",
    "Detroit Lions": "Detroit",
    "Chicago Bears": "Chicago",
    "Minnesota Vikings": "Minnesota",
    "Denver Broncos": "Denver",
    "Jacksonville Jaguars": "Jacksonville",
    "Los Angeles Chargers": "Los Angeles C",
    "Las Vegas Raiders": "Las Vegas",
    "New England Patriots": "New England",
    "Pittsburgh Steelers": "Pittsburgh",
    "San Francisco 49ers": "San Francisco",
    "Miami Dolphins": "Miami",
    "Tennessee Titans": "Tennessee",
    "Philadelphia Eagles": "Philadelphia",
}


async def audit(refresh_source=False):
    settings = Settings()
    providers, risk, _ = load_config()
    store = Store(settings.data_dir)
    started = monotonic()
    summary = {
        "request_budget": {"kalshi_market_pages": 5, "owls_snapshots": int(refresh_source)},
        "elapsed_budget_seconds": 90,
        "kalshi_requests": 0,
        "owls_requests": 0,
        "approved_mappings": 0,
        "errors": [],
    }
    markets, cursor = {}, None
    # Reuse the latest recorded first page and its cursor before making new reads.
    cached = settings.data_dir / "raw/kalshi_rest.jsonl"
    if cached.exists():
        for line in cached.read_text().splitlines():
            record = json.loads(line)
            if record["metadata"].get("route") != "/markets":
                continue
            payload = json.loads(record["payload"])
            page = payload.get("markets", [])
            if page and all(m["event_ticker"].startswith("KXNFLSPREAD-") for m in page):
                markets.update({m["ticker"]: m for m in page})
                cursor = payload.get("cursor")
                summary["cached_page_received_at"] = record["received_timestamp"]
    summary["cached_markets"] = len(markets)
    async with httpx.AsyncClient(timeout=10) as http:
        client = KalshiClient(http, settings, store)
        for _ in range(5):
            if markets and not cursor:
                break
            if monotonic() - started >= 65:
                summary["errors"].append("discovery time budget reached")
                break
            filters = {"series_ticker": "KXNFLSPREAD", "status": "open", "limit": 100}
            if cursor:
                filters["cursor"] = cursor
            summary["kalshi_requests"] += 1
            try:
                payload = await client.markets(**filters)
            except (httpx.HTTPError, RuntimeError, ValueError) as exc:
                summary["errors"].append("Kalshi read failed: " + type(exc).__name__)
                break
            page = payload.get("markets", [])
            markets.update({m["ticker"]: m for m in page})
            next_cursor = payload.get("cursor")
            if next_cursor and next_cursor == cursor:
                summary["errors"].append("repeated cursor")
                break
            cursor = next_cursor
            if not cursor:
                break
    summary["pagination_complete"] = not bool(cursor) and not summary["errors"]
    summary["markets_observed"] = len(markets)
    summary["events_observed"] = len({m["event_ticker"] for m in markets.values()})
    quotes = []
    if refresh_source and monotonic() - started < 75:
        summary["owls_requests"] = 1
        try:
            quotes = await OwlsInsight(
                settings.owls_insight_api_key.get_secret_value(), providers, store
            ).record_once()
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            summary["errors"].append("Owls snapshot failed: " + type(exc).__name__)
    elif not refresh_source:
        quote_path = settings.data_dir / "normalized/quotes.jsonl"
        if quote_path.exists():
            cached_quotes = [
                Quote.model_validate_json(line) for line in quote_path.read_text().splitlines()
            ]
            cached_quotes = [q for q in cached_quotes if q.provider == "owls_insight"]
            if cached_quotes:
                latest = cached_quotes[-1].raw_payload_id
                quotes = [q for q in cached_quotes if q.raw_payload_id == latest]
        summary["source_snapshot_reused"] = True
    now = datetime.now(UTC)
    summary["source_quotes"] = len(quotes)
    ages = [
        Decimal(str((q.received_timestamp - q.source_timestamp).total_seconds()))
        for q in quotes
        if q.source_timestamp
    ]
    summary["source_quote_age_at_receipt_seconds"] = {
        "min": min(ages) if ages else None,
        "max": max(ages) if ages else None,
        "stale_quotes": sum(age > risk.reference_max_age_seconds for age in ages),
        "missing_timestamp_quotes": sum(q.source_timestamp is None for q in quotes),
    }
    proposals, exclusions = [], Counter()
    for q in quotes:
        if q.side != "HOME":
            continue
        event, strike = q.market.event, q.market.strike
        favored = event.home_team if strike < 0 else event.away_team
        opponent = event.away_team if strike < 0 else event.home_team
        alias, other = ALIASES.get(favored), ALIASES.get(opponent)
        if not alias or not other:
            exclusions["UNKNOWN_TEAM_ALIAS"] += 1
            continue
        subtitle = f"{alias} wins by over {abs(strike)} points"
        matches = [
            m
            for m in markets.values()
            if m.get("yes_sub_title") == subtitle
            and m.get("floor_strike") is not None
            and Decimal(str(m["floor_strike"])) == abs(strike)
            and m.get("strike_type") == "greater"
            and any(
                pair in m.get("rules_primary", "")
                for pair in (f"{alias} vs {other}", f"{other} vs {alias}")
            )
        ]
        if not matches:
            exclusions["NO_SAME_TEAM_LINE_RULE_TEXT_PROPOSAL"] += 1
        for m in matches:
            proposals.append(
                {
                    "ticker": m["ticker"],
                    "event_ticker": m["event_ticker"],
                    "canonical_market": q.market,
                    "proposed_yes_side": "HOME" if strike < 0 else "AWAY",
                    "source_quote_age_seconds": (
                        q.received_timestamp - q.source_timestamp
                    ).total_seconds()
                    if q.source_timestamp
                    else None,
                    "approved": False,
                    "reasons": [
                        "DIAGNOSTIC_ALIAS_AND_TEXT_ONLY",
                        "START_TIME_NOT_VERIFIED",
                        "FULL_SETTLEMENT_INCOMPATIBILITY",
                        "UNVERIFIED_FEE",
                        *(
                            ["SOURCE_TIMESTAMP_AGE_EXCEEDS_POLICY"]
                            if q.source_timestamp is None
                            or (q.received_timestamp - q.source_timestamp).total_seconds()
                            > risk.reference_max_age_seconds
                            else []
                        ),
                    ],
                }
            )
    summary.update(
        proposals=proposals,
        source_event_exclusions=dict(exclusions),
        completed_at=now,
        elapsed_seconds=monotonic() - started,
    )
    store.append("derived/overlap_audit", summary)
    target = settings.data_dir / "derived/latest_overlap_audit.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(dumps(summary) + "\n")
    print(dumps(summary))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh-source", action="store_true", help="Allow one new Owls snapshot")
    args = parser.parse_args()
    asyncio.run(asyncio.wait_for(audit(args.refresh_source), timeout=90))
