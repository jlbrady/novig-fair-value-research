"""Research explorer rows (owner, 2026-12-10): every scored bet, own and backfill, re-cuttable."""

import json
import statistics
import time
from collections import defaultdict
from datetime import UTC, datetime

import pytest

from nfr.services import closing_line, research_explorer
from tests.test_paper_research import NOW as SCAN_NOW
from tests.test_paper_research import store  # noqa: F401  (fixture)

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def own(strategy, event, status="closed", clv="0.01", league="NHL", trade_status="won", **extra):
    return {
        "strategy_id": strategy,
        "event_id": event,
        "status": status,
        "net_clv": clv if status == "closed" else None,
        "net_clv_proportional": clv if status == "closed" else None,
        "league": league,
        "market_type": "MONEY",
        "venue": "novig",
        "entry_ask": "0.45",
        "entry_lead_minutes": "90.5",
        "trade_status": trade_status,
        "realized_net_pnl": "9.10",
        **extra,
    }


def backfill(strategy, event, status="closed", clv="-0.02", league="NCAAB", **extra):
    return {
        "strategy_id": strategy,
        "event_id": event,
        "status": status,
        "net_clv": clv if status == "closed" else None,
        "net_clv_proportional": "-0.01" if status == "closed" else None,
        "league": league,
        "market_type": "TOTAL",
        "venue": "prophetx",
        "entry_price": "0.5200",
        "scheduled_start": "2026-12-05T00:00:00+00:00",
        "entered_at": "2026-12-04T22:00:00+00:00",
        "integrity_flag": None,
        "excluded": None,
        **extra,
    }


@pytest.fixture
def fake(monkeypatch, tmp_path):
    items = [
        own("ssd-paper-ev-best", "e1", clv="0.02"),
        own("ssd-paper-ev-best", "e1", clv="0.00", trade_status="open"),
        own("ssd-paper-ev-best", "e2", status="awaiting_close"),
        own("ssd-paper-ev", "e3", status="censored"),
    ]
    research = [own("ssd-paper-steam", "e2", clv="-0.01", league="NBA")]

    def trade_report(**kwargs):
        assert kwargs["venue"] == "all" and kwargs["with_research_items"] is True
        return {"methodology_version": "clv-trades-v3", "items": items, "research_items": research}

    monkeypatch.setattr(closing_line, "trade_report", trade_report)
    monkeypatch.setattr(
        closing_line, "research_replay", lambda: {"generated_at": "2026-12-10T09:51:00+00:00"}
    )
    path = tmp_path / "research_replay_trades.jsonl"
    lines = [
        backfill("ssd-paper-ev-best", "e1"),
        backfill("ssd-paper-ev-best", "e4", clv="0.03", league="NHL"),
        backfill("ssd-paper-ev-best", "e5", excluded="implausible_close_move", clv="0.43"),
        backfill("ssd-paper-ev-best", "e6", integrity_flag="wrong_game_mapping", clv="0.40"),
        backfill("ssd-paper-steam", "e7", status="censored"),
        backfill("ssd-paper-steam", "e8", status="awaiting_close"),
    ]
    path.write_text("\n".join(json.dumps(line) for line in lines) + "\n")
    return path


