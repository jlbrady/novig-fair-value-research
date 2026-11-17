"""Explicit recovery of the first window's post-capture serialization failure.

No external reads. Recovery boundaries are inferred from persisted decisions;
the 30-second setup envelope is disclosed, not asserted as exact process timing.
"""

import json
from collections import Counter
from datetime import timedelta
from pathlib import Path

from nfr.domain import utc
from nfr.storage import dumps, iter_raw_lines


def load(path):
    with path.open() as source:
        return [json.loads(line) for line in source]


def load_raw(root, stream):
    """Every segment of a raw stream, not only the live file (bug hunt M6)."""
    return [json.loads(line) for line in iter_raw_lines(root / "raw", stream)]


def main():
    root = Path("data")
    rows = load(root / "derived/longer_window_opportunities.jsonl")
    start, end = min(utc(r["timestamp"]) for r in rows), max(utc(r["timestamp"]) for r in rows)
    envelope = start - timedelta(seconds=30)
    checks = [
        r
        for r in load(root / "normalized/longer_window_mapping_checks.jsonl")
        if envelope <= utc(r["received_at"]) <= end
    ]
    mappings = [r["mapping"] for r in checks]
    sources = [
        r for r in load_raw(root, "owls_insight") if envelope <= utc(r["received_timestamp"]) <= end
    ]
    source_ids = {r["id"] for r in sources}
    quotes = [
        q for q in load(root / "normalized/quotes.jsonl") if q["raw_payload_id"] in source_ids
    ]
    observations = []
    for source in sources:
        for mapping in mappings:
            pair = [
                q
                for q in quotes
                if q["raw_payload_id"] == source["id"] and q["market"] == mapping["market"]
            ]
            # Route/league fencing prevents falsely marking other leagues absent.
            league = source["metadata"]["league"]
            target = mapping["market"]["event"]["league"]
            if league != target and not (target == "EPL" and league == "England - Premier League"):
                continue
            observations.append(
                {
                    "ticker": mapping["kalshi_market_ticker"],
                    "received_at": source["received_timestamp"],
                    "quotes": pair,
                    "exact_market_present": bool(pair),
                }
            )
    rest = [
        r for r in load_raw(root, "kalshi_rest") if envelope <= utc(r["received_timestamp"]) <= end
    ]
    ws = [r for r in load_raw(root, "kalshi_ws") if envelope <= utc(r["received_timestamp"]) <= end]
    summary = {
        "started_at": start,
        "completed_at": end,
        "mappings": mappings,
        "source_observations": observations,
        "decision_observations": len(rows),
        "frames": dict(Counter(json.loads(r["payload"]).get("type", "unknown") for r in ws)),
        "request_attempts": {"kalshi_rest": len(rest), "owls": len(sources)},
        "request_limits": {"kalshi_rest": 20, "owls": 16},
        "errors": [{"kind": "POST_CAPTURE_MODEL_SERIALIZATION_FAILURE_FIXED"}],
        "recovery": "start/end inferred from first/last persisted decision, includes cleanup disconnect; setup response counts use disclosed 30-second envelope; separate one-request series fee audit included",
    }
    if len(sources) > 16 or len(rest) > 20:
        raise ValueError("reconstructed request envelope exceeds budget")
    (root / "derived/latest_longer_window.json").write_text(dumps(summary) + "\n")
    print(dumps({k: v for k, v in summary.items() if k not in {"mappings", "source_observations"}}))


if __name__ == "__main__":
    main()
