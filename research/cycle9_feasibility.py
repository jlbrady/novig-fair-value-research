"""Cycle 9 Q1: two-clock freshness, required-vs-observed edge, source responsiveness.

Zero external requests. Reads only saved captures and normalised quotes.
"""

import json
from collections import defaultdict
from decimal import Decimal
from itertools import pairwise
from pathlib import Path

from nfr.domain import utc
from nfr.storage import dumps

CONSECUTIVE_LIMIT_SECONDS = 120
RESPONSE_WINDOW_SECONDS = 300


def load(path):
    with path.open() as source:
        return [json.loads(line) for line in source]


def price_age_seconds(row):
    """Age of the source price-change clock at decision time, or None when unavailable."""
    quotes = row["fair_value"].get("quotes") or []
    if not quotes:
        return None
    now = utc(row["timestamp"])
    return max((now - utc(quote["source_timestamp"])).total_seconds() for quote in quotes)


def required_raw_edge(row):
    """Raw (fair minus ask) edge a conditional candidate must reach, in dollars."""
    return (
        Decimal(row["fee_per_contract"])
        + Decimal(str(row["fair_value"]["uncertainty"]))
        + Decimal(row["latency_allowance"])
        + Decimal(row["adverse_selection_allowance"])
        + Decimal(row["model_risk_allowance"])
        + Decimal(row["required_threshold"])
    )


def edge_gap(rows):
    groups = defaultdict(list)
    for row in rows:
        if row.get("conditional_binary_edge") is None or row.get("fee_per_contract") is None:
            continue
        groups[(row["kalshi_market_ticker"], row["kalshi_contract_side"])].append(row)
    detail = {}
    for key, group in sorted(groups.items()):
        edges = [Decimal(row["conditional_binary_edge"]) for row in group]
        required = required_raw_edge(group[-1])
        best = max(edges)
        detail["|".join(key)] = {
            "rows": len(group),
            "required_raw_edge": str(required),
            "best_observed_raw_edge": str(best),
            "worst_observed_raw_edge": str(min(edges)),
            "shortfall": str(required - best),
            "shortfall_factor": (float(required / best) if best > 0 else None),
        }
    return detail


