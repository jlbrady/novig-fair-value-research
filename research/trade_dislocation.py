"""Measure dislocations at Kalshi trade prices against fresh recorded fair values.

Public trade prints are free, so this uses them as an executable-price proxy: a taker
buy at the ask means the ask was that price at that instant. Only prints whose taker
side matches the contract side under test are used, and only when the recorded
reference was inside the provider freshness policy at that moment. Receipt-timed rows
supply the fair value as-of each print; nothing is backfilled.
"""

import json
from bisect import bisect_right
from decimal import Decimal
from pathlib import Path

from nfr.domain import utc
from nfr.storage import dumps

STALE = "STALE_OR_INVALID_REFERENCE_TIMING"


def load_rows(path):
    with Path(path).open() as source:
        return [json.loads(line) for line in source]


def prepare(rows, ticker, side):
    """Receipt-timed rows for one contract side, with the freshness flag resolved."""
    selected = [
        row
        for row in rows
        if row["kalshi_market_ticker"] == ticker and row["kalshi_contract_side"] == side
    ]
    selected.sort(key=lambda row: row["timestamp"])
    return selected


def reference_price_age(row, stamp):
    """Age of the provider price clock (last price change), not the refresh clock."""
    quotes = row["fair_value"].get("quotes") or []
    if not quotes:
        return None
    source = quotes[0].get("source_timestamp")
    return None if source is None else (stamp - utc(source)).total_seconds()


def asof_fair(rows, times, stamp, max_price_age_seconds=120.0):
    index = bisect_right(times, stamp) - 1
    if index < 0:
        return None
    row = rows[index]
    if not row["fair_value"]["valid"] or STALE in (row.get("research_reasons") or []):
        return None
    # The 120s policy governs the provider refresh clock; a reference can pass it while
    # its last price change is an hour old. Dislocation scoring must bound the price
    # clock too, or a stale price is compared against a current print.
    price_age = reference_price_age(row, stamp)
    if price_age is None or price_age > max_price_age_seconds:
        return None
    return row


def analyse(
    rows, trades, ticker, fee_thresholds=("0.00875", "0.0175"), max_price_age_seconds=120.0
):
    """Return per-side dislocation stats for prints matched to a fresh reference."""
    results = {}
    for side in ("yes", "no"):
        selected = prepare(rows, ticker, side)
        if not selected:
            continue
        times = [utc(row["timestamp"]) for row in selected]
        observations, dislocations = [], []
        for trade in trades:
            # A print is only usable when the taker traded the side under test.
            if trade.get("taker_side") != side:
                continue
            stamp = utc(trade["created_time"])
            row = asof_fair(selected, times, stamp, max_price_age_seconds)
            if row is None:
                continue
            fair = Decimal(row["fair_value"]["probability"])
            price = (
                Decimal(trade["no_price_dollars"])
                if side == "no"
                else Decimal(1) - Decimal(trade["no_price_dollars"])
            )
            edge = fair - price
            observations.append(edge)
            dislocations.append(
                {
                    "at": trade["created_time"],
                    "fair": str(fair),
                    "trade_price": str(price),
                    "edge": str(edge),
                    "contracts": trade["count_fp"],
                    "reference_age_seconds": (stamp - utc(row["timestamp"])).total_seconds(),
                    "price_age_seconds": reference_price_age(row, stamp),
                }
            )
        positive = [d for d in dislocations if Decimal(d["edge"]) > 0]
        results[side] = {
            "prints_with_fresh_reference": len(dislocations),
            "positive_edge_prints": len(positive),
            "max_edge": str(max((Decimal(d["edge"]) for d in dislocations), default=Decimal(0))),
            "min_edge": str(min((Decimal(d["edge"]) for d in dislocations), default=Decimal(0))),
            "prints_clearing_fee_only": {
                threshold: sum(Decimal(d["edge"]) > Decimal(threshold) for d in dislocations)
                for threshold in fee_thresholds
            },
            "largest_examples": sorted(dislocations, key=lambda d: -Decimal(d["edge"]))[:5],
            "median_edge": str(
                sorted(observations)[len(observations) // 2] if observations else Decimal(0)
            ),
        }
    return results


def main(ticker, trades_path, rows_path="data/derived/longer_window_opportunities.jsonl"):
    rows = load_rows(rows_path)
    trades = load_rows(trades_path)
    result = {
        "ticker": ticker,
        "trades": len(trades),
        # Strict: the provider price clock must also be inside the 120s policy.
        "sides": analyse(rows, trades, ticker, max_price_age_seconds=120.0),
        # Diagnostic: refresh-fresh references regardless of price age. Reported so the
        # cost of a 57-minute-old price cannot be hidden, never as an edge claim.
        "price_stale_included": analyse(rows, trades, ticker, max_price_age_seconds=86400.0),
        "caveat": (
            "trade price is an executed price, not a resting ask; only taker-side prints "
            "are used; 'sides' additionally requires the provider price clock inside 120s, "
            "while 'price_stale_included' shows what a stale-price comparison would claim"
        ),
    }
    out = Path("data/derived/trade_dislocation.json")
    out.write_text(dumps(result) + "\n")
    print(dumps({k: v for k, v in result.items() if k != "sides"}))
    for side, stats in result["sides"].items():
        print(side, dumps({k: v for k, v in stats.items() if k != "largest_examples"}))
    for side, stats in result["price_stale_included"].items():
        print(
            "price_stale_included",
            side,
            dumps({k: v for k, v in stats.items() if k != "largest_examples"}),
        )


if __name__ == "__main__":
    import sys

    main(sys.argv[1], sys.argv[2])
