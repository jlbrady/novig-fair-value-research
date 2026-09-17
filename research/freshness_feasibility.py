"""Two-clock freshness audit and source-move base rates from saved Owls quotes.

Zero external requests. Reproduces the reconnaissance behind docs/NEXT_CYCLE_PROMPT.md:

* how often the 120s observation-clock gate passes while the price-change clock is old;
* how often de-vigged fair value moves by >=0.5c / >=1c / >=2c per observed market-hour.

Observed move rates are undercounts: polling cannot see moves that occur and revert
inside a poll interval, and no event was sampled in the final minutes before start.
"""

import json
from collections import Counter, defaultdict
from decimal import Decimal
from itertools import pairwise
from pathlib import Path

from nfr.domain import utc
from nfr.storage import dumps

THRESHOLDS = (Decimal("0.005"), Decimal("0.01"), Decimal("0.02"))


def implied_probability(american):
    price = Decimal(american)
    return 100 / (price + 100) if price > 0 else -price / (-price + 100)


def load(path):
    with path.open() as source:
        return [
            json.loads(line) for line in source if json.loads(line)["provider"] == "owls_insight"
        ]


def two_clock_audit(quotes):
    latest = {}
    for quote in quotes:
        latest[quote["raw_payload_id"]] = quote["received_timestamp"]
    rows = []
    for quote in quotes:
        refresh = quote.get("observed_refresh_timestamp")
        if refresh is None:
            continue
        received = utc(latest[quote["raw_payload_id"]])
        rows.append(
            {
                "league": quote["market"]["event"]["league"],
                "refresh_age": (received - utc(refresh)).total_seconds(),
                "price_age": (received - utc(quote["source_timestamp"])).total_seconds(),
            }
        )
    passing = [row for row in rows if row["refresh_age"] <= 120]
    return {
        "poll_observations": len(rows),
        "refresh_gate_pass": len(passing),
        "price_age_over_120s_while_gated": sum(r["price_age"] > 120 for r in passing),
        "price_age_over_300s_while_gated": sum(r["price_age"] > 300 for r in passing),
        "price_age_over_600s_while_gated": sum(r["price_age"] > 600 for r in passing),
        "price_age_median_seconds": sorted(r["price_age"] for r in rows)[len(rows) // 2],
        "by_league_gated_stale_price": dict(
            Counter(r["league"] for r in passing if r["price_age"] > 300)
        ),
        "interpretation": (
            "refresh clock = provider re-observation; price clock = last price change. "
            "A gated reference can still carry an old price timestamp."
        ),
    }


def fair_value_moves(quotes):
    batches = defaultdict(dict)
    for quote in quotes:
        market = quote["market"]
        event = market["event"]
        key = (
            event["league"],
            event["home_team"],
            event["away_team"],
            event["scheduled_start"],
            market["market_type"],
            market["strike"],
        )
        batches[(key, quote["raw_payload_id"])][quote["side"]] = quote
    series = defaultdict(list)
    for (key, _), sides in batches.items():
        if len(sides) != 2:
            continue
        implied = {side: implied_probability(q["raw_odds"]) for side, q in sides.items()}
        total = sum(implied.values())
        series[key].append(
            (
                max(q["received_timestamp"] for q in sides.values()),
                {side: value / total for side, value in implied.items()},
            )
        )
    moves = Counter()
    market_hours = 0.0
    by_league = defaultdict(lambda: {"market_hours": 0.0, "one_tick_moves": 0})
    pairs = 0
    for key, rows in series.items():
        rows.sort()
        for (before_at, before), (after_at, after) in pairwise(rows):
            elapsed = (utc(after_at) - utc(before_at)).total_seconds()
            if not 0 < elapsed <= 3600:
                continue
            pairs += 1
            market_hours += elapsed / 3600
            by_league[key[0]]["market_hours"] += elapsed / 3600
            for side, probability in before.items():
                move = abs(after[side] - probability)
                for threshold in THRESHOLDS:
                    if move >= threshold:
                        moves[str(threshold)] += 1
                        if threshold == THRESHOLDS[1]:
                            by_league[key[0]]["one_tick_moves"] += 1
    rates = {
        str(threshold): {
            "moves": moves[str(threshold)],
            "per_market_hour": (moves[str(threshold)] / market_hours) if market_hours else None,
        }
        for threshold in THRESHOLDS
    }
    one_tick = rates["0.01"]["per_market_hour"]
    return {
        "poll_pairs": pairs,
        "observed_market_hours": market_hours,
        "rates": rates,
        "by_league": {k: dict(v) for k, v in sorted(by_league.items())},
        "market_hours_for_100_one_tick_moves": (100 / one_tick) if one_tick else None,
        "interpretation": (
            "poll-interval bounded and pregame-only sample; treat as a lower bound on "
            "true move rates and an upper bound on required observation"
        ),
    }


def main():
    quotes = load(Path("data/normalized/quotes.jsonl"))
    result = {
        "source": "owls_insight",
        "two_clock": two_clock_audit(quotes),
        "fair_value_moves": fair_value_moves(quotes),
    }
    (Path("data/derived/freshness_feasibility.json")).write_text(dumps(result) + "\n")
    print(
        dumps(
            result,
        )
    )


if __name__ == "__main__":
    main()