def two_clock_by_time_to_start(root):
    quotes = [
        quote
        for quote in load(root / "normalized/quotes.jsonl")
        if quote["provider"] == "owls_insight"
    ]
    batches = defaultdict(list)
    for quote in quotes:
        batches[quote["raw_payload_id"]].append(quote)
    buckets = defaultdict(list)
    for group in batches.values():
        received = max(utc(quote["received_timestamp"]) for quote in group)
        start = utc(group[0]["market"]["event"]["scheduled_start"])
        hours = (start - received).total_seconds() / 3600
        bucket = "<1h" if hours < 1 else "1-3h" if hours < 3 else ">=3h"
        for quote in group:
            refresh = quote.get("observed_refresh_timestamp")
            if refresh is None:
                continue
            buckets[bucket].append(
                (
                    (received - utc(refresh)).total_seconds(),
                    (received - utc(quote["source_timestamp"])).total_seconds(),
                )
            )
    result = {}
    for bucket, rows in sorted(buckets.items()):
        gated = [row for row in rows if row[0] <= 120]
        result[bucket] = {
            "poll_observations": len(rows),
            "gated": len(gated),
            "gated_price_age_over_600s": sum(row[1] > 600 for row in gated),
            "median_price_age_seconds": (
                sorted(row[1] for row in rows)[len(rows) // 2] if rows else None
            ),
        }
    return result


def fee_only_bound(rows):
    """Best fresh-reference raw edge against the taker fee alone, all allowances zeroed.

    Every non-fee component of the required edge is a conservative modelling assumption.
    This bound removes all of them and asks whether the shortfall could be explained by
    an over-conservative allowance stack: a candidate still needs ``raw_edge > fee`` even
    with zero uncertainty, latency, adverse-selection and model-risk allowance.

    Two subsets are reported. ``refresh_gate`` is the recorded research policy (provider
    re-observation inside 120s). ``two_clock`` additionally requires the price-change clock
    to be inside 120s, so the bound also survives the objection that a gated reference can
    carry a carried-forward price.
    """
    stale_reason = "STALE_OR_INVALID_REFERENCE_TIMING"
    subsets = {
        "refresh_gate": lambda row: True,
        "two_clock": lambda row: (price_age_seconds(row) or 0) <= CONSECUTIVE_LIMIT_SECONDS,
    }
    best = {name: {} for name in subsets}
    for row in rows:
        if row.get("conditional_binary_edge") is None or row.get("fee_per_contract") is None:
            continue
        if not row.get("fair_value", {}).get("valid"):
            continue
        if stale_reason in (row.get("research_reasons") or []):
            continue
        league = row["canonical_market"]["event"]["league"]
        edge = Decimal(row["conditional_binary_edge"])
        fee = Decimal(row["fee_per_contract"])
        for name, predicate in subsets.items():
            if not predicate(row):
                continue
            entry = best[name].setdefault(
                league, {"fresh_rows": 0, "best_edge": None, "fee_at_best": None, "min_fee": None}
            )
            entry["fresh_rows"] += 1
            entry["min_fee"] = fee if entry["min_fee"] is None else min(entry["min_fee"], fee)
            if entry["best_edge"] is None or edge > entry["best_edge"]:
                entry["best_edge"], entry["fee_at_best"] = edge, fee
    result = {}
    for name, entries in best.items():
        result[name] = {}
        for league, entry in sorted(entries.items()):
            best_edge, fee = entry["best_edge"], entry["fee_at_best"]
            result[name][league] = {
                "fresh_rows": entry["fresh_rows"],
                "best_raw_edge": str(best_edge),
                "fee_at_best_row": str(fee),
                "min_fee_per_contract": str(entry["min_fee"]),
                "edge_minus_fee_per_contract": str(best_edge - fee),
                "fee_only_ratio": str(fee / best_edge) if best_edge > 0 else None,
            }
    return {
        "subsets": result,
        "interpretation": (
            "zero-allowance bound: fee_only_ratio > 1 means even a zero allowance stack "
            "leaves the best fresh raw edge below the taker fee alone"
        ),
    }


def responsiveness(rows):
    groups = defaultdict(list)
    for row in rows:
        if row.get("best_bid") is None or row.get("best_ask") is None:
            continue
        if row.get("book_state") != "READY" or row.get("market_status") != "active":
            continue
        groups[(row["kalshi_market_ticker"], row["kalshi_contract_side"])].append(row)
    events = []
    for key, group in sorted(groups.items()):
        group.sort(key=lambda r: utc(r["timestamp"]))
        for before, after in pairwise(group):
            gap = (utc(after["timestamp"]) - utc(before["timestamp"])).total_seconds()
            if gap <= 0 or gap > CONSECUTIVE_LIMIT_SECONDS:
                continue
            old = before["fair_value"]["quotes"]
            new = after["fair_value"]["quotes"]
            if not old or not new:
                continue
            if old[0]["raw_odds"] == new[0]["raw_odds"]:
                continue
            fair_before = Decimal(old[0]["odds_decimal"])
            fair_after = Decimal(new[0]["odds_decimal"])
            events.append(
                {
                    "ticker": key[0],
                    "side": key[1],
                    "at": after["timestamp"],
                    "source_odds": [old[0]["raw_odds"], new[0]["raw_odds"]],
                    "decimal_odds_change": str(fair_after - fair_before),
                    "book_change_found": False,
                    "book_latency_seconds": None,
                    "origin_bid": after["best_bid"],
                    "origin_ask": after["best_ask"],
                }
            )
    for key, group in groups.items():
        group.sort(key=lambda r: utc(r["timestamp"]))
        for event in (e for e in events if e["ticker"] == key[0] and e["side"] == key[1]):
            at = utc(event["at"])
            for row in group:
                elapsed = (utc(row["timestamp"]) - at).total_seconds()
                if elapsed < 0 or elapsed > RESPONSE_WINDOW_SECONDS:
                    continue
                if row["best_bid"] != event["origin_bid"] or row["best_ask"] != event["origin_ask"]:
                    event["book_change_found"] = True
                    event["book_latency_seconds"] = elapsed
                    event["new_bid"], event["new_ask"] = row["best_bid"], row["best_ask"]
                    break
    return {
        "source_change_events": len(events),
        "events_with_book_change_within_300s": sum(e["book_change_found"] for e in events),
        "events": events[:50],
        "limitation": "receipt-timed rows only; no fill, no source-event clock",
    }


def main():
    root = Path("data")
    rows = load(root / "derived/longer_window_opportunities.jsonl")
    result = {
        "capture_rows": len(rows),
        "two_clock_by_time_to_start": two_clock_by_time_to_start(root),
        "edge_gap": edge_gap(rows),
        "fee_only_bound": fee_only_bound(rows),
        "responsiveness": responsiveness(rows),
    }
    gaps = [
        Decimal(v["shortfall_factor"]) for v in result["edge_gap"].values() if v["shortfall_factor"]
    ]
    result["summary"] = {
        "sides_with_positive_raw_edge": sum(
            Decimal(v["best_observed_raw_edge"]) > 0 for v in result["edge_gap"].values()
        ),
        "median_shortfall_factor": str(sorted(gaps)[len(gaps) // 2] if gaps else None),
        "max_observed_raw_edge": str(
            max(
                (Decimal(v["best_observed_raw_edge"]) for v in result["edge_gap"].values()),
                default=Decimal(0),
            )
        ),
        "min_required_raw_edge": str(
            min(
                (Decimal(v["required_raw_edge"]) for v in result["edge_gap"].values()),
                default=Decimal(0),
            )
        ),
    }
    (root / "derived/cycle9_feasibility.json").write_text(dumps(result) + "\n")
    print(dumps({k: v for k, v in result.items() if k != "responsiveness"}))
    print(dumps(result["responsiveness"]))


if __name__ == "__main__":
    main()
