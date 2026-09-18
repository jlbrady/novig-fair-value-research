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
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nfr.persistence import db
from nfr.services import performance, record, trading

STRATEGY_ID = "demo-baseline"
STRATEGY_VERSION = "v1"
OUTCOMES = ("open", "won", "lost", "push", "void")
# Fixed so the canonical dataset is byte-identical across runs.
BASE_TIME = datetime(2026, 9, 18, 12, 0, tzinfo=UTC)


def row(index: int, *, ask: str, fair: str, edge: str, minute: int = 0) -> dict:
    day = 10 + (index % 9)
    observed = f"2026-09-18T{index % 24:02d}:{minute:02d}:00+00:00"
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
        "received_at": observed,
        "ingested_at": observed,
        "latest_quote_received_at": observed,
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
        # A real engine value; synthetic-ness is carried by data_environment, not invented
        # as a new research enum member.
        "research_decision": "NO_RESEARCH_CANDIDATE",
        "ask_size_contracts": "500",
        "book_state": "READY",
        "data_environment": "synthetic",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--trades", type=int, default=5)
    parser.add_argument(
        "--reset",
        action="store_true",
        help="drop every table first (development only) so the dataset is exactly reproducible",
    )
    args = parser.parse_args(argv)
    if args.database_url:
        import os

        os.environ["DATABASE_URL"] = args.database_url

    if args.reset:
        db.drop_all()
    db.init_db()
    rows = [
        # 1: three observations -> the canonical multi-observation, still-active opportunity
        row(1, ask="0.5000", fair="0.5600", edge="0.0600", minute=0),
        row(1, ask="0.5100", fair="0.5600", edge="0.0500", minute=2),
        row(1, ask="0.5400", fair="0.5600", edge="0.0200", minute=4),
        # 2: qualifies, then stops qualifying -> the canonical expired/historical opportunity
        row(2, ask="0.3000", fair="0.3400", edge="0.0400", minute=0),
        row(2, ask="0.3600", fair="0.3400", edge="-0.0200", minute=6),
        row(3, ask="0.7000", fair="0.7300", edge="0.0300"),
        row(4, ask="0.2000", fair="0.2050", edge="0.0050"),  # below threshold, still a census row
        row(6, ask="0.4200", fair="0.4500", edge="0.0300"),  # fifth opportunity for the void trade
        row(
            5, ask="0.8000", fair="0.7900", edge="-0.0100"
        ),  # negative: observation, no opportunity
    ]
    summary = record.record_scan(rows, environment="synthetic")

    opened = []
    # Markets 1/2/3/4/6 carry positive edges; market 5 is census-only and has no opportunity.
    for outcome, index in list(zip(OUTCOMES, (1, 2, 3, 4, 6)))[: args.trades]:
        ticker = f"KXDEMO-{index:03d}"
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
            opened_at=BASE_TIME + timedelta(minutes=index),
        )
        # Re-running the seed must be a no-op, not an error.
        if outcome != "open" and trade.status == "open":
            trade = trading.settle_demo_trade(
                trade.demo_trade_id,
                result=outcome,
                closed_at=BASE_TIME + timedelta(minutes=index + 30),
            )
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
