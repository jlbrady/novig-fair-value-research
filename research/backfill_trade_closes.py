"""Score the close of paper trades made before ``nfr.trade_close`` ran, from saved payloads.

    nice -n 19 python research/backfill_trade_closes.py            # dry run: prints counts
    nice -n 19 python research/backfill_trade_closes.py --write    # stores TradeCloseRow
    ... --rescore-none --write    # also re-score every stored "none" (after a method change)

Zero provider requests. Every saved Owls read of a league with an unscored trade, inside a
window that matters (the hour before a start, or the half hour before an entry), is replayed
through the production normaliser (``nfr.providers.normalize``) and ladder builder
(``nfr.trade_close.ladder_snapshots``), so a backfilled close is exactly what the runner would
have stored: the last ladder read before the start, and the main line at the last read before
the entry. Rows are written with ``source = "backfill"``.

A runner row that only says the game had no stored ladder (``NO_LADDER``, i.e. it started
before the runner kept ladders) is a placeholder, not a result: it is replaced when the saved
payloads hold that game's ladder. ``--rescore-none`` treats every stored ``none`` (any reason,
any source) the same way, after the method learns to close more trades (2026-12-05: whole-number
main lines as conversion anchors). A stored ``exact`` or ``converted`` close is never changed.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from sqlalchemy import delete, select

from nfr.config import Risk, Settings
from nfr.persistence import db
from nfr.persistence.identity import event_identity_key, public_id
from nfr.persistence.models import DemoTradeRow, EventRow, MarketRow, TradeCloseRow
from nfr.providers import normalize
from nfr.sports import PROFILES, profile
from nfr.storage import iter_raw_lines
from nfr.trade_close import LADDER_WINDOW, NO_LADDER, ladder_snapshots, record_trade_closes

# The entry main line is the last read at most this long before the entry.
ENTRY_LOOKBACK = timedelta(minutes=30)


def pending_trades(session, now, *, rescore_none=False):
    """(trade, event, market) without a close (or with a replaceable ``none``), started."""

    replaceable = (
        TradeCloseRow.method == "none"
        if rescore_none
        else (
            (TradeCloseRow.method == "none")
            & (TradeCloseRow.reason == NO_LADDER)
            & (TradeCloseRow.source == "runner")
        )
    )
    placeholder = {
        row.demo_trade_id for row in session.scalars(select(TradeCloseRow).where(replaceable))
    }
    scored = set(session.scalars(select(TradeCloseRow.demo_trade_id))) - placeholder
    rows = session.execute(
        select(DemoTradeRow, EventRow, MarketRow)
        .join(EventRow, EventRow.event_id == DemoTradeRow.event_id)
        .join(MarketRow, MarketRow.market_id == DemoTradeRow.market_id)
        .where(EventRow.scheduled_start <= now, DemoTradeRow.data_environment == "live")
    ).all()
    return [row for row in rows if row[0].demo_trade_id not in scored], placeholder


def replay(raw_dir, wanted, risk):
    """Ladders and main-line history of the wanted games from the saved Owls reads.

    ``wanted`` maps league -> {(home, away): [(start, [entry instants])]}.
    """

    configs = {league: profile(league) for league in wanted if league in PROFILES}
    by_route = {
        (config.owls_sport, config.owls_league or config.exact_provider_league or league): league
        for league, config in configs.items()
    }
    closes: dict[str, tuple[datetime, dict]] = {}
    mains: dict[str, list[tuple[datetime, object]]] = defaultdict(list)
    reads = 0
    for line in iter_raw_lines(raw_dir, "owls_insight"):
        try:
            record = json.loads(line)
            metadata = record.get("metadata") or {}
            sport = str(metadata.get("route", "")).split("/")[3]
            league = by_route.get((sport, metadata.get("league")))
            received = datetime.fromisoformat(str(record["received_timestamp"]))
        except (IndexError, KeyError, TypeError, ValueError):
            continue
        if league is None or received.tzinfo is None:
            continue
        games = wanted[league]
        relevant = {
            teams
            for teams, windows in games.items()
            for start, entries in windows
            if start - LADDER_WINDOW <= received < start
            or any(entry - ENTRY_LOOKBACK <= received <= entry for entry in entries)
        }
        if not relevant:
            continue
        try:
            payload = json.loads(record["payload"])
        except (KeyError, TypeError, ValueError):
            continue
        data = [
            event
            for event in payload.get("data") or []
            if (event.get("home_team"), event.get("away_team")) in relevant
        ]
        if not data:
            continue
        push_quotes: list = []
        quotes, _ = normalize(
            data,
            received,
            received,
            record.get("id") or "backfill",
            configs[league],
            provider="owls_insight",
            odds_format="american",
            metadata=payload.get("meta") or {},
            push_lines=push_quotes,
        )
        reads += 1
        for snapshot in ladder_snapshots(quotes + push_quotes, received, risk):
            event = snapshot["event"]
            event_id = public_id(
                event_identity_key(
                    event.sport,
                    event.league,
                    event.scheduled_start,
                    event.home_team,
                    event.away_team,
                )
            )
            key = f"{event_id}:{snapshot['market_type']}"
            mains[key].append((received, snapshot["main_strike"]))
            if event.scheduled_start - LADDER_WINDOW <= received < event.scheduled_start:
                previous = closes.get(key)
                if previous is None or previous[0] < received:
                    closes[key] = (received, snapshot)
    ladders = {
        key: SimpleNamespace(
            observed_at=received,
            main_strike=snapshot["main_strike"],
            game_total=snapshot["game_total"],
            lines=snapshot["lines"],
        )
        for key, (received, snapshot) in closes.items()
    }
    return ladders, mains, reads


def entry_main_line(history, entered):
    before = [(at, line) for at, line in history if entered - ENTRY_LOOKBACK <= at <= entered]
    return max(before, key=lambda item: item[0])[1] if before else None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="store the closes (default: dry run)")
    parser.add_argument(
        "--rescore-none", action="store_true", help='re-score every stored "none" close'
    )
    args = parser.parse_args(argv)
    now = datetime.now(UTC)
    raw_dir = Settings().data_dir / "raw"
    with db.session_scope(read_only=True) as session:
        pending, placeholders = pending_trades(session, now, rescore_none=args.rescore_none)
        wanted: dict[str, dict] = defaultdict(lambda: defaultdict(list))
        trade_keys = []
        for trade, event, market in pending:
            entered = trade.entry_observed_at or trade.opened_at
            wanted[event.league][(event.home_participant, event.away_participant)].append(
                (event.scheduled_start, [entered])
            )
            trade_keys.append(
                (trade.demo_trade_id, f"{event.event_id}:{market.market_type}", entered)
            )
    ladders, mains, reads = replay(raw_dir, wanted, Risk())
    entry_lines = {
        trade_id: entry_main_line(mains.get(key, []), entered)
        for trade_id, key, entered in trade_keys
    }
    summary = {
        "pending_trades": len(pending),
        "placeholders_replaced": len(placeholders & {t for t, _, _ in trade_keys}),
        "raw_reads_replayed": reads,
        "closing_ladders_found": sum(1 for _, key, _ in trade_keys if key in ladders),
    }
    with db.session_scope() as session:
        # Also in a dry run (rolled back below), so its counts are what --write would store.
        session.execute(delete(TradeCloseRow).where(TradeCloseRow.demo_trade_id.in_(placeholders)))
        counts = record_trade_closes(
            session,
            now,
            horizon=None,
            ladders=ladders,
            entry_main_lines=entry_lines,
            source="backfill",
            limit=100_000,
        )
        if not args.write:
            session.rollback()
    print(json.dumps({**summary, "scored": counts, "written": bool(args.write)}, indent=1))


if __name__ == "__main__":
    main()
