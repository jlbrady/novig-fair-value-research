import argparse
import asyncio
from pathlib import Path

import httpx

from nfr.config import Settings, load_config
from nfr.kalshi import KalshiClient
from nfr.monitoring import configure_logging
from nfr.owls import OwlsInsight
from nfr.providers import OddsAPI
from nfr.replay import replay
from nfr.sports import PROFILES, profile
from nfr.storage import Store, dumps


def main():
    parser = argparse.ArgumentParser(description="Read-only market research; no trading commands")
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("replay")
    r.add_argument("fixture", type=Path)
    r.add_argument("--data-dir", type=Path, default=Path("data"))
    sub.add_parser("record-odds-once")
    o = sub.add_parser("record-owls-once")
    o.add_argument(
        "--league",
        choices=sorted(PROFILES),
        help="Explicit sport profile for research normalization",
    )
    k = sub.add_parser("record-kalshi-once")
    k.add_argument("--series-ticker", required=True)
    args = parser.parse_args()
    configure_logging()
    if args.command == "replay":
        records = replay(args.fixture, Store(args.data_dir))
        print(
            dumps(
                {
                    "observations": len(records),
                    "candidates": sum(r["decision"] == "TRADE_CANDIDATE" for r in records),
                }
            )
        )
    elif args.command == "record-kalshi-once":
        asyncio.run(record_kalshi(args.series_ticker))
    elif args.command == "record-owls-once":
        asyncio.run(record_owls(args.league))
    else:
        asyncio.run(record_odds())


async def record_odds():
    settings = Settings()
    providers, _, _ = load_config()
    async with httpx.AsyncClient(timeout=10) as http:
        quotes = await OddsAPI(
            http, settings.odds_api_key.get_secret_value(), providers, Store(settings.data_dir)
        ).record_once()
        print(dumps({"normalized_quotes": len(quotes)}))


async def record_owls(league=None):
    settings = Settings()
    providers, _, _ = load_config()
    if league is not None:
        providers = profile(league)
    quotes = await OwlsInsight(
        settings.owls_insight_api_key.get_secret_value(), providers, Store(settings.data_dir)
    ).record_once()
    print(dumps({"provider": "owls_insight", "normalized_quotes": len(quotes)}))


async def record_kalshi(series_ticker):
    settings = Settings()
    async with httpx.AsyncClient(timeout=10) as http:
        client = KalshiClient(http, settings, Store(settings.data_dir))
        series = await client.series(series_ticker)
        markets = await client.markets(series_ticker=series_ticker, status="open", limit=100)
        print(
            dumps(
                {
                    "provider": "kalshi",
                    "markets_on_page": len(markets.get("markets", [])),
                    "cursor": markets.get("cursor"),
                    "fee_type": series["series"].get("fee_type"),
                    "complete": not bool(markets.get("cursor")),
                }
            )
        )