def test_rows_are_closed_valid_bets_with_their_league_market_and_book(fake):
    result = research_explorer.explorer(now=NOW, replay_path=fake)
    columns = result["columns"]
    rows = [dict(zip(columns, row, strict=True)) for row in result["rows"]]

    assert [(r["strategy_id"], r["source"]) for r in rows] == [
        ("ssd-paper-ev-best", "own"),
        ("ssd-paper-ev-best", "own"),
        ("ssd-paper-steam", "own"),
        ("ssd-paper-ev-best", "backfill"),
        ("ssd-paper-ev-best", "backfill"),
    ]
    first = rows[0]
    assert first["league"] == "NHL" and first["market_type"] == "MONEY"
    assert first["venue"] == "novig" and first["price"] == 0.45
    assert first["lead_minutes"] == 90.5 and first["net_clv"] == 0.02
    assert first["net_pnl"] == 9.1
    assert rows[1]["net_pnl"] is None  # not settled yet: no P&L
    # The same game shares one index across sources, so per-game means group correctly.
    assert rows[0]["event"] == rows[1]["event"] == rows[3]["event"]
    assert rows[3]["lead_minutes"] == 120.0 and rows[3]["net_pnl"] is None
    assert result["events"] == 3  # e1, e2, e4: nothing from excluded or unscored bets
    # Bad data stays out of every figure (0.43 and 0.40 closes) and is counted, not hidden.
    assert max(r["net_clv"] for r in rows) == 0.03
    assert result["counts"]["ssd-paper-ev-best"]["backfill"] == {"closed": 2, "excluded": 2}
    assert result["counts"]["ssd-paper-ev-best"]["own"] == {"closed": 2, "awaiting_close": 1}
    assert result["counts"]["ssd-paper-ev"]["own"] == {"censored": 1}
    assert result["counts"]["ssd-paper-steam"]["backfill"] == {
        "censored": 1,
        "awaiting_close": 1,
    }
    assert result["replay_generated_at"] == "2026-12-10T09:51:00+00:00"


def test_no_replay_file_still_serves_own_bets(fake, tmp_path):
    result = research_explorer.explorer(now=NOW, replay_path=tmp_path / "missing.jsonl")
    assert {row[1] for row in result["rows"]} == {"own"}


def test_rows_reproduce_the_report_figure_per_game(fake):
    # The explorer's whole point: any subset re-aggregates like the report (mean of game means).
    result = research_explorer.explorer(now=NOW, replay_path=fake)
    columns = result["columns"]
    games = defaultdict(list)
    for row in result["rows"]:
        r = dict(zip(columns, row, strict=True))
        if r["strategy_id"] == "ssd-paper-ev-best" and r["source"] == "own":
            games[r["event"]].append(r["net_clv"])
    assert statistics.mean(statistics.mean(v) for v in games.values()) == pytest.approx(0.01)


def test_trade_report_returns_research_items_only_when_asked(store):  # noqa: F811
    report = closing_line.trade_report(environment="all", venue="all", now=SCAN_NOW)
    assert "research_items" not in report
    report = closing_line.trade_report(
        environment="all", venue="all", now=SCAN_NOW, with_research_items=True
    )
    assert report["research_items"] == []


def test_route_serves_the_explorer(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from nfr.api import routes
    from nfr.api.app import create_app
    from nfr.persistence import db

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'api.db'}")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    db.init_db()
    monkeypatch.setattr(
        research_explorer,
        "explorer",
        lambda **kwargs: {
            "methodology_version": research_explorer.EXPLORER_VERSION,
            "clv_methodology_version": "clv-trades-v3",
            "generated_at": NOW.isoformat(),
            "environment": kwargs["environment"],
            "min_events_for_evidence": 30,
            "columns": list(research_explorer.COLUMNS),
            "events": 1,
            "rows": [
                [
                    "ssd-paper-ev-best",
                    "own",
                    0,
                    "NHL",
                    "MONEY",
                    "novig",
                    0.45,
                    90.5,
                    0.02,
                    0.02,
                    None,
                ]
            ],
            "counts": {"ssd-paper-ev-best": {"own": {"closed": 1}}},
        },
    )
    with routes._closing_line_lock:
        for key in [k for k in routes._closing_line_cache if k[0] == "explorer"]:
            del routes._closing_line_cache[key]
    with TestClient(create_app()) as client:
        for _ in range(50):
            response = client.get("/api/v1/research/explorer?environment=live")
            if response.status_code == 200:
                break
            time.sleep(0.1)
    assert response.status_code == 200
    body = response.json()
    assert body["rows"][0][3] == "NHL" and body["environment"] == "live"
    hit = routes._closing_line_cache[("explorer", "live")]
    assert hit[0] - time.monotonic() > routes.CLOSING_LINE_TTL_SECONDS  # the 10-minute cache
