"""Outcome calibration for matched Kalshi contract sides. Public reads only.

    .venv/bin/python research/outcome_calibration.py

Cycle 10's first escape from the Cycle 9 rejection was "allowance calibration": if the
0.045 point allowance stack is too conservative, settled outcomes should show a small
fair-probability error. This script makes that test reproducible.

It joins, per matched ticker and contract side, the last *valid pregame* fair probability
we recorded to the authoritative Kalshi settlement result, then reports Brier score and
log loss against that outcome. Settled contracts that never had a valid pregame reference
are reported as unscored rather than silently dropped. When nothing has settled it writes
an explicit pending artifact, which is the honest current state.

Request budget: one public ``GET /markets/{ticker}`` per matched ticker, persisted raw
before parsing. No private reads, no orders.
"""

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx

from nfr.domain import utc
from nfr.storage import Store, dumps

BASE = "https://external-api.kalshi.com/trade-api/v2"
MAPPINGS = Path("config/research_mappings.json")
RESULTS_CACHE = Path("data/derived/matched_market_results.json")
OPPORTUNITIES = Path("data/derived/longer_window_opportunities.jsonl")
OUT = Path("data/derived/settlement_calibration.json")
REQUEST_BUDGET = 12
Z = Decimal("1.96")


def brier(probability, outcome):
    """Squared error of a probability forecast against a 0/1 outcome."""
    return (probability - outcome) ** 2


def log_loss(probability, outcome):
    """Binary cross-entropy, clipped to the recorded six-decimal fee granularity."""
    clipped = min(max(probability, Decimal(".000001")), Decimal(".999999"))
    return -(clipped.ln() if outcome == 1 else (1 - clipped).ln())


def side_outcome(result, contract_side):
    """Did the recorded contract side pay $1? ``result`` is the venue's YES/NO result."""
    if result not in {"yes", "no"}:
        return None
    return int(result == contract_side)


def settlement_state(result, status=None):
    """Three-way settlement state, because "not binary" is not the same as "not settled".

    The venue settles some markets at an exchange-determined fair price (``result:
    "scalar"``), which the project's settled-history scan found in 4 of 100 WTA events. Such a
    market has finished; only the *binary* formula cannot score it. Treating it as pending
    would leave a finished contract looking permanently unresolved, so it is classified
    separately and carries its recorded payout.
    """
    if result in {"yes", "no"}:
        return "BINARY"
    if result:
        return "EXCEPTIONAL"
    if status == "finalized":
        return "EXCEPTIONAL"
    return "PENDING"


def load_mappings():
    payload = json.loads(MAPPINGS.read_text())
    return [item.get("mapping", item) for item in payload["mappings"]]


def load_rows(path=OPPORTUNITIES):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def last_pregame_references(rows):
    """Last valid pregame fair probability per (ticker, contract side).

    A reference is valid only when the capture scored it (``conditional_binary_edge`` is
    not null); stale or unavailable references are excluded, never back-filled.
    """
    references = {}
    for row in rows:
        fair = row.get("fair_value")
        ticker, side = row.get("kalshi_market_ticker"), row.get("kalshi_contract_side")
        if not fair or ticker is None or side is None:
            continue
        scheduled_start = utc(row["mapping"]["market"]["event"]["scheduled_start"])
        if utc(row["timestamp"]) >= scheduled_start:
            continue
        if row.get("conditional_binary_edge") is None:
            continue
        key = (ticker, side)
        previous = references.get(key)
        if previous is None or utc(row["timestamp"]) > utc(previous["timestamp"]):
            references[key] = {
                "timestamp": row["timestamp"],
                "probability": row["fair_value"]["probability"],
                "best_bid": row.get("best_bid"),
                "best_ask": row.get("best_ask"),
                "seconds_before_start": str(
                    (scheduled_start - utc(row["timestamp"])).total_seconds()
                ),
            }
    return references


def market_results(tickers, http, budget=REQUEST_BUDGET):
    """Fetch authoritative settlement state, persisting the raw payload before parsing."""
    store = Store(Path("data"))
    results, requests_used = {}, 0
    for ticker in tickers:
        if requests_used >= budget:
            results[ticker] = {"error": "REQUEST_BUDGET_EXHAUSTED"}
            continue
        response = http.get(BASE + "/markets/" + ticker, timeout=20)
        requests_used += 1
        store.raw(
            "kalshi_rest",
            response.text,
            datetime.now(UTC),
            {
                "route": "/markets/" + ticker,
                "status": response.status_code,
                "purpose": "settlement",
            },
        )
        if response.status_code != 200:
            results[ticker] = {"error": f"HTTP_{response.status_code}"}
            continue
        market = response.json()["market"]
        results[ticker] = {
            key: market.get(key)
            for key in (
                "ticker",
                "status",
                "result",
                "expiration_value",
                "settlement_value",
                "settlement_ts",
                "last_price_dollars",
                "close_time",
                "expected_expiration_time",
            )
        }
    return results, requests_used


