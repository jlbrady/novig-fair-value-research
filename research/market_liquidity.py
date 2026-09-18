"""Realised Kalshi trade sizes vs displayed ladder size. Public endpoint, bounded.

Read-only and unauthenticated: ``GET /markets/trades``. Request count is capped, and
the cursor is never followed beyond the cap.
"""

from decimal import Decimal
from pathlib import Path
from statistics import median

import httpx

from nfr.storage import dumps

BASE = "https://external-api.kalshi.com/trade-api/v2"
PAGE_LIMIT = 1000
MAX_PAGES_PER_TICKER = 3


def summarize(trades):
    sizes = sorted(Decimal(t["count_fp"]) for t in trades)
    if not sizes:
        return {"trades": 0}

    def quantile(fraction):
        return str(sizes[min(len(sizes) - 1, int(len(sizes) * fraction))])

    prices = sorted({t["no_price_dollars"] for t in trades})
    taker_sides = {t["taker_side"] for t in trades}
    return {
        "trades": len(trades),
        "contracts": str(sum(sizes)),
        "median_contracts": str(median(sizes)),
        "p90_contracts": quantile(0.9),
        "p99_contracts": quantile(0.99),
        "max_contracts": str(sizes[-1]),
        "block_trades": sum(t.get("is_block_trade") for t in trades),
        "distinct_no_prices": prices,
        "taker_sides": sorted(taker_sides),
        "first_trade": min(t["created_time"] for t in trades),
        "last_trade": max(t["created_time"] for t in trades),
    }


def main(tickers, output=Path("data/derived/market_liquidity.json")):
    result = {"request_budget": MAX_PAGES_PER_TICKER * len(tickers)}
    requests = 0
    with httpx.Client(timeout=20) as http:
        for ticker in tickers:
            trades, cursor = [], None
            for _ in range(MAX_PAGES_PER_TICKER):
                params = {"ticker": ticker, "limit": PAGE_LIMIT}
                if cursor:
                    params["cursor"] = cursor
                response = http.get(BASE + "/markets/trades", params=params)
                requests += 1
                response.raise_for_status()
                payload = response.json()
                trades.extend(payload.get("trades", []))
                cursor = payload.get("cursor")
                if not cursor:
                    break
            result[ticker] = summarize(trades) | {"cursor_exhausted": not cursor}
    result["requests_used"] = requests
    output.write_text(dumps(result) + "\n")
    print(dumps(result))


if __name__ == "__main__":
    import sys

    main(sys.argv[1:])
