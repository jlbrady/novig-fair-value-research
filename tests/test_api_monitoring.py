"""The monitoring endpoint must tell the truth about a system that has not run yet."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from nfr.api.app import create_app
from nfr.persistence import db
from nfr.prospective import ProspectiveLedger
from nfr.prospective_feed import ProspectiveFeed

RUNNER_KEYS = {"owls", "kalshi_rest", "websocket"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'api.db'}")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    db.init_db()
    with TestClient(create_app()) as test_client:
        yield test_client


def scored_row(timestamp="2026-09-18T12:00:00+00:00"):
    return {
        "timestamp": timestamp,
        "decision": "TRADE_CANDIDATE",
        "research_reasons": [],
        "fair_value": {"probability": "0.534", "valid": True, "uncertainty": "0.02"},
        "best_bid": "0.4700",
        "best_ask": "0.4900",
        "fee_per_contract": "0.0175",
        "estimated_net_edge": "0.0265",
        "required_threshold": "0.005",
        "latency_allowance": "0.005",
        "model_risk_allowance": "0.01",
        "evaluated_contracts": "10",
        "strategy_version": "kalshi-baseline-v2",
        "kalshi_market_ticker": "KXNFLSPREAD-26SEP20-BUF2",
        "kalshi_contract_side": "yes",
        "decision_id": "dec_1",
    }


def test_monitoring_reports_an_unrun_system_honestly(client):
    runner = client.get("/api/v1/monitoring").json()["runner"]
    assert runner["status"] == "never_started"
    assert runner["stale"] is False
    assert runner["interval_seconds"] == 60
    assert runner["last_success_at"] is None
    assert runner["heartbeat_age_seconds"] is None
    assert set(runner["budget"]["limits"]) == RUNNER_KEYS
    assert runner["budget"]["spent"] == dict.fromkeys(RUNNER_KEYS, 0)
    assert runner["budget"]["remaining"] == runner["budget"]["limits"]


def test_monitoring_reports_an_empty_prospective_ledger_as_zero(client):
    body = client.get("/api/v1/monitoring").json()
    prospective = body["prospective"]
    # Bug hunt M11: an unused ledger says so, so its zeros are never shown as P&L.
    assert prospective.pop("in_use") is False
    assert "runner's paper P&L" in prospective.pop("source")
    assert prospective == {
        "decisions": 0,
        "rejected": 0,
        "open": 0,
        "settled": 0,
        "unfilled": 0,
        "uncertain_fills": 0,
        "realized_net_pnl": "0",
        "max_drawdown": "0",
        "realized_by_strategy_version": {},
        "recent_decisions": [],
    }
    assert body["generated_at"].endswith("Z")


def test_monitoring_passes_through_runner_state_budget_and_paper_results(client, tmp_path):
    data_dir = tmp_path / "data"
    state_dir = data_dir / "runner" / "live"
    state_dir.mkdir(parents=True)
    stale_at = (datetime.now(tz=UTC) - timedelta(hours=2)).isoformat().replace("+00:00", "Z")
    (state_dir / "state.json").write_text(
        json.dumps(
            {
                "status": "running",
                "updated_at": stale_at,
                "last_heartbeat_at": stale_at,
                "last_success_at": "2026-09-18T09:00:00Z",
                "cycles": [
                    {
                        "window_key": "w1-c2",
                        "ok": False,
                        "error": "RuntimeError: provider backup failed",
                        "finished_at": "2026-09-18T09:05:00Z",
                    }
                ],
                "cycles_completed": 12,
                "cycles_failed": 1,
                "consecutive_failures": 0,
                "stop_requested": False,
            }
        )
    )
    (state_dir / "heartbeat.json").write_text(
        json.dumps(
            {
                "status": "running",
                "updated_at": stale_at,
                "last_success_at": "2026-09-18T09:00:00Z",
                "stale_after_seconds": 600,
                "cycles_completed": 12,
                "cycles_failed": 1,
                "consecutive_failures": 0,
            }
        )
    )
    (state_dir / "budget.json").write_text(
        json.dumps(
            {
                "limits": {"owls": 30, "kalshi_rest": 40, "websocket": 1},
                "spent": {"owls": 7, "kalshi_rest": 3, "websocket": 1},
                "window_started_at": 1_789_723_600.0,
                "window_seconds": 21600,
                "rollovers": 2,
            }
        )
    )

    ledger = ProspectiveLedger(
        data_dir / "prospective", clock=lambda: datetime(2026, 9, 18, 12, 5, tzinfo=UTC)
    )
    feed = ProspectiveFeed(ledger, datetime(2026, 9, 18, 11, 0, tzinfo=UTC))
    assert feed.consider(scored_row()).recorded is True
    ledger.record_fill(
        decision_key=feed.decision_key(scored_row(), None), status="filled", quantity="10"
    )

    body = client.get("/api/v1/monitoring").json()
    runner = body["runner"]
    assert runner["status"] == "running"
    assert runner["stale"] is True  # a live claim with a two-hour-old heartbeat
    assert runner["heartbeat_age_seconds"] > 600
    assert runner["stale_after_seconds"] == 600
    assert runner["last_success_at"] == "2026-09-18T09:00:00Z"
    assert runner["last_failure_at"] == "2026-09-18T09:05:00Z"
    assert runner["last_failure"] == "RuntimeError: provider backup failed"
    assert runner["cycles_completed"] == 12
    assert runner["budget"]["spent"] == {"owls": 7, "kalshi_rest": 3, "websocket": 1}
    assert runner["budget"]["remaining"] == {"owls": 23, "kalshi_rest": 37, "websocket": 0}
    assert runner["budget"]["window_seconds"] == 21600
    assert runner["budget"]["next_window_at"] is not None
    assert runner["budget"]["rollovers"] == 2

    assert body["prospective"]["decisions"] == 1
    assert body["prospective"]["open"] == 1
    assert body["prospective"]["settled"] == 0
    assert Decimal(body["prospective"]["realized_net_pnl"]) == 0
    assert body["prospective"]["recent_decisions"][0]["decision"] == "qualified"


def test_a_finished_run_is_not_reported_as_stale(client, tmp_path):
    state_dir = tmp_path / "data" / "runner" / "live"
    state_dir.mkdir(parents=True)
    fresh = datetime.now(tz=UTC).isoformat().replace("+00:00", "Z")
    (state_dir / "heartbeat.json").write_text(
        json.dumps(
            {
                "status": "completed",
                "updated_at": fresh,
                "stale_after_seconds": 600,
                "cycles_completed": 3,
            }
        )
    )
    runner = client.get("/api/v1/monitoring").json()["runner"]
    assert runner["status"] == "completed"
    assert runner["stale"] is False
