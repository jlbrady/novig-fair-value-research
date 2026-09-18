"""Are Kalshi's own closing prices calibrated? Public historical endpoint, bounded.

    .venv/bin/python research/kalshi_calibration.py
    .venv/bin/python research/kalshi_calibration.py --offline

This is the venue-side baseline the external-signal question needs: if Kalshi's own
closing prices are already calibrated, a sharp-price signal has little room; if a price
region is systematically biased (the classic longshot bias), that region is where a
fair-value comparison could matter, and it can be measured without any external data.

Raw pages are persisted before parsing and ``--offline`` rebuilds the artifact from them.
"""

import json
import sys
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path

import httpx

from nfr.storage import Store, dumps

BASE = "https://external-api.kalshi.com/trade/v2"
API = "https://external-api.kalshi.com/trade-api/v2"
ROUTE = "/historical/markets"
PAGE_LIMIT = 200
PAGES_PER_SERIES = 3
REQUEST_BUDGET = 20
SERIES = ("KXMLBGAME", "KXNFLGAME", "KXNFLSPREAD", "KXWTAMATCH", "KXEPLTOTAL")
OUT = Path("data/derived/kalshi_calibration.json")
RAW = Path("data/raw/kalshi_historical_markets.jsonl")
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


def outcome(market):
    result = (market.get("result") or "").lower()
    return 1.0 if result == "yes" else 0.0 if result == "no" else None


def price_of(market):
    raw = market.get("last_price_dollars")
    if raw in (None, ""):
        return None
    try:
        value = Decimal(str(raw))
    except InvalidOperation:
        return None
    return None if not value.is_finite() else value


def metrics(rows):
    if not rows:
        return {"markets": 0}
    brier = sum((float(price) - label) ** 2 for price, label in rows) / len(rows)
    clipped = [(min(max(float(price), 1e-6), 1 - 1e-6), label) for price, label in rows]
    log_loss = -sum(
        label * __import__("math").log(p) + (1 - label) * __import__("math").log(1 - p)
        for p, label in clipped
    ) / len(rows)
    table = {}
    for name in BUCKETS:
        subset = [(p, y) for p, y in rows if bucket_of(p) == name]
        if not subset:
            continue
        table[name] = {
            "markets": len(subset),
            "mean_price": round(sum(float(p) for p, _ in subset) / len(subset), 4),
            "outcome_rate": round(sum(y for _, y in subset) / len(subset), 4),
        }
    return {
        "markets": len(rows),
        "brier": round(brier, 6),
        "log_loss": round(log_loss, 6),
        "base_rate": round(sum(y for _, y in rows) / len(rows), 4),
        "mean_price": round(sum(float(p) for p, _ in rows) / len(rows), 4),
        "buckets": table,
    }


def load_raw():
    markets = []
    for line in RAW.read_text().splitlines():
        record = json.loads(line)
        if record.get("route") == ROUTE:
            markets.extend(record["payload"].get("markets", []))
    return markets


def fetch(store):
    budget = REQUEST_BUDGET
    with httpx.Client(timeout=25) as http:
        for series in SERIES:
            cursor = None
            for _ in range(PAGES_PER_SERIES):
                if budget <= 0:
                    break
                params = {"limit": PAGE_LIMIT, "series_ticker": series}
                if cursor:
                    params["cursor"] = cursor
                # The public historical endpoint throttles bursty pagination well below the
                # nominal request ceiling, so pace requests and back off on 429 rather than
                # treating the limit as a budget to spend.
                for attempt in range(4):
                    response = http.get(API + ROUTE, params=params)
                    budget -= 1
                    if response.status_code != 429:
                        break
                    time.sleep(2**attempt)
                if response.status_code == 429:
                    return REQUEST_BUDGET - budget
                response.raise_for_status()
                payload = response.json()
                store.append(
                    "raw/kalshi_historical_markets",
                    {"route": ROUTE, "series": series, "payload": payload},
                )
                cursor = payload.get("cursor")
                time.sleep(1.0)
                if not cursor:
                    break
    return REQUEST_BUDGET - budget


def build(markets):
    per_series, pooled = {}, []
    seen = set()
    for market in markets:
        ticker = market.get("ticker")
        if not ticker or ticker in seen:
            continue
        seen.add(ticker)
        label, price = outcome(market), price_of(market)
        if label is None or price is None:
            continue
        if not 0 <= price <= 1:
            continue
        series = market.get("series_ticker") or ticker.split("-")[0]
        per_series.setdefault(series, []).append((price, label))
        pooled.append((price, label))
    return {
        "series": {name: metrics(rows) for name, rows in sorted(per_series.items())},
        "pooled": metrics(pooled),
    }


def main():
    offline = "--offline" in sys.argv
    requests_used = 0
    if not offline:
        requests_used = fetch(Store(Path("data")))
    result = {
        "source": API + ROUTE,
        "request_budget": REQUEST_BUDGET,
        "requests_used": requests_used,
        "page_limit": PAGE_LIMIT,
        "pages_per_series": PAGES_PER_SERIES,
        "interpretation": (
            "closing (last traded) price versus settled outcome; a calibrated venue shows "
            "bucket outcome rates close to bucket mean prices, and Brier near base-rate variance"
        ),
    } | build(load_raw())
    OUT.write_text(dumps(result) + "\n")
    print(dumps({"requests_used": requests_used, "pooled": result["pooled"]}))
    for name, stats in result["series"].items():
        print(name, dumps(stats))


if __name__ == "__main__":
    main()
