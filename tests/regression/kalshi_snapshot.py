"""Deterministic Kalshi-path outputs for the regression snapshot (not a test module).

``tests/regression/test_kalshi_unchanged.py`` compares these outputs, computed with the current
code, against ``tests/fixtures/kalshi_regression/golden.json``, which was produced by running
this same file against the code **before** the Novig/ProphetX change (commit 5633265):

    git worktree add /tmp/pre 5633265 && cp tests/regression/kalshi_snapshot.py /tmp/pre/
    cd /tmp/pre && .../.venv/bin/python kalshi_snapshot.py > golden.json
"""

from __future__ import annotations

import json
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

NOW = datetime(2026, 12, 5, 18, 0, tzinfo=UTC)


def _quote(market, side, american, now):
    from nfr.domain import Quote

    decimal = (
        Decimal(1) + Decimal(american) / 100
        if american > 0
        else Decimal(1) + Decimal(100) / Decimal(-american)
    )
    return Quote(
        market=market,
        provider="owls_insight",
        source="pinnacle",
        provider_event_id="ev-1",
        side=side,
        odds_decimal=decimal,
        source_timestamp=now,
        received_timestamp=now,
        processed_timestamp=now,
        raw_payload_id="raw-1",
        provider_metadata={"freshness": {"stale": False}},
    )


def census_rows():
    from nfr.config import Risk, Strategy
    from nfr.domain import Event, Market
    from research.board_census import dislocation_rows

    event = Event(
        league="NFL",
        scheduled_start=NOW + timedelta(hours=2),
        home_team="Buffalo Bills",
        away_team="Detroit Lions",
    )
    market = Market(event=event, market_type="SPREAD", strike=Decimal(-3))
    pairs = {market.key: [_quote(market, "HOME", -120, NOW), _quote(market, "AWAY", 110, NOW)]}
    common = {
        "event_ticker": "KXNFLSPREAD-26SEP20BUFDET",
        "floor_strike": "3",
        "strike_type": "greater",
        "occurrence_datetime": (NOW + timedelta(hours=5)).isoformat(),
        "status": "active",
        "yes_bid_dollars": "0.4500",
        "yes_ask_dollars": "0.4800",
        "no_bid_dollars": "0.5200",
        "no_ask_dollars": "0.5500",
        "yes_bid_size_fp": "300.00",
        "yes_ask_size_fp": "250.00",
    }
    kalshi = [
        {
            "ticker": "KXNFLSPREAD-26SEP20BUFDET-BUF3",
            "yes_sub_title": "Buffalo wins by over 3 points",
            "rules_primary": "If Buffalo wins the Detroit vs Buffalo professional football game",
            **common,
        },
        {
            "ticker": "KXNFLSPREAD-26SEP20BUFDET-DET3",
            "yes_sub_title": "Detroit wins by over 3 points",
            "rules_primary": "If Detroit wins the Buffalo vs Detroit professional football game",
            **common,
        },
    ]
    rows = dislocation_rows(
        pairs,
        kalshi,
        NOW,
        Risk(reference_max_age_seconds=120),
        Strategy(),
        {"KXNFLSPREAD": Decimal(1)},
    )
    return rows


def paper_rows():
    from tests.test_paper_demo import qualifying_row

    return [
        qualifying_row(),
        qualifying_row(ask="0.5300"),
        qualifying_row(source_age_seconds="500"),
        qualifying_row(scored_after_receipt=False),
        qualifying_row(fee_per_contract="0.0800"),
        qualifying_row(ask_size_contracts="3"),
    ]


def snapshot() -> dict:
    import os

    from nfr.paper_demo import assess_row, paper_key, process_scan_rows
    from nfr.persistence import db

    paper_now = datetime(2026, 9, 18, 12, 5, tzinfo=UTC)
    rows = paper_rows()
    assessed = [assess_row(row, now=paper_now).as_dict() for row in rows]
    keys = [paper_key(row) for row in rows]
    previous = os.environ.get("DATABASE_URL")
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'snap.db'}"
        os.environ["DATABASE_URL"] = url
        try:
            db.init_db(url)
            for row in rows:
                row["ingested_at"] = "2026-09-18T12:00:01+00:00"
            processed = process_scan_rows(rows, now=paper_now, database_url=url)
        finally:
            if previous is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = previous
    return json.loads(
        json.dumps(
            {
                "census_rows": census_rows(),
                "assess_row": assessed,
                "paper_keys": keys,
                "process_scan_rows": processed,
            },
            sort_keys=True,
            default=str,
        )
    )


if __name__ == "__main__":
    sys.path[:0] = [str(Path.cwd() / "src"), str(Path.cwd())]
    print(json.dumps(snapshot(), indent=1, sort_keys=True))
