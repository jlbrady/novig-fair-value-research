"""Backfill the durable store from an existing research artifact.

The JSONL artifacts under ``data/derived`` are the project's provenance record; this script
turns them into canonical events, markets, opportunities and observations without deleting
anything. It is deterministic and idempotent: importing the same file twice adds no new
logical records, so it is safe to re-run after a crash.

Usage::

    .venv/bin/python scripts/import_existing_results.py \
        --path data/derived/longer_window_opportunities.jsonl --limit 500
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from nfr.persistence import db
from nfr.services.record import record_scan

DEFAULT_PATH = ROOT / "data" / "derived" / "longer_window_opportunities.jsonl"
ALLOWANCE_KEYS = ("adverse_selection_allowance", "latency_allowance", "model_risk_allowance")


def _dec(value):
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def flatten(row: dict) -> dict:
    """Map a recorder decision row onto the flat scan-row contract (spec section 4a)."""
    mapping = row.get("mapping") or {}
    market = mapping.get("market") or {}
    event = market.get("event") or {}
    fair = row.get("fair_value") or {}
    ages = fair.get("source_ages") or {}
    parts = [_dec(row.get(key)) for key in ALLOWANCE_KEYS]
    allowance = None
    if any(part is not None for part in parts):
        allowance = sum((part for part in parts if part is not None), Decimal(0))
    uncertainty = _dec(row.get("uncertainty"))
    if uncertainty is not None:
        allowance = (allowance or Decimal(0)) + uncertainty
    return {
        "sport": event.get("sport"),
        "league": event.get("league"),
        "scheduled_start": event.get("scheduled_start"),
        "home_team": event.get("home_team"),
        "away_team": event.get("away_team"),
        "period": market.get("period"),
        "market_type": market.get("market_type"),
        "strike": market.get("strike"),
        "is_live": False,
        "kalshi_ticker": mapping.get("kalshi_market_ticker") or row.get("kalshi_market_ticker"),
        "kalshi_event_ticker": mapping.get("kalshi_event_ticker"),
        "series_ticker": mapping.get("kalshi_series_ticker"),
        "yes_side": mapping.get("yes_side"),
        "side": row.get("side"),
        "received_at": row.get("timestamp"),
        "ask": row.get("best_ask"),
        "fair_probability": fair.get("probability"),
        "fair_valid": bool(fair.get("valid", fair.get("probability") is not None)),
        "fair_reason": fair.get("reason"),
        "uncertainty": row.get("uncertainty"),
        "source_age_seconds": str(max(ages.values())) if ages else None,
        "fee_per_contract": row.get("fee_per_contract"),
        "allowance": str(allowance) if allowance is not None else None,
        "raw_edge": row.get("conditional_binary_edge") or row.get("raw_edge"),
        "net_edge": row.get("conditional_estimated_net_edge") or row.get("estimated_net_edge"),
        "decision": row.get("decision"),
        "research_decision": row.get("research_decision"),
        "ask_size_contracts": row.get("available_contracts"),
        "book_state": row.get("book_state"),
    }


def load(path: Path, limit: int | None) -> list[dict]:
    rows: list[dict] = []
    with path.open() as handle:
        for line in handle:
            if not line.strip():
                continue
            rows.append(flatten(json.loads(line)))
            if limit is not None and len(rows) >= limit:
                break
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--environment", default="live", choices=["live", "synthetic"])
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    if not args.path.exists():
        print(f"artifact not found: {args.path}", file=sys.stderr)
        return 2
    rows = load(args.path, args.limit)
    if args.dry_run:
        usable = sum(1 for row in rows if row["kalshi_ticker"] and row["home_team"])
        print(f"{len(rows)} rows read, {usable} usable, dry run only")
        return 0

    if args.database_url:
        import os

        os.environ["DATABASE_URL"] = args.database_url
    db.init_db()  # idempotent: importing into a fresh checkout must just work
    summary = record_scan(rows, environment=args.environment)
    print(json.dumps(summary.model_dump(mode="json"), indent=2)[:2000])
    print(
        f"\n{args.path.name}: rows={summary.rows} recorded={summary.recorded} "
        f"duplicates={summary.duplicates} rejected={summary.rejected} "
        f"events={summary.events} markets={summary.markets} "
        f"opportunities={summary.opportunities} (new {summary.opportunities_created})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
