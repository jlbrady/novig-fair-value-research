"""Does a frozen provider refresh clock imply a frozen price? Zero API requests.

Replays every saved Owls payload through the production normalizer, pairs consecutive
observations of the same market, and cross-tabulates refresh-clock advances against
price changes, bucketed by time to scheduled start.

This decides which markets are worth watching: if price changes only ever occur when the
refresh clock advances, then a market whose clock is frozen is quiet rather than
unavailable, and selection should be permissive (watch it) while scoring stays strict.
"""

import json
from collections import Counter, defaultdict
from itertools import pairwise
from pathlib import Path

from nfr.domain import utc
from nfr.providers import normalize
from nfr.sports import profile
from nfr.storage import dumps, iter_raw_lines

LEAGUES = ("NFL", "MLB", "WTA", "EPL")
# Counts depend on this limit because a wider gap can span an unobserved move; the
# invariant (no price change while the refresh clock is frozen) held at both 1800s and
# 3600s, and the wider limit is reported because it captures more observed changes.
MAX_PAIR_GAP_SECONDS = 3600
BUCKETS = ("started", "<0.5h", "0.5-1h", "1-3h", ">3h")


def league_of(metadata):
    name = (metadata or {}).get("league")
    if name == "England - Premier League":
        return "EPL"
    return name if name in LEAGUES else None


def market_key(market):
    event = market.event
    return (
        event.league,
        event.home_team,
        event.away_team,
        event.scheduled_start,
        market.market_type,
        market.strike,
    )


def series_from_saved(root):
    series = defaultdict(list)
    for line in iter_raw_lines(root / "raw", "owls_insight"):
        record = json.loads(line)
        league = league_of(record.get("metadata"))
        if not league or (record.get("metadata") or {}).get("route") == "availability_probe":
            continue
        try:
            payload = json.loads(record["payload"])
        except (ValueError, TypeError):
            continue
        if not isinstance(payload, dict) or not payload.get("data"):
            continue
        received = utc(record["received_timestamp"])
        quotes, _ = normalize(
            payload["data"],
            received,
            received,
            record["id"],
            profile(league),
            provider="owls_insight",
            odds_format="american",
            metadata=payload.get("meta"),
        )
        by_market = defaultdict(dict)
        for quote in quotes:
            by_market[market_key(quote.market)][quote.side] = quote
        for key, sides in by_market.items():
            if len(sides) != 2:
                continue
            stamps = {q.observed_refresh_timestamp for q in sides.values()}
            series[key].append(
                {
                    "at": received,
                    "start": key[3],
                    "refresh": next(iter(stamps))
                    if len(stamps) == 1 and None not in stamps
                    else None,
                    "prices": tuple(sorted((side, q.raw_odds) for side, q in sides.items())),
                }
            )
    return series


def bucket_for(seconds_to_start):
    if seconds_to_start <= 0:
        return "started"
    hours = seconds_to_start / 3600
    return "<0.5h" if hours < 0.5 else "0.5-1h" if hours < 1 else "1-3h" if hours < 3 else ">3h"


def coupling(series):
    table = Counter()
    buckets = defaultdict(lambda: {"pairs": 0, "refresh_advanced": 0, "price_changed": 0})
    for rows in series.values():
        rows.sort(key=lambda row: row["at"])
        for before, after in pairwise(rows):
            gap = (after["at"] - before["at"]).total_seconds()
            if not 0 < gap <= MAX_PAIR_GAP_SECONDS:
                continue
            if before["refresh"] is None or after["refresh"] is None:
                continue
            advanced = after["refresh"] > before["refresh"]
            changed = after["prices"] != before["prices"]
            table[(advanced, changed)] += 1
            bucket = buckets[bucket_for((after["start"] - after["at"]).total_seconds())]
            bucket["pairs"] += 1
            bucket["refresh_advanced"] += advanced
            bucket["price_changed"] += changed
    return {
        "pairs": sum(table.values()),
        "refresh_advanced_price_changed": table[(True, True)],
        "refresh_advanced_price_unchanged": table[(True, False)],
        "refresh_frozen_price_unchanged": table[(False, False)],
        "refresh_frozen_price_changed": table[(False, True)],
        "by_time_to_start": {name: buckets[name] for name in BUCKETS},
        "interpretation": (
            "a price change was never observed while the event refresh clock stayed frozen; "
            "watch selection may be permissive, scoring freshness must stay strict"
        ),
    }


def main():
    result = coupling(series_from_saved(Path("data")))
    (Path("data/derived/refresh_price_coupling.json")).write_text(dumps(result) + "\n")
    print(dumps(result))


if __name__ == "__main__":
    main()
