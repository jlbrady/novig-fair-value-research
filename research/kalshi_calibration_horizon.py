"""Kalshi calibration at a fixed pre-close horizon, not at last trade.

    .venv/bin/python research/kalshi_calibration_horizon.py [max_markets]

Closing prices are degenerate: nearly every settled market trades to 0.01 or 0.99 as the
result becomes known, so last-price calibration says almost nothing about the informative
0.25-0.75 region. This samples settled markets from the already-saved historical pages and
asks `GET /markets/trades` for each market's most recent print at least one hour before
close, then scores that price against the settled outcome.

Read-only, request-capped, paced (the public endpoint throttles bursty pagination), raw
pages retained for offline rebuild.
"""

import json
import sys
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path

import httpx

from nfr.storage import Store, dumps

API = "https://external-api.kalshi.com/trade-api/v2"
HISTORICAL = Path("data/raw/kalshi_historical_markets.jsonl")
OUT = Path("data/derived/kalshi_calibration_horizon.json")
HORIZON_SECONDS = 3600
REQUEST_BUDGET = 260
RECENT_PRINTS = 5
BUCKETS = ("0.00-0.10", "0.10-0.25", "0.25-0.50", "0.50-0.75", "0.75-0.90", "0.90-1.00")


def bucket_of(price):
    value = float(price)
    if value < 0.10:
        return BUCKETS[0]
    if value < 0.25:
        return BUCKETS[1]
    if value < 0.50:
        return BUCKETS[2]
    if value < 0.75:
        return BUCKETS[3]
    if value < 0.90:
        return BUCKETS[4]
    return BUCKETS[5]


def settled_markets():
    markets, seen = [], set()
    for line in HISTORICAL.read_text().splitlines():
        record = json.loads(line)
        if record.get("route") != "/historical/markets":
            continue
        for market in record["payload"].get("markets", []):
            ticker = market.get("ticker")
            result = (market.get("result") or "").lower()
            if not ticker or ticker in seen or result not in {"yes", "no"}:
                continue
            seen.add(ticker)
            markets.append({"ticker": ticker, "result": result, "close_time": market["close_time"]})
    return markets


def close_epoch(market):
    from datetime import datetime

    stamp = market["close_time"].replace("Z", "+00:00")
    return int(datetime.fromisoformat(stamp).timestamp())


def horizon_price(http, market, store):
    """Most recent trade price at least HORIZON_SECONDS before close."""
    max_ts = close_epoch(market) - HORIZON_SECONDS
    for attempt in range(4):
        response = http.get(
            API + "/markets/trades",
            params={"ticker": market["ticker"], "limit": 1000, "max_ts": max_ts},
            timeout=25,
        )
        if response.status_code != 429:
            break
        time.sleep(2**attempt)
    if response.status_code == 429:
        return None, "throttled"
    if response.status_code != 200:
        return None, f"http {response.status_code}"
    payload = response.json()
    store.append(
        "raw/kalshi_horizon_trades",
        {"ticker": market["ticker"], "max_ts": max_ts, "payload": payload},
    )
    trades = payload.get("trades") or []
    if not trades:
        return None, "no trade before horizon"
    # A single print is noisy because prints alternate across the spread, so average the
    # most recent prints at or before the horizon.
    latest = sorted(trades, key=lambda trade: trade["created_time"], reverse=True)[:RECENT_PRINTS]
    try:
        prices = [Decimal(str(trade["no_price_dollars"])) for trade in latest]
        return sum(prices) / len(prices), latest[0]["created_time"]
    except (KeyError, InvalidOperation):
        return None, "unreadable price"


def metrics(rows):
    if not rows:
        return {"markets": 0}
    brier = sum((float(price) - label) ** 2 for price, label in rows) / len(rows)
    table = {}
    for name in BUCKETS:
        subset = [(p, y) for p, y in rows if bucket_of(p) == name]
        if subset:
            table[name] = {
                "markets": len(subset),
                "mean_price": round(sum(float(p) for p, _ in subset) / len(subset), 4),
                "outcome_rate": round(sum(y for _, y in subset) / len(subset), 4),
            }
    return {
        "markets": len(rows),
        "brier": round(brier, 6),
        "base_rate": round(sum(y for _, y in rows) / len(rows), 4),
        "mean_price": round(sum(float(p) for p, _ in rows) / len(rows), 4),
        "buckets": table,
    }


def main(max_markets=60):
    store = Store(Path("data"))
    markets = settled_markets()[:max_markets]
    rows, skipped = [], []
    used = 0
    with httpx.Client(timeout=25) as http:
        for market in markets:
            if used >= REQUEST_BUDGET:
                break
            price, detail = horizon_price(http, market, store)
            used += 1
            time.sleep(1.0)
            if price is None:
                skipped.append({"ticker": market["ticker"], "reason": detail})
                continue
            # Trade prints quote the NO price; score the YES side for consistency.
            rows.append((Decimal(1) - price, 1.0 if market["result"] == "yes" else 0.0))
    result = {
        "source": API + "/markets/trades",
        "horizon_seconds_before_close": HORIZON_SECONDS,
        "request_budget": REQUEST_BUDGET,
        "requests_used": used,
        "candidates": len(markets),
        "scored": len(rows),
        "skipped": skipped[:20],
    } | metrics(rows)
    OUT.write_text(dumps(result) + "\n")
    print(dumps({k: v for k, v in result.items() if k != "skipped"}))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 60)
