"""How much does the de-vigging method move the fair probability?

The binding constraint on this project is the allowance stack (0.02 uncertainty, 0.005 latency,
0.005 adverse selection, 0.01 model risk). Model risk is the one component that a saved-data
experiment can re-measure: our fair value is produced by proportional de-vigging, and other
defensible two-outcome methods (additive, power, logit-shift, Shin) produce different
probabilities for the same two-sided quote.

If the method spread is tiny relative to the recorded 0.01 model-risk allowance, the allowance
is conservative for this component but the project's observed gaps are not a de-vig artifact. If
it is comparable, the observed 1-1.5 cent gaps could be produced by the estimator rather than by
the venue, which would change what the pipeline should measure next.

Reads saved raw provider payloads only (`data/raw/owls_insight.jsonl`); no network requests.
"""

import argparse
import json
import math
import statistics
from collections import defaultdict
from pathlib import Path

from nfr.storage import iter_raw_lines

RAW = Path("data/raw/owls_insight.jsonl")
OUT = Path("data/derived/devig_sensitivity.json")
MODEL_RISK_ALLOWANCE = 0.01


def american_to_implied(price):
    """American odds to implied probability."""
    if price is None:
        return None
    price = float(price)
    if price > 0:
        return 100.0 / (price + 100.0)
    return (-price) / (-price + 100.0)


def proportional(p):
    total = sum(p)
    return [value / total for value in p]


def additive(p):
    margin = (sum(p) - 1.0) / len(p)
    return [value - margin for value in p]


def power(p):
    """q_i = p_i**k with k solving sum(p_i**k) = 1."""
    low, high = 0.5, 3.0
    for _ in range(200):
        mid = (low + high) / 2
        if sum(value**mid for value in p) > 1.0:
            low = mid
        else:
            high = mid
    k = (low + high) / 2
    return [value**k for value in p]


def logit_shift(p):
    """Shift the log-odds so the implied probabilities sum to one (two-outcome closed form)."""
    logits = [math.log(value / (1 - value)) for value in p]
    if len(logits) != 2:
        return proportional(p)
    shift = -(logits[0] + logits[1]) / 2
    return [1 / (1 + math.exp(-(value + shift))) for value in logits]


def shin(p):
    """Shin's insider-trading model, solved for z by bisection."""
    total = sum(p)

    def probabilities(z):
        return [
            (math.sqrt(z * z + 4 * (1 - z) * (value * value) / total) - z) / (2 * (1 - z))
            for value in p
        ]

    low, high = 0.0, 0.5
    for _ in range(200):
        mid = (low + high) / 2
        if sum(probabilities(mid)) > 1.0:
            low = mid
        else:
            high = mid
    return probabilities((low + high) / 2)


METHODS = {
    "proportional": proportional,
    "additive": additive,
    "power": power,
    "logit_shift": logit_shift,
    "shin": shin,
}


def quotes_from_payload(payload, league):
    """Two-sided Pinnacle quotes in a realtime payload, deduplicated by exact content."""
    quotes = []
    if not isinstance(payload, dict):
        return quotes
    for event in payload.get("data", []):
        for book in event.get("bookmakers", []):
            if book.get("key") != "pinnacle":
                continue
            for market in book.get("markets", []):
                if market.get("key") not in ("h2h", "spreads", "totals"):
                    continue
                outcomes = market.get("outcomes", [])
                if len(outcomes) != 2:
                    continue
                prices = [american_to_implied(outcome.get("price")) for outcome in outcomes]
                if any(value is None or value <= 0 or value >= 1 for value in prices):
                    continue
                points = tuple(sorted(str(outcome.get("point")) for outcome in outcomes))
                quotes.append(
                    {
                        "league": league,
                        "market": market.get("key"),
                        "event_id": str(event.get("id")),
                        "points": points,
                        "prices": tuple(round(value, 10) for value in prices),
                    }
                )
    return quotes


def method_spread(prices):
    """Per-method first-outcome probabilities and the maximum spread across methods."""
    results = {name: fn(list(prices))[0] for name, fn in METHODS.items()}
    values = [results[name] for name in METHODS]
    earliest = min(values)
    latest = max(values)
    return results, latest - earliest


