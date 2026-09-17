"""Analyze the saved successful capture without making external requests."""

import json
from pathlib import Path

from nfr.domain import utc
from nfr.observations import analyze
from nfr.replay import replay_decision
from nfr.storage import dumps


def main():
    root = Path("data/derived")
    sample = json.loads((root / "latest_multisport_sample.json").read_text())
    start, end = utc(sample["started_at"]), utc(sample["completed_at"])
    tickers = {m["kalshi_market_ticker"] for m in sample["mappings"]}
    rows = []
    with (root / "live_opportunities.jsonl").open() as source:
        for line in source:
            r = json.loads(line)
            if start <= utc(r["timestamp"]) <= end and r["kalshi_market_ticker"] in tickers:
                rows.append(r)
    if len({r["decision_id"] for r in rows}) != sample["decision_observations"]:
        raise ValueError("capture observation count mismatch")
    mismatches = sum(dumps(replay_decision(r)) != dumps(r) for r in rows)
    if mismatches:
        raise ValueError(f"{mismatches} decision replay mismatches")
    report = analyze(rows, sample["completed_at"])
    report["replayed_observations"] = len(rows)
    report["external_requests"] = 0
    (root / "multisport_observation_analysis.json").write_text(dumps(report) + "\n")
    print(
        dumps(
            {
                "unique_observations": report["unique_observations"],
                "groups": [
                    {k: v for k, v in g.items() if k != "markouts"}
                    | {
                        "valid_bid_marks": sum(
                            m["bid_movement"] is not None for m in g["markouts"]
                        ),
                        "valid_reference_marks": sum(
                            m["reference_movement"] is not None for m in g["markouts"]
                        ),
                        "censored_marks": sum(
                            m["status"] == "CENSORED_CAPTURE_END" for m in g["markouts"]
                        ),
                    }
                    for g in report["groups"]
                ],
            }
        )
    )


if __name__ == "__main__":
    main()
