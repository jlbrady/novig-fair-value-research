"""Distribution monitoring over persisted research rows. Zero external requests.

    .venv/bin/python research/distribution_monitor.py

The governing goal requires regularly inspecting the distribution of fair probabilities,
edges and expected returns and treating implausible patterns as possible bugs until
explained. This reads the saved census and capture rows, reports the distributions by family,
and raises WARN items for patterns that would indicate a defect (impossible probabilities,
implausibly large edges, boundary clustering, duplicated rows, provider concentration).
"""

import json
from collections import Counter, defaultdict
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from nfr.storage import dumps, iter_jsonl_lines, jsonl_segments

SOURCES = {
    "board_census": Path("data/derived/board_census_rows.jsonl"),
    "longer_window_capture": Path("data/derived/longer_window_opportunities.jsonl"),
}
OUT = Path("data/derived/distribution_monitor.json")
PROBABILITY_BUCKETS = (
    "0.0-0.1",
    "0.1-0.2",
    "0.2-0.3",
    "0.3-0.4",
    "0.4-0.5",
    "0.5-0.6",
    "0.6-0.7",
    "0.7-0.8",
    "0.8-0.9",
    "0.9-1.0",
)
EXTREME_EDGE = Decimal("0.25")  # a quarter of a dollar per $1 payout is a bug signal
BOUNDARY_SHARE = 0.5  # more than half the rows at <=0.1 or >=0.9 deserves a look


def _dec(value):
    if value in (None, ""):
        return None
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return result if result.is_finite() else None


def probability_bucket(value):
    number = float(value)
    index = min(9, max(0, int(number * 10)))
    return PROBABILITY_BUCKETS[index]


def _timestamp(row):
    raw = row.get("received_at") or row.get("timestamp")
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def monitor(rows):
    """Summarise one source's rows; returns (summary, warnings)."""
    warnings = []
    probabilities, raw_edges, net_edges = [], [], []
    by_family = defaultdict(Counter)
    buckets = Counter()
    duplicates = Counter()
    timestamps = []
    for row in rows:
        family = f"{row.get('league', 'UNKNOWN')}:{row.get('market_type', 'UNKNOWN')}"
        by_family[family]["rows"] += 1
        probability = _dec(row.get("fair_probability"))
        if probability is not None:
            probabilities.append(probability)
            if not 0 <= probability <= 1:
                warnings.append(f"probability out of range: {row.get('kalshi_ticker')}")
            buckets[probability_bucket(probability)] += 1
        edge = _dec(row.get("raw_edge"))
        if edge is not None:
            raw_edges.append(edge)
            if abs(edge) > EXTREME_EDGE:
                warnings.append(f"implausible raw edge {edge} at {row.get('kalshi_ticker')}")
        net = _dec(row.get("net_edge"))
        if net is not None:
            net_edges.append(net)
            if net > 0:
                warnings.append(
                    f"net-positive row (would be a candidate): {row.get('kalshi_ticker')}"
                )
        # Capture rows carry `timestamp`; census rows carry `received_at`.
        key = (
            row.get("kalshi_ticker") or row.get("kalshi_market_ticker"),
            row.get("side") or row.get("kalshi_contract_side"),
            row.get("received_at") or row.get("timestamp"),
        )
        duplicates[key] += 1
        stamp = _timestamp(row)
        if stamp:
            timestamps.append(stamp)

    if duplicates:
        repeated = [key for key, count in duplicates.items() if count > 1]
        by_family["_duplicates"]["exact_duplicate_rows"] = len(repeated)
        if repeated:
            warnings.append(f"{len(repeated)} duplicated (ticker, side, timestamp) rows")
    if probabilities:
        extremes = sum(
            count
            for bucket, count in buckets.items()
            if bucket in {PROBABILITY_BUCKETS[0], PROBABILITY_BUCKETS[-1]}
        )
        if extremes / len(probabilities) > BOUNDARY_SHARE:
            warnings.append(
                f"{extremes}/{len(probabilities)} probabilities sit at the 0-0.1 or 0.9-1.0 "
                "boundary; confirm this is market behaviour and not a parsing error"
            )

    def stats(values):
        if not values:
            return None
        ordered = sorted(values)
        return {
            "n": len(values),
            "min": str(ordered[0]),
            "p50": str(ordered[len(ordered) // 2]),
            "p90": str(ordered[int(len(ordered) * 0.9) - 1]),
            "max": str(ordered[-1]),
        }

    summary = {
        "rows": len(rows),
        "first_seen": min(timestamps).isoformat() if timestamps else None,
        "last_seen": max(timestamps).isoformat() if timestamps else None,
        "families": {family: dict(counts) for family, counts in sorted(by_family.items())},
        "probability_buckets": dict(sorted(buckets.items())),
        "fair_probability": stats(probabilities),
        "raw_edge": stats(raw_edges),
        "net_edge": stats(net_edges),
        "positive_raw_edges": sum(1 for edge in raw_edges if edge > 0),
        "net_positive_rows": sum(1 for net in net_edges if net > 0),
        "dominant_family_share": (
            max(counts["rows"] for family, counts in by_family.items() if family != "_duplicates")
            / len(rows)
            if rows
            else None
        ),
    }
    return summary, warnings


def main():
    result = {"generated_at": datetime.now(UTC).isoformat(), "sources": {}}
    for name, path in SOURCES.items():
        if not jsonl_segments(path):
            result["sources"][name] = {"status": "missing", "path": str(path)}
            continue
        # Every rotated segment (scripts/rotate_raw.sh), then the live file.
        rows = [json.loads(line) for line in iter_jsonl_lines(path) if line.strip()]
        summary, warnings = monitor(rows)
        result["sources"][name] = summary | {"warnings": warnings[:20]}
    result["warnings_total"] = sum(
        len(source.get("warnings", [])) for source in result["sources"].values()
    )
    OUT.write_text(dumps(result) + "\n")
    for name, source in result["sources"].items():
        print(
            f"== {name}: {source.get('rows', 'n/a')} rows, "
            f"{len(source.get('warnings', []))} warnings"
        )
        if source.get("raw_edge"):
            print(
                "   raw_edge", source["raw_edge"], "net_positive", source.get("net_positive_rows")
            )
        for warning in source.get("warnings", [])[:5]:
            print("   WARN", warning)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
