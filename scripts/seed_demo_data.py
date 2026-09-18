"""Seed deterministic, unmistakably synthetic demo data.

The rows written here are labelled ``data_environment="synthetic"`` and are separable from
live research rows in every API response. They exist so the API can be exercised before the
research pipeline has accumulated history — they are never research evidence.

Usage::

    .venv/bin/python scripts/seed_demo_data.py --database-url sqlite:///data/demo.db
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nfr.persistence import db
from nfr.services import performance, record, trading

STRATEGY_ID = "demo-baseline"
STRATEGY_VERSION = "v1"
OUTCOMES = ("open", "won", "lost", "push", "void")


def row(index: int, *, ask: str, fair: str, edge: str) -> dict:
    day = 10 + (index % 9)
    return {
        "sport": "baseball",
        "league": "MLB",
        "scheduled_start": f"2026-10-{day:02d}T23:05:00+00:00",
        "home_team": f"Demo Home {index}",
        "away_team": f"Demo Away {index}",
        "period": "FULL_GAME",
        "market_type": "MONEY",
        "strike": None,
        "is_live": False,
        "kalshi_ticker": f"KXDEMO-{index:03d}",
        "kalshi_event_ticker": f"KXDEMOGAME-{index:03d}",
        "series_ticker": "KXDEMOGAME",
        "yes_side": "HOME",
        "side": "HOME",
        "received_at": f"2026-09-18T{index % 24:02d}:00:00+00:00",
        "ask": ask,
        "fair_probability": fair,
        "fair_valid": True,
        "fair_reason": "synthetic seed row",
        "uncertainty": "0.02",
        "source_age_seconds": "12",
        "fee_per_contract": "0.0200",
        "fee_multiplier": "1",
        "allowance": "0.045",
        "raw_edge": edge,
        "net_edge": str(Decimal(edge) - Decimal("0.0200") - Decimal("0.045")),
        "decision": "DIAGNOSTIC_ONLY",
        "research_decision": "SYNTHETIC_DEMO",
        "ask_size_contracts": "500",
        "book_state": "READY",
        "data_environment": "synthetic",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--trades", type=int, default=5)
    args = parser.parse_args(argv)
    if args.database_url:
        import os

        os.environ["DATABASE_URL"] = args.database_url

    db.init_db()
    rows = [
        row(1, ask="0.5000", fair="0.5600", edge="0.0600"),
        row(2, ask="0.3000", fair="0.3400", edge="0.0400"),
        row(3, ask="0.7000", fair="0.7300", edge="0.0300"),
        row(4, ask="0.2000", fair="0.2050", edge="0.0050"),  # below threshold, still a census row
        row(
            5, ask="0.8000", fair="0.7900", edge="-0.0100"
        ),  # negative: observation, no opportunity
    ]
    summary = record.record_scan(rows, environment="synthetic")

    opened = []
    for index, outcome in enumerate(OUTCOMES[: args.trades]):
        ticker = f"KXDEMO-{index + 1:03d}"
        with db.session_scope() as session:
            from sqlalchemy import select

            from nfr.persistence.models import MarketRow, OpportunityRow

            market = session.scalars(
                select(MarketRow).where(MarketRow.venue_ticker == ticker)
            ).first()
            opportunity = (
                session.scalars(
                    select(OpportunityRow).where(OpportunityRow.market_id == market.market_id)
                ).first()
                if market
                else None
            )
        if opportunity is None:
            continue
        trade = trading.open_demo_trade(
            opportunity.opportunity_id,
            stake=Decimal("100.00"),
            strategy_id=STRATEGY_ID,
            strategy_version=STRATEGY_VERSION,
        )
        if outcome != "open":
            trade = trading.settle_demo_trade(trade.demo_trade_id, result=outcome)
        opened.append(trade.demo_trade_id)

    summary_body = performance.summary(environment="synthetic")
    print(
        json.dumps(
            {
                "seed": "synthetic",
                "rows": summary.rows,
                "recorded": summary.recorded,
                "rejected": summary.rejected,
                "opportunities": summary.opportunities,
                "trades": len(opened),
            },
            indent=2,
        )
    )
    print(json.dumps(summary_body, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
