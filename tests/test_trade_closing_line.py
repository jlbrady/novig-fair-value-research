"""Closing-line value of the paper trades themselves (clv-trades-v2)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

from fastapi.testclient import TestClient

from nfr.services.closing_line import evaluate_trade

START = datetime(2026, 11, 15, 18, 0, tzinfo=UTC)


def trade(**overrides):
    values = {
        "entry_price": Decimal("0.40"),
        "entry_fee_per_contract": Decimal("0.0168"),
        "entry_fair_probability": Decimal("0.43"),
        "entry_observed_at": START - timedelta(hours=3),
        "opened_at": START - timedelta(hours=3),
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def obs(minutes_before, fair, ask="0.41", valid=True, ident=None, robust=None):
    return SimpleNamespace(
        observation_id=ident or f"obs-{minutes_before}",
        observed_at=START - timedelta(minutes=minutes_before),
        fair_probability=Decimal(fair),
        market_price=Decimal(ask),
        fee_per_contract=Decimal("0.0168"),
        raw_edge=Decimal(fair) - Decimal(ask),
        allowances={"fair_valid": valid, "robust_fair_probability": robust or fair},
    )


def test_trade_is_scored_at_its_own_fill_against_the_last_valid_pre_start_close():
    recent = [obs(2, "0.30", valid=False), obs(5, "0.45", ask="0.44"), obs(60, "0.41")]

    result = evaluate_trade(
        trade(),
        recent,
        scheduled_start=START,
        now=START + timedelta(hours=1),
        entry_observation=obs(180, "0.43", ask="0.40"),
    )

    assert result["status"] == "closed"
    assert result["close_observation_id"] == "obs-5"
    # 0.45 close fair - 0.40 entry price - 0.0168 fee
    assert Decimal(result["net_clv"]) == Decimal("0.0332")
    assert Decimal(result["fair_move"]) == Decimal("0.02")
    assert Decimal(result["venue_move"]) == Decimal("0.04")


def test_trade_awaits_close_before_start_and_is_censored_without_a_near_start_close():
    pending = evaluate_trade(trade(), [], scheduled_start=START, now=START - timedelta(minutes=1))
    assert pending["status"] == "awaiting_close"

    stale = evaluate_trade(
        trade(), [obs(90, "0.45")], scheduled_start=START, now=START + timedelta(hours=1)
    )
    assert stale["status"] == "censored"
    assert stale["net_clv"] is None


def test_trade_close_uses_the_robust_fair_and_never_the_entry_itself():
    # Bug hunt H1 / M13.
    entry = obs(10, "0.4294", ask="0.40", ident="entry", robust="0.4135")
    scored = evaluate_trade(
        trade(entry_observed_at=entry.observed_at),
        [obs(5, "0.4294", ask="0.40", robust="0.4135"), entry],
        scheduled_start=START,
        now=START + timedelta(hours=1),
        entry_observation=entry,
    )
    assert Decimal(scored["net_clv"]) == Decimal("0.4135") - Decimal("0.40") - Decimal("0.0168")
    assert Decimal(scored["net_clv_proportional"]) == Decimal("0.0126")
    assert Decimal(scored["fair_move"]) == 0

    alone = evaluate_trade(
        trade(entry_observed_at=entry.observed_at),
        [entry],
        scheduled_start=START,
        now=START + timedelta(hours=1),
        entry_observation=entry,
    )
    assert alone["status"] == "censored"


def test_close_never_precedes_the_entry():
    result = evaluate_trade(
        trade(entry_observed_at=START - timedelta(minutes=4)),
        [obs(10, "0.60")],
        scheduled_start=START,
        now=START + timedelta(hours=1),
    )
    assert result["status"] == "censored"


def test_api_serves_trade_report(tmp_path, monkeypatch):
    from nfr.api import routes
    from nfr.api.app import create_app
    from nfr.paper_demo import process_scan_rows
    from nfr.persistence import db
    from tests.test_paper_demo import NOW, qualifying_row

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 't.db'}")
    db.init_db()
    routes._closing_line_cache.clear()
    routes._closing_line_memos.clear()
    routes._closing_line_errors.clear()
    process_scan_rows([qualifying_row(line_source="main")], now=NOW)

    body = TestClient(create_app()).get("/api/v1/evaluation/closing-line/trades").json()
    routes._closing_line_cache.clear()
    routes._closing_line_memos.clear()
    routes._closing_line_errors.clear()

    assert body["methodology_version"] == "clv-trades-v2"
    [item] = body["items"]
    assert item["line_source"] == "main" and item["entry_audit"] == "clean"
    assert set(body["by_strategy_version"]) == {item["strategy_version"]}
    assert body["clean_summary"]["candidates"] == 1
