"""Offline source-freshness evidence from saved Owls quotes. No external requests.

Separates three clocks that the earlier probes conflated:

* ``source_timestamp`` — provider market last-update (price-change) time.
* ``observed_refresh_timestamp`` — event re-observation time retained per quote.
* ``received_timestamp`` — our local receipt time.

Observed intervals are upper bounds limited by polling cadence; they cannot prove
the upstream update period.
"""

import json
from collections import Counter, defaultdict
from datetime import timedelta
from itertools import pairwise
from pathlib import Path

from nfr.domain import utc
from nfr.storage import dumps

SESSION_GAP = timedelta(minutes=5)


def load_quotes(root):
    quotes = []
    with (root / "normalized/quotes.jsonl").open() as source:
        for line in source:
            quote = json.loads(line)
            if quote["provider"] == "owls_insight":
                quotes.append(quote)
    return quotes


def sessions(quotes):
    """Split saved quotes into polling sessions so gaps are not read as cadence."""
    stamps = sorted({utc(q["received_timestamp"]) for q in quotes})
    grouped, start = [], stamps[0]
    for previous, current in pairwise(stamps):
        if current - previous > SESSION_GAP:
            grouped.append((start, previous))
            start = current
    grouped.append((start, stamps[-1]))
    return grouped


def market_key(quote):
    market = quote["market"]
    event = market["event"]
    return (
        event["league"],
        event["home_team"],
        event["away_team"],
        event["scheduled_start"],
        market["market_type"],
        market["strike"],
    )


def key_label(key):
    return "|".join(str(part) for part in key if part is not None)


def analyse_session(quotes, start, end):
    rows = [q for q in quotes if start <= utc(q["received_timestamp"]) <= end]
    batches = defaultdict(list)
    for quote in rows:
        batches[(market_key(quote), quote["raw_payload_id"])].append(quote)
    markets = defaultdict(list)
    for (key, _), group in batches.items():
        markets[key].append(
            {
                "received_at": utc(group[0]["received_timestamp"]),
                "prices": tuple(sorted((q["side"], q["raw_odds"]) for q in group)),
                "refresh": {q.get("observed_refresh_timestamp") for q in group},
                "bases": {q.get("freshness_basis") for q in group},
            }
        )
    detail = {}
    for key, observations in markets.items():
        observations.sort(key=lambda item: item["received_at"])
        refreshing_age, refreshing_received = None, None
        previous_price, previous_received = None, None
        intervals, price_intervals = [], []
        for observation in observations:
            refresh = observation["refresh"]
            if len(refresh) == 1 and None not in refresh:
                stamp = utc(next(iter(refresh)))
                if refreshing_age is not None and stamp > refreshing_age:
                    # Polling cadence bounds this interval from above, not the upstream period.
                    intervals.append(
                        (observation["received_at"] - refreshing_received).total_seconds()
                    )
                if refreshing_age is None or stamp > refreshing_age:
                    refreshing_age = stamp
                refreshing_received = observation["received_at"]
            if previous_price is not None and observation["prices"] != previous_price:
                price_intervals.append(
                    (observation["received_at"] - previous_received).total_seconds()
                )
            previous_price, previous_received = observation["prices"], observation["received_at"]
        ages = [
            (observation["received_at"] - utc(next(iter(observation["refresh"])))).total_seconds()
            for observation in observations
            if len(observation["refresh"]) == 1 and None not in observation["refresh"]
        ]
        detail[key_label(key)] = {
            "league": key[0],
            "market": "/".join(str(x) for x in key[1:] if x is not None),
            "snapshots": len(observations),
            "observations_with_event_refresh": sum(
                len(o["refresh"]) == 1 and None not in o["refresh"] for o in observations
            ),
            "refresh_advances": len(intervals),
            "refresh_advance_intervals_seconds": intervals,
            "price_changes": len(price_intervals),
            "price_change_intervals_seconds": price_intervals,
            "refresh_age_seconds": sorted(ages),
            "min_refresh_age_seconds": min(ages) if ages else None,
            "max_refresh_age_seconds": max(ages) if ages else None,
            "ever_within_120s": any(age <= 120 for age in ages),
        }
    return {
        "started_at": start.isoformat(),
        "ended_at": end.isoformat(),
        "payloads": len({q["raw_payload_id"] for q in rows}),
        "quotes": len(rows),
        "markets": len(detail),
        "markets_with_refresh_advance": sum(bool(v["refresh_advances"]) for v in detail.values()),
        "markets_with_price_change": sum(bool(v["price_changes"]) for v in detail.values()),
        "markets_ever_within_120s": sum(v["ever_within_120s"] for v in detail.values()),
        "detail": detail,
    }


def main():
    root = Path("data")
    quotes = load_quotes(root)
    result = {
        "source": "owls_insight",
        "interpretation": (
            "observed polling transitions only; intervals are upper bounds set by poll cadence, "
            "not upstream update periods"
        ),
        "sessions": [analyse_session(quotes, start, end) for start, end in sessions(quotes)],
    }
    result["totals"] = {
        "sessions": len(result["sessions"]),
        "markets_with_refresh_advance": sum(
            s["markets_with_refresh_advance"] for s in result["sessions"]
        ),
        "markets_with_price_change": sum(
            s["markets_with_price_change"] for s in result["sessions"]
        ),
        "markets_ever_within_120s": sum(s["markets_ever_within_120s"] for s in result["sessions"]),
    }
    by_league = defaultdict(Counter)
    for session in result["sessions"]:
        for value in session["detail"].values():
            counts = by_league[value["league"]]
            counts["market_sessions"] += 1
            counts["market_sessions_with_refresh_advance"] += value["refresh_advances"] > 0
            counts["markets_with_price_change"] += value["price_changes"] > 0
            counts["markets_ever_within_120s"] += value["ever_within_120s"]
    result["by_league"] = {k: dict(v) for k, v in sorted(by_league.items())}
    (root / "derived/source_refresh_intervals.json").write_text(dumps(result) + "\n")
    print(dumps({k: v for k, v in result.items() if k not in {"sessions"}}))
    for session in result["sessions"]:
        print(dumps({k: v for k, v in session.items() if k != "detail"}))


if __name__ == "__main__":
    main()