def summarize(rows):
    if not rows:
        return {}

    def stats(values):
        ordered = sorted(values)
        return {
            "n": len(ordered),
            "median": round(statistics.median(ordered), 6),
            "p90": round(ordered[int(0.9 * (len(ordered) - 1))], 6),
            "max": round(ordered[-1], 6),
        }

    spreads = [row["spread"] for row in rows]
    out = {
        "quotes": len(rows),
        "spread": stats(spreads),
        "quotes_over_model_risk_allowance": sum(
            1 for value in spreads if value > MODEL_RISK_ALLOWANCE
        ),
        "quotes_over_half_allowance": sum(
            1 for value in spreads if value > MODEL_RISK_ALLOWANCE / 2
        ),
        "by_market": {},
        "by_method_vs_proportional": {},
    }
    for market in sorted({row["market"] for row in rows}):
        subset = [row for row in rows if row["market"] == market]
        out["by_market"][market] = stats([row["spread"] for row in subset])
    out["by_price_band"] = {}
    bands = ((0.0, 0.1), (0.1, 0.3), (0.3, 0.7), (0.7, 0.9), (0.9, 1.0))
    for low, high in bands:
        subset = [row for row in rows if low <= row["favorite_implied"] < high]
        label = f"{low:.1f}-{high:.1f}"
        band = stats([row["spread"] for row in subset]) if subset else {"n": 0}
        if subset:
            band["vig_median"] = round(statistics.median([row["vig"] for row in subset]), 6)
        out["by_price_band"][label] = band
    for name in METHODS:
        deltas = [abs(row["methods"][name] - row["methods"]["proportional"]) for row in rows]
        out["by_method_vs_proportional"][name] = stats(deltas)
    return out


def _raw_lines(path):
    """One named file, or every owls_insight segment (bug hunt M6)."""

    if path:
        with Path(path).open() as handle:
            yield from handle
    else:
        yield from iter_raw_lines(RAW.parent, "owls_insight")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw", default=None, help="one raw file; default: every owls_insight segment"
    )
    parser.add_argument("--out", default=str(OUT))
    args = parser.parse_args(argv)

    seen, rows, leagues = set(), [], defaultdict(int)
    for line in _raw_lines(args.raw):
        record = json.loads(line)
        route = record.get("metadata", {}).get("route", "")
        if not route.endswith("/realtime"):
            continue
        league = route.split("/")[3]
        try:
            payload = json.loads(record["payload"])
        except (KeyError, json.JSONDecodeError):
            continue
        for quote in quotes_from_payload(payload, league):
            key = (
                quote["league"],
                quote["event_id"],
                quote["market"],
                quote["points"],
                quote["prices"],
            )
            if key in seen:
                continue
            seen.add(key)
            methods, spread = method_spread(quote["prices"])
            leagues[quote["league"]] += 1
            rows.append(
                {
                    **quote,
                    "methods": methods,
                    "spread": spread,
                    # The favorite's implied probability locates the quote on the price
                    # grid, which is what actually drives method sensitivity.
                    "favorite_implied": max(quote["prices"]),
                    "vig": sum(quote["prices"]) - 1.0,
                }
            )

    result = {
        "source": str(args.raw or f"{RAW.parent}/owls_insight*"),
        "model_risk_allowance": MODEL_RISK_ALLOWANCE,
        "by_league": dict(sorted(leagues.items())),
        "overall": summarize(rows),
        "notes": (
            "shin and additive coincide exactly for two-outcome markets, so this is four "
            "distinct estimators rather than five; the method list is retained because the "
            "equivalence is itself the finding."
        ),
    }
    Path(args.out).write_text(json.dumps(result, indent=1) + "\n")
    overall = result["overall"]
    print(f"quotes={overall.get('quotes')} leagues={result['by_league']}")
    print(f"method spread: {overall.get('spread')}")
    print(f"over 0.01 allowance: {overall.get('quotes_over_model_risk_allowance')}")
    print(f"by market: {json.dumps(overall.get('by_market'))}")
    print(f"by price band: {json.dumps(overall.get('by_price_band'))}")
    print(f"vs proportional: {json.dumps(overall.get('by_method_vs_proportional'))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
