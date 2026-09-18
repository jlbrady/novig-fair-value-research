"""One command for the full evidence set of the latest capture. Zero external requests.

    .venv/bin/python research/capture_bundle.py

Reads the latest summary and the append-only observation file, filters to the capture
window, and reports freshness, reference marks, edge-versus-requirement, positive-edge
observations with both clocks, and any source price changes with the venue's response.
"""

import json
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

# Allow running this file directly (python research/capture_bundle.py).
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nfr.domain import utc
from nfr.observations import analyze, diagnostic_summary
from nfr.storage import dumps
from research.cycle9_feasibility import required_raw_edge, responsiveness

OBSERVATIONS = Path("data/derived/longer_window_opportunities.jsonl")
SUMMARY = Path("data/derived/latest_longer_window.json")
OUT = Path("data/derived/capture_bundle.json")


def window_rows(observations, summary):
    start, end = utc(summary["started_at"]), utc(summary["completed_at"])
    return [row for row in observations if start <= utc(row["timestamp"]) <= end]


def response_rows(rows, ticker, side):
    return [
        row
        for row in rows
        if row["kalshi_market_ticker"] == ticker and row["kalshi_contract_side"] == side
    ]


def build(rows, summary):
    analysis = analyze(rows, summary["completed_at"])
    diagnostics = diagnostic_summary(rows, analysis)
    positive = []
    for row in rows:
        edge = row.get("conditional_binary_edge")
        if edge is None or Decimal(edge) <= 0:
            continue
        quotes = row["fair_value"].get("quotes") or [{}]
        positive.append(
            {
                "at": row["timestamp"],
                "ticker": row["kalshi_market_ticker"],
                "side": row["kalshi_contract_side"],
                "bid": row["best_bid"],
                "ask": row["best_ask"],
                "fair": row["fair_value"]["probability"],
                "edge": edge,
                "required_raw_edge": str(required_raw_edge(row)),
                "price_clock": quotes[0].get("source_timestamp"),
                "refresh_clock": quotes[0].get("observed_refresh_timestamp"),
                "fresh": "STALE_OR_INVALID_REFERENCE_TIMING"
                not in (row.get("research_reasons") or []),
            }
        )
    positive.sort(key=lambda entry: -Decimal(entry["edge"]))
    source_changes = responsiveness(rows)
    per_side = Counter((row["kalshi_market_ticker"], row["kalshi_contract_side"]) for row in rows)
    return {
        "window": [summary["started_at"], summary["completed_at"]],
        "rows": len(rows),
        "rows_per_side": {f"{k[0]}|{k[1]}": v for k, v in per_side.items()},
        "diagnostics": diagnostics,
        "max_positive_edge": positive[0] if positive else None,
        "positive_edge_observations": positive[:10],
        "source_price_changes": source_changes["source_change_events"],
        "venue_responses_within_300s": source_changes["events_with_book_change_within_300s"],
        "frames": summary.get("frames"),
        "errors": summary.get("errors"),
        "replay_mismatches": summary.get("replay_mismatches"),
        "selection": summary.get("candidate_ranking"),
    }


def main():
    summary = json.loads(SUMMARY.read_text())
    observations = [json.loads(line) for line in OBSERVATIONS.read_text().splitlines()]
    result = build(window_rows(observations, summary), summary)
    OUT.write_text(dumps(result) + "\n")
    print(dumps({k: v for k, v in result.items() if k != "selection"}))


if __name__ == "__main__":
    main()
