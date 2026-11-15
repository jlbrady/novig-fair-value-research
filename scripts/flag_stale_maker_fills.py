"""Flag retired ``ssd-paper-maker`` fills that came on a stale reference.

    python scripts/flag_stale_maker_fills.py            # dry run: print every verdict
    python scripts/flag_stale_maker_fills.py --apply    # write demo_trades.entry_audit

1.0.0 let a bid rest when its line stopped producing eligible rows, so some fills came long
after the last fresh Pinnacle confirmation. A fill is flagged
``entry_audit = 'stale_reference_fill'`` when the order had gone more than
PAPER_MAX_SOURCE_AGE_SECONDS (120 s, the taker's own reference limit) without a valid
confirmation at the moment it filled. Only that flag column is written: entry fields, status
and P&L are never changed, so results can be reported with and without these trades.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime

from sqlalchemy import text

from nfr.paper_demo import PAPER_MAX_SOURCE_AGE_SECONDS
from nfr.paper_maker import MAKER_STRATEGY_ID
from nfr.persistence import db

FLAG = "stale_reference_fill"


def _ts(value) -> datetime:
    return datetime.fromisoformat(str(value))


def audit(database_url: str | None = None, *, apply: bool = False) -> list[dict]:
    engine = db.engine_for(database_url)
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                """select o.demo_trade_id, o.venue_ticker, o.closed_at, o.last_confirmed_at,
                          t.entry_audit
                   from paper_orders o join demo_trades t on t.demo_trade_id = o.demo_trade_id
                   where o.strategy_id = :strategy and o.status = 'filled'
                   order by o.closed_at"""
            ),
            {"strategy": MAKER_STRATEGY_ID},
        ).all()
    limit = float(PAPER_MAX_SOURCE_AGE_SECONDS)
    results = []
    for trade_id, ticker, filled_at, confirmed_at, current in rows:
        gap = (_ts(filled_at) - _ts(confirmed_at)).total_seconds()
        results.append(
            {
                "demo_trade_id": trade_id,
                "ticker": ticker,
                "unconfirmed_seconds_at_fill": round(gap),
                "verdict": "stale" if gap > limit else "fresh",
                "entry_audit_before": current,
            }
        )
    if apply:
        flagged = [r["demo_trade_id"] for r in results if r["verdict"] == "stale"]
        with engine.begin() as connection:
            for trade_id in flagged:
                connection.execute(
                    text("update demo_trades set entry_audit = :flag where demo_trade_id = :id"),
                    {"flag": FLAG, "id": trade_id},
                )
    return results


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="write entry_audit flags")
    parser.add_argument("--database-url", default=None)
    args = parser.parse_args(argv)
    results = audit(args.database_url, apply=args.apply)
    for row in results:
        print(json.dumps(row))
    counts: dict[str, int] = {}
    for row in results:
        counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1
    print(json.dumps({"applied": args.apply, "verdicts": counts}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
