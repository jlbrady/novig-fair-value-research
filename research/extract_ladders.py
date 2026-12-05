"""Pinnacle spread and total ladders from saved Owls payloads, for ``fit_line_conversion``.

    nice -n 19 .venv/bin/python research/extract_ladders.py data/derived/ladders.csv

Zero provider requests: it reads ``data/raw/owls_insight*`` only. One snapshot per game and
market every 20 minutes, and every snapshot in the last 90 minutes before the start. Each row
is one two-sided half- or whole-point line of a snapshot: the main line, or an alternate kept
by the same freshness rule as the pricer (``nfr.providers``: an alternate with a ``last_seen``
must be within ``ALT_LINE_MAX_LAG_SECONDS`` of the market; a ladder with no per-line sightings
is kept and marked ``unsighted``). ``p_first`` is the proportional de-vig of HOME (covering the
home-anchored point) or OVER.
"""

import csv
import json
import sys
from datetime import datetime
from pathlib import Path

from nfr.providers import ALT_LINE_MAX_LAG_SECONDS
from nfr.storage import iter_raw_lines

RAW_DIR = Path("data/raw")
# Owls route sport -> our league; soccer and tennis are not converted (nfr.line_conversion).
LEAGUE_OF_SPORT = {
    "nfl": "NFL",
    "nba": "NBA",
    "ncaab": "NCAAB",
    "ncaaf": "NCAAF",
    "nhl": "NHL",
    "mlb": "MLB",
}
COLUMNS = [
    "league", "market", "event", "commence", "seen", "minutes_to_start", "main_point",
    "point", "p_first", "is_main", "sighted", "price_first", "price_second",
]  # fmt: skip


def _ts(value):
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _implied(american):
    odds = float(american)
    if abs(odds) < 100:
        raise ValueError("invalid American odds")
    return 100 / (odds + 100) if odds > 0 else -odds / (-odds + 100)


def _alternates(outcome, reference):
    alternates = outcome.get("alternateLines") or []
    sighted = any(isinstance(alt, dict) and alt.get("last_seen") for alt in alternates)
    points = {}
    for alt in alternates:
        try:
            point = float(alt["point"])
        except (KeyError, TypeError, ValueError):
            continue
        if sighted:
            seen = _ts(alt.get("last_seen"))
            if seen is None or (reference - seen).total_seconds() > ALT_LINE_MAX_LAG_SECONDS:
                continue
        points[point] = (alt.get("price"), "sighted" if sighted else "unsighted")
    return points


def snapshot_rows(league, event, market, kept):
    """CSV rows of one market snapshot, or ``[]``; ``kept`` de-duplicates time buckets."""

    start = _ts(event.get("commence_time"))
    seen = _ts(market.get("last_seen")) or _ts(market.get("last_update"))
    if start is None or seen is None or seen >= start:
        return []
    minutes = (start - seen).total_seconds() / 60
    bucket = int(minutes // 20) if minutes > 90 else round(seen.timestamp())
    key = (event["id"], market["key"], bucket)
    if key in kept:
        return []
    kept.add(key)
    outcomes = market["outcomes"]
    if market["key"] == "totals":
        sides = {o["name"].upper(): o for o in outcomes}
        first, second = sides["OVER"], sides["UNDER"]

        def mirror(point):
            return point
    else:
        first = next(o for o in outcomes if o["name"] == event["home_team"])
        second = next(o for o in outcomes if o["name"] == event["away_team"])

        def mirror(point):
            return -point

    main = float(first["point"])
    ladder = {main: (first["price"], second["price"], "main")}
    seconds = _alternates(second, seen)
    for point, (price, how) in _alternates(first, seen).items():
        if mirror(point) in seconds and point != main:
            ladder[point] = (price, seconds[mirror(point)][0], how)
    rows = []
    for point, (price_first, price_second, how) in sorted(ladder.items()):
        try:
            a, b = _implied(price_first), _implied(price_second)
        except (TypeError, ValueError):
            continue
        rows.append([
            league, market["key"], event["id"], start.isoformat(), seen.isoformat(),
            round(minutes, 1), main, point, round(a / (a + b), 6), int(point == main), how,
            price_first, price_second,
        ])  # fmt: skip
    return rows


def main(argv=None):
    out = Path((argv or sys.argv[1:])[0])
    kept, written = set(), 0
    with out.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(COLUMNS)
        for line in iter_raw_lines(RAW_DIR, "owls_insight"):
            try:
                record = json.loads(line)
                sport = record["metadata"]["route"].split("/")[3]
                league = LEAGUE_OF_SPORT.get(sport)
                payload = json.loads(record["payload"]) if league else None
            except (KeyError, IndexError, TypeError, ValueError):
                continue
            for event in (payload or {}).get("data") or []:
                try:
                    if event.get("isLive") or event.get("status") in {"live", "finished"}:
                        continue
                    for book in event["bookmakers"]:
                        if book["key"] != "pinnacle":
                            continue
                        for market in book["markets"]:
                            if market["key"] not in ("spreads", "totals"):
                                continue
                            if market.get("period", "FULL_GAME") != "FULL_GAME":
                                continue
                            for row in snapshot_rows(league, event, market, kept):
                                writer.writerow(row)
                                written += 1
                except (KeyError, StopIteration, TypeError, ValueError):
                    continue
    print(json.dumps({"rows": written, "out": str(out)}))


if __name__ == "__main__":
    main()
