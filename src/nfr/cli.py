import argparse
import asyncio
import json
import shlex
from pathlib import Path

import httpx

from nfr.config import Settings, load_config
from nfr.kalshi import KalshiClient
from nfr.monitoring import configure_logging
from nfr.owls import OwlsInsight
from nfr.prospective import ProspectiveLedger, summarise
from nfr.providers import OddsAPI
from nfr.replay import replay
from nfr.research_memory import Experiment, ResearchMemory
from nfr.runner import Runner, load_limits
from nfr.sports import PROFILES, profile
from nfr.storage import Store, dumps


def main():
    parser = argparse.ArgumentParser(
        description="Market research and paper trading; real money only via live-executor gates"
    )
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
    rs = sub.add_parser(
        "runner-start",
        help="run bounded research cycles on an interval (restartable, budgeted)",
    )
    rs.add_argument("--cycles", type=int, default=None, help="stop after N cycles")
    rs.add_argument("--interval", type=int, default=60, help="seconds between cycles")
    rs.add_argument("--window-seconds", type=int, default=6 * 3600, help="budget window")
    rs.add_argument(
        "--worker",
        default=None,
        help=(
            "bounded worker command for one cycle, e.g. "
            "'.venv/bin/python research/board_census.py --owls-limit 6 --rest-limit 80 --paper'"
        ),
    )
    rs.add_argument("--cycle-timeout", type=float, default=3600.0)
    rs.add_argument(
        "--prewarm-worker",
        action="store_true",
        help=(
            "start the next cycle's worker as soon as one exits; it waits for 'go' before any "
            "request (only for research.board_census, which implements the wait)"
        ),
    )
    rs.add_argument(
        "--venues",
        default="",
        help="paper-only venues whose request budget line to add, e.g. novig (default none)",
    )
    rs.add_argument(
        "--supervise",
        action="store_true",
        help="wait for the next persistent budget window instead of exiting when exhausted",
    )
    rs.add_argument(
        "--dry-run",
        action="store_true",
        help="mechanics only: separate ledger, no provider calls, no spend",
    )
    sub.add_parser(
        "prospective-status", help="summarise the prospective paper ledger and realized P/L"
    )
    sub.add_parser("memory-status", help="what has been tested, what failed, what is next")
    mr = sub.add_parser("memory-record", help="record experiment results from a JSON file")
    mr.add_argument("--file", type=Path, required=True)
    for name, purpose in (
        ("runner-status", "print runner state, heartbeat and budget"),
        ("runner-stop", "request a clean stop after the current cycle"),
    ):
        control = sub.add_parser(name, help=purpose)
        control.add_argument(
            "--dry-run", action="store_true", help="control the mechanics-only ledger"
        )
    lx = sub.add_parser(
        "live-executor",
        help="real-money executor: mirrors paper signals when every gate is open "
        "(docs/LIVE_TRADING.md)",
    )
    lx.add_argument("--interval", type=float, default=5.0)
    sub.add_parser("live-status", help="arm switch, executor heartbeat and today's exposure")
    ld = sub.add_parser("live-disarm", help="turn real-money trading OFF now (kill switch)")
    ld.add_argument("--reason", default="disarmed from the server CLI")
    args = parser.parse_args()
    configure_logging()
    if args.command in {"live-executor", "live-status", "live-disarm"}:
        live_command(args)
        return
    if args.command == "prospective-status":
        settings = Settings()
        print(dumps(summarise(ProspectiveLedger(settings.data_dir / "prospective"))))
        return
    if args.command == "memory-status":
        print(dumps(ResearchMemory().summary()))
        return
    if args.command == "memory-record":
        payload = json.loads(args.file.read_text(encoding="utf-8"))
        records = payload if isinstance(payload, list) else [payload]
        memory = ResearchMemory()
        for record in records:
            memory.record(Experiment(**record))
        print(dumps({"recorded": len(records), "summary": memory.summary()["by_status"]}))
        return
    if args.command in {"runner-status", "runner-stop"}:
        settings = Settings()
        control = Runner(settings.data_dir, dry_run=args.dry_run)
        if args.command == "runner-status":
            print(dumps(control.status()))
        else:
            print(dumps(control.request_stop()))
        return
    elif args.command == "runner-start":
        settings = Settings()
        venues = tuple(v for v in (args.venues or "").split(",") if v)
        limits = load_limits(Path("config") / "runner.yaml", venues)
        if args.dry_run:
            runner = Runner(
                settings.data_dir,
                limits=limits,
                interval_seconds=args.interval,
                window_seconds=args.window_seconds,
                max_cycles=args.cycles,
                supervise=args.supervise,
                dry_run=True,
            )
            runner.cycle = runner.offline_cycle
        else:
            if not args.worker:
                parser.error("--worker is required unless --dry-run is set")
            runner = Runner(
                settings.data_dir,
                limits=limits,
                interval_seconds=args.interval,
                window_seconds=args.window_seconds,
                max_cycles=args.cycles,
                supervise=args.supervise,
            )
            runner.cycle = runner.worker_cycle(
                shlex.split(args.worker),
                cwd=Path.cwd(),
                timeout=args.cycle_timeout,
                prewarm=args.prewarm_worker,
            )
        print(dumps(runner.run()))
        return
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


def live_command(args):
    from datetime import UTC, datetime

    from nfr.live import control
    from nfr.live.executor import risk_snapshot, serve
    from nfr.persistence import db

    if args.command == "live-executor":
        db.init_db()
        asyncio.run(serve(args.interval))
        return
    with db.session_scope() as session:
        if args.command == "live-disarm":
            state = control.disarm(session, actor="cli", reason=args.reason)
        else:
            state = control.read_control(session)
        now = datetime.now(UTC)
        snapshot = risk_snapshot(session, now)
        heartbeat = control.read_heartbeat(session)
        print(
            dumps(
                {
                    "control": state.as_dict(),
                    "open_positions": snapshot.open_positions,
                    "realized_pnl_today": str(snapshot.realized_pnl_today),
                    "executor": heartbeat,
                    "executor_age_seconds": control.heartbeat_age_seconds(heartbeat, now),
                }
            )
        )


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
