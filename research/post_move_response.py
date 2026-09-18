"""Did Kalshi trade toward a measured sharp-strike move? Public trades, bounded.

    .venv/bin/python research/post_move_response.py TICKER1 [TICKER2 ...]

Read-only and unauthenticated (``GET /markets/trades``). The request cap is enforced in
code; the cursor is never followed past it. Realised prints are not fills available to us
and are not book state: this measures whether a venue repriced, not what we could trade.
"""

import sys
from collections import Counter
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import httpx

from nfr.storage import dumps

BASE = "https://external-api.kalshi.com/trade-api/v2"
PAGE_LIMIT = 1000
MAX_PAGES_PER_TICKER = 4
REQUEST_CAP = 12


def fetch(http, ticker, budget):
    trades, cursor = [], None
    for _ in range(MAX_PAGES_PER_TICKER):
        if budget["used"] >= budget["cap"]:
            budget["exhausted"] = True
            break
        params = {"ticker": ticker, "limit": PAGE_LIMIT}
        if cursor:
            params["cursor"] = cursor
        response = http.get(BASE + "/markets/trades", params=params)
        budget["used"] += 1
        response.raise_for_status()
        payload = response.json()
        trades.extend(payload.get("trades", []))
        cursor = payload.get("cursor")
        if not cursor:
            break
    return trades


def bucket(trades, minutes):
    """Minute-bucketed realised prints: count, contracts, and the traded price band."""
    buckets = {}
    for trade in trades:
        created = datetime.fromisoformat(trade["created_time"])
        key = created.replace(
            minute=created.minute - created.minute % minutes, second=0, microsecond=0
        )
        bucket = buckets.setdefault(key, {"trades": 0, "contracts": Decimal(0), "no_prices": []})
        bucket["trades"] += 1
        bucket["contracts"] += Decimal(trade["count_fp"])
        bucket["no_prices"].append(Decimal(trade["no_price_dollars"]))
    return {
        key.isoformat(): {
            "trades": value["trades"],
            "contracts": str(value["contracts"]),
            "median_no": str(sorted(value["no_prices"])[len(value["no_prices"]) // 2]),
            "min_no": str(min(value["no_prices"])),
            "max_no": str(max(value["no_prices"])),
        }
        for key, value in sorted(buckets.items())
    }


def main(tickers, minutes=1, output=Path("data/derived/post_move_response.json")):
    budget = {"used": 0, "cap": REQUEST_CAP, "exhausted": False}
    result = {"request_cap": REQUEST_CAP, "bucket_minutes": minutes}
    ledger = output.with_name(output.stem + "_trades.jsonl")
    with httpx.Client(timeout=20) as http:
        for ticker in tickers:
            trades = fetch(http, ticker, budget)
            with ledger.open("a") as handle:
                handle.write("".join(dumps(trade) + "\n" for trade in trades))
            created = sorted(t["created_time"] for t in trades)
            result[ticker] = {
                "trades": len(trades),
                "first": created[0] if created else None,
                "last": created[-1] if created else None,
                "taker_sides": dict(Counter(t["taker_side"] for t in trades)),
                "buckets": bucket(trades, minutes),
            }
    result["requests_used"] = budget["used"]
    result["request_cap_exhausted"] = budget["exhausted"]
    output.write_text(dumps(result) + "\n")
    print(f"requests_used={budget['used']} cap_exhausted={budget['exhausted']}")
    for ticker in tickers:
        entry = result[ticker]
        print(f"{ticker}: trades={entry['trades']} first={entry['first']} last={entry['last']}")
        for key, value in entry["buckets"].items():
            print(
                f"  {key} trades={value['trades']:>5} contracts={value['contracts']:>10} "
                f"median_no={value['median_no']} band={value['min_no']}..{value['max_no']}"
            )


if __name__ == "__main__":
    main(sys.argv[1:] or ["KXNFLSPREAD-26SEP17DETBUF-BUF6"])
