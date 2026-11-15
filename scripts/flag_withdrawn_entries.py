"""Flag paper trades whose entry was priced from a withdrawn Pinnacle alternate line.

    python scripts/flag_withdrawn_entries.py            # dry run: print every verdict
    python scripts/flag_withdrawn_entries.py --apply    # write demo_trades.entry_audit

Reads every owls_insight segment under --raw-dir (rotated .jsonl.gz files, then the live file).

Until commit 32e91c7 the census priced alternate lines whose own `last_seen` lagged the
market's by hours (lines Pinnacle had withdrawn when its main line moved). This replays each
live spread/total trade against the raw Owls payload received just before its entry and sets
`entry_audit = 'withdrawn_reference_line'` when the reference line had not been seen within
ALT_LINE_MAX_LAG_SECONDS of the market. Only that flag column is written: entry fields,
status and P&L are never changed, so results can be reported with and without these trades.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import text

from nfr.persistence import db
from nfr.providers import ALT_LINE_MAX_LAG_SECONDS
from nfr.storage import iter_raw_lines

FLAG = "withdrawn_reference_line"
# Payloads received this long before an entry are candidates for the one it was priced from.
MATCH_WINDOW = timedelta(seconds=150)
_RECEIVED = re.compile(r'"received_timestamp":\s*"([^"]+)"')


def _ts(value: str) -> datetime:
    return datetime.fromisoformat(value)


def classify(market: dict, market_type: str, strike: Decimal, home: str, away: str) -> str:
    """'main', 'alternate', 'withdrawn' or 'missing' for one Pinnacle spread/total market.

    `strike` is home-anchored for spreads (home -p against away +p), as stored in `markets`.
    """
    outcomes = market["outcomes"]
    if market_type == "SPREAD":
        home_o = next(o for o in outcomes if o["name"] == home)
        away_o = next(o for o in outcomes if o["name"] == away)
        main = Decimal(str(home_o["point"]))
        wanted = [(home_o, strike), (away_o, -strike)]
    else:
        main = Decimal(str(outcomes[0]["point"]))
        wanted = [(o, strike) for o in outcomes]
    if strike == main:
        return "main"
    reference = _ts(market["last_seen"]) if market.get("last_seen") else None
    for outcome, point in wanted:
        alt = next(
            (
                a
                for a in outcome.get("alternateLines") or []
                if Decimal(str(a.get("point"))) == point
            ),
            None,
        )
        if alt is None:
            return "missing"
        if reference is None:
            continue
        seen = alt.get("last_seen")
        if not seen or (reference - _ts(seen)).total_seconds() > ALT_LINE_MAX_LAG_SECONDS:
            return "withdrawn"
    return "alternate"


def _events(raw: dict) -> list[dict]:
    payload = raw["payload"]
    payload = json.loads(payload) if isinstance(payload, str) else payload
    data = payload.get("data", payload) if isinstance(payload, dict) else payload
    if isinstance(data, dict):
        data = [e for v in data.values() if isinstance(v, list) for e in v]
    return data


def audit(raw_dir: Path, database_url: str | None = None, *, apply: bool = False) -> list[dict]:
    engine = db.engine_for(database_url)
    with engine.connect() as connection:
        trades = connection.execute(
            text(
                """select t.demo_trade_id, coalesce(t.entry_observed_at, t.opened_at),
                          m.market_type, m.strike, e.home_participant, e.away_participant,
                          m.venue_ticker, t.strategy_version, t.status
                   from demo_trades t join markets m on m.market_id = t.market_id
                   join events e on e.event_id = t.event_id
                   where t.data_environment = 'live' and m.market_type in ('SPREAD', 'TOTAL')"""
            )
        ).all()
    if not trades:
        return []
    entries = [(_ts(str(t[1])), t) for t in trades]
    earliest = min(at for at, _ in entries) - MATCH_WINDOW
    best: dict[str, tuple[float, str]] = {}
    for line in iter_raw_lines(raw_dir, "owls_insight"):
        found = _RECEIVED.search(line[-200:].decode("utf-8", "ignore"))
        if not found or (received := _ts(found.group(1))) < earliest:
            continue
        near = [t for at, t in entries if timedelta(0) <= at - received <= MATCH_WINDOW]
        body = line.decode("utf-8", "ignore") if near else ""
        near = [t for t in near if t[4] in body]
        if not near:
            continue
        events = _events(json.loads(body))
        for t in near:
            gap = (_ts(str(t[1])) - received).total_seconds()
            if t[0] in best and best[t[0]][0] <= gap:
                continue
            key = "spreads" if t[2] == "SPREAD" else "totals"
            for event in events:
                if event.get("home_team") != t[4] or event.get("away_team") != t[5]:
                    continue
                for book in event.get("bookmakers", []):
                    if book.get("key") != "pinnacle":
                        continue
                    for market in book.get("markets", []):
                        if market.get("key") == key:
                            verdict = classify(market, t[2], Decimal(str(t[3])), t[4], t[5])
                            best[t[0]] = (gap, verdict)
    results = [
        {
            "demo_trade_id": t[0],
            "ticker": t[6],
            "strategy_version": t[7],
            "status": t[8],
            "verdict": best.get(t[0], (None, "no_payload"))[1],
        }
        for _, t in sorted(entries, key=lambda e: e[0])
    ]
    if apply:
        flagged = [r["demo_trade_id"] for r in results if r["verdict"] == "withdrawn"]
        with engine.begin() as connection:
            for trade_id in flagged:
                connection.execute(
                    text("update demo_trades set entry_audit = :flag where demo_trade_id = :id"),
                    {"flag": FLAG, "id": trade_id},
                )
    return results


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write entry_audit flags")
    parser.add_argument(
        "--raw-dir", default="data/raw", type=Path, help="reads owls_insight*.jsonl[.gz]"
    )
    parser.add_argument("--database-url", default=None)
    args = parser.parse_args(argv)
    results = audit(args.raw_dir, args.database_url, apply=args.apply)
    for row in results:
        print(json.dumps(row))
    counts: dict[str, int] = {}
    for row in results:
        counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1
    print(json.dumps({"applied": args.apply, "verdicts": counts}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
