"""Outcome-calibration joins and scoring, offline."""

from decimal import Decimal as D

import pytest

from research.outcome_calibration import (
    aggregate,
    allowance_power,
    brier,
    last_pregame_references,
    log_loss,
    side_outcome,
)


def row(timestamp, ticker, side, probability, edge="0.001", scheduled_start="2026-09-17T23:40:00Z"):
    return {
        "timestamp": timestamp,
        "kalshi_market_ticker": ticker,
        "kalshi_contract_side": side,
        "conditional_binary_edge": edge,
        "best_bid": "0.5000",
        "best_ask": "0.5100",
        "mapping": {"market": {"event": {"scheduled_start": scheduled_start}}},
        "fair_value": {"probability": probability},
    }


def test_brier_and_log_loss_known_values():
    assert brier(D("0.6"), 1) == D("0.16")
    assert brier(D("0.6"), 0) == D("0.36")
    assert float(log_loss(D("0.5"), 1)) == pytest.approx(0.693147, abs=1e-6)
    assert log_loss(D("1.0"), 1) < D("1e-5")  # clipped at the fee granularity


def test_side_outcome_follows_the_venue_result():
    assert side_outcome("yes", "yes") == 1
    assert side_outcome("yes", "no") == 0
    assert side_outcome("no", "no") == 1
    assert side_outcome("", "yes") is None


def test_last_pregame_reference_uses_the_latest_valid_pregame_row():
    rows = [
        row("2026-09-17T23:10:00+00:00", "TICK", "yes", "0.51"),
        row("2026-09-17T23:39:00+00:00", "TICK", "yes", "0.55"),
        row("2026-09-17T23:45:00+00:00", "TICK", "yes", "0.90"),  # in play, excluded
        row("2026-09-17T23:38:00+00:00", "TICK", "yes", "0.99", edge=None),  # stale, excluded
    ]
    reference = last_pregame_references(rows)[("TICK", "yes")]
    assert reference["probability"] == "0.55"
    assert reference["seconds_before_start"] == "60.0"


def test_aggregate_and_power_floor():
    scored = [
        {"brier": "0.16", "log_loss": "0.51"},
        {"brier": "0.04", "log_loss": "0.20"},
    ]
    summary = aggregate(scored)
    assert summary["sides"] == 2
    assert summary["brier"] == "0.10"
    power = allowance_power()
    assert power["0.045"] == 475
    assert power["0.02"] == 2401
    assert power["0.005"] == 38416