def score(references, results):
    scored, unscored = [], []
    for mapping in load_mappings():
        ticker = mapping["kalshi_market_ticker"]
        market = results.get(ticker, {})
        venue_result = market.get("result")
        state = settlement_state(venue_result, market.get("status"))
        for side in ("yes", "no"):
            reference = references.get((ticker, side))
            if reference is None:
                unscored.append(
                    {
                        "ticker": ticker,
                        "side": side,
                        "reason": "NO_VALID_PREGAME_REFERENCE",
                    }
                )
                continue
            if state == "PENDING":
                unscored.append({"ticker": ticker, "side": side, "reason": "PENDING_SETTLEMENT"})
                continue
            if state == "EXCEPTIONAL":
                # Settled at a fair price: real outcome evidence that the binary Brier score
                # cannot express. Record the payout rather than scoring or discarding it.
                unscored.append(
                    {
                        "ticker": ticker,
                        "side": side,
                        "reason": "EXCEPTIONAL_SETTLEMENT",
                        "venue_result": venue_result,
                        "settlement_value": market.get("settlement_value"),
                    }
                )
                continue
            outcome = side_outcome(venue_result, side)
            probability = Decimal(reference["probability"])
            scored.append(
                {
                    "ticker": ticker,
                    "side": side,
                    "probability": str(probability),
                    "outcome": outcome,
                    "reference_timestamp": reference["timestamp"],
                    "seconds_before_start": reference["seconds_before_start"],
                    "brier": str(brier(probability, outcome)),
                    "log_loss": str(log_loss(probability, outcome)),
                }
            )
    return scored, unscored


def aggregate(scored):
    if not scored:
        return {
            "sides": 0,
            "brier": None,
            "log_loss": None,
            "climatology_brier": "0.25",
            "climatology_log_loss": str(Decimal(2).ln()),
        }
    count = Decimal(len(scored))
    return {
        "sides": len(scored),
        "brier": str(sum(Decimal(entry["brier"]) for entry in scored) / count),
        "log_loss": str(sum(Decimal(entry["log_loss"]) for entry in scored) / count),
        "climatology_brier": "0.25",
        "climatology_log_loss": str(Decimal(2).ln()),
        "independent_contracts_note": (
            "two sides of one contract are complementary, not independent trials; one "
            "settled contract contributes one outcome with a known two-sided structure"
        ),
    }


def allowance_power(targets=(Decimal(".005"), Decimal(".01"), Decimal(".02"), Decimal(".045"))):
    """Settled contract sides needed to detect a systematic fair-probability error.

    Worst-case Bernoulli sigma of 0.5, two-sided 95% z, one comparison. These are
    optimistic floors: they ignore model-selection and dependence across observations.
    """
    required = {}
    for target in targets:
        n = (Z * Decimal("0.5") / target) ** 2
        required[str(target)] = int(n.to_integral_value(rounding="ROUND_CEILING"))
    return required


def main():
    tickers = [mapping["kalshi_market_ticker"] for mapping in load_mappings()]
    references = last_pregame_references(load_rows())
    cached = json.loads(RESULTS_CACHE.read_text()) if RESULTS_CACHE.exists() else {}
    with httpx.Client(timeout=20) as http:
        results, requests_used = market_results(tickers, http)
    RESULTS_CACHE.write_text(dumps(results) + "\n")
    scored, unscored = score(references, results)
    settled = [entry for entry in results.values() if entry.get("result") in {"yes", "no"}]
    exceptional = [
        entry
        for entry in results.values()
        if settlement_state(entry.get("result"), entry.get("status")) == "EXCEPTIONAL"
    ]
    artifact = {
        "retrieved_at": datetime.now(UTC).isoformat(),
        "request_budget": REQUEST_BUDGET,
        "requests_used": requests_used,
        "previous_results_cache_entries": len(cached),
        "markets": results,
        "references": {
            f"{ticker}:{side}": reference
            for (ticker, side), reference in sorted(references.items())
        },
        "scored": scored,
        "unscored": unscored,
        "aggregate": aggregate(scored),
        "allowance_power": {
            "settled_contract_sides_needed": allowance_power(),
            "interpretation": (
                "settled distinct contract sides needed before outcome data could detect a "
                "systematic fair-probability error of that size at ~95% confidence; fewer "
                "samples cannot defensibly shrink the allowance floor"
            ),
        },
        "settled_count": len(settled),
        "exceptional_settlement_count": len(exceptional),
        "exceptional_settlements": [
            {
                "ticker": entry.get("ticker"),
                "result": entry.get("result"),
                "settlement_value": entry.get("settlement_value"),
            }
            for entry in exceptional
        ],
    }
    artifact["interpretation"] = (
        "no matched contract has settled"
        if not settled and not exceptional
        else (
            f"{len(settled)} matched contract(s) settled binary and {len(exceptional)} "
            "settled at a non-binary fair price; only valid pregame references score, and "
            "an exceptional settlement is recorded rather than scored by the binary formula"
        )
    )
    OUT.write_text(dumps(artifact) + "\n")
    print(
        dumps(
            {
                "settled": artifact["settled_count"],
                "scored_sides": len(scored),
                "unscored": len(unscored),
                "aggregate": artifact["aggregate"],
                "requests_used": requests_used,
            }
        )
    )


if __name__ == "__main__":
    main()
