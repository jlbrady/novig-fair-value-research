"""Recompute saved window diagnostics and contrast selected with other source markets."""

import json
from collections import Counter, defaultdict
from pathlib import Path

from nfr.domain import Market, utc
from nfr.observations import analyze, diagnostic_summary, source_refresh_summary
from nfr.replay import replay_decision
from nfr.storage import dumps


def main():
    root = Path("data")
    summary = json.loads((root / "derived/latest_longer_window.json").read_text())
    start, end = utc(summary["started_at"]), utc(summary["completed_at"])
    rows = []
    for line in (root / "derived/longer_window_opportunities.jsonl").read_text().splitlines():
        row = json.loads(line)
        if start <= utc(row["timestamp"]) <= end:
            rows.append(row)
    if any(dumps(replay_decision(r)) != dumps(r) for r in rows):
        raise ValueError("replay mismatch")
    analysis = analyze(rows, summary["completed_at"])
    analysis["selected_source_refresh"] = source_refresh_summary(summary["source_observations"])
    first = min(
        utc(q["received_timestamp"]) for r in summary["source_observations"] for q in r["quotes"]
    )
    batches = defaultdict(list)
    leagues = {}
    for line in (root / "normalized/quotes.jsonl").read_text().splitlines():
        q = json.loads(line)
        if q["provider"] != "owls_insight" or not first <= utc(q["received_timestamp"]) <= end:
            continue
        market = Market.model_validate(q["market"])
        key = market.key
        leagues[key] = market.event.league
        batches[(key, q["raw_payload_id"])].append(q)
    observations = [
        {"ticker": key, "received_at": qs[0]["received_timestamp"], "quotes": qs}
        for (key, _), qs in batches.items()
    ]
    all_sources = source_refresh_summary(observations)
    by_league = defaultdict(Counter)
    for key, stats in all_sources.items():
        counts = by_league[leagues[key]]
        counts["markets_seen"] += 1
        counts["markets_with_price_changes"] += stats["observed_price_changes"] > 0
        counts["markets_with_refresh_advances"] += stats["observed_refresh_advances"] > 0
    analysis["all_normalized_source_markets"] = dict(by_league)
    analysis["replayed_observations"] = len(rows)
    analysis["diagnostics"] = diagnostic_summary(rows, analysis)
    marks = [m for g in analysis["groups"] for m in g["markouts"]]
    analysis["totals"] = {
        "consecutive_economic_states": sum(
            g["consecutive_economic_states"] for g in analysis["groups"]
        ),
        "candidate_episodes": sum(g["candidate_episodes"] for g in analysis["groups"]),
        "valid_bid_marks": sum(m["bid_movement"] is not None for m in marks),
        "nonzero_bid_marks": sum(
            m["bid_movement"] is not None and float(m["bid_movement"]) != 0 for m in marks
        ),
        "valid_reference_marks": sum(m["reference_movement"] is not None for m in marks),
        "censored_marks": sum(m["status"] == "CENSORED_CAPTURE_END" for m in marks),
    }
    (root / "derived/longer_window_analysis.json").write_text(dumps(analysis) + "\n")
    print(dumps({k: v for k, v in analysis.items() if k != "groups"}))


if __name__ == "__main__":
    main()
