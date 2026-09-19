from datetime import UTC, datetime, timedelta
from decimal import Decimal

from research.cycle9_feasibility import (
    edge_gap,
    fee_only_bound,
    required_raw_edge,
    responsiveness,
)


def row(second, odds="-105", bid="0.49", ask="0.50", state="READY"):
    stamp = f"2026-09-17T23:00:{second:02d}Z"
    return {
        "timestamp": stamp,
        "kalshi_market_ticker": "TEST",
        "kalshi_contract_side": "yes",
        "best_bid": bid,
        "best_ask": ask,
        "book_state": state,
        "market_status": "active",
        "fee_per_contract": "0.02",
        "latency_allowance": "0.005",
        "adverse_selection_allowance": "0.005",
        "model_risk_allowance": "0.01",
        "required_threshold": "0.005",
        "conditional_binary_edge": "-0.01",
        "fair_value": {
            "uncertainty": "0.02",
            "quotes": [{"raw_odds": odds, "odds_decimal": "1.95"}],
        },
    }


def test_required_raw_edge_includes_fee_allowances_and_threshold():
    assert required_raw_edge(row(0)) == Decimal("0.065")


def test_edge_gap_reports_shortfall_against_best_observed():
    records = [row(0), row(1)]
    records[0]["conditional_binary_edge"] = "-0.01"
    records[1]["conditional_binary_edge"] = "0.002"
    gap = edge_gap(records)["TEST|yes"]
    assert gap["required_raw_edge"] == "0.065"
    assert gap["best_observed_raw_edge"] == "0.002"
    assert gap["shortfall"] == "0.063"


def test_responsiveness_detects_book_change_after_source_move():
    records = [
        row(0, odds="-105"),
        row(1, odds="-106"),
        row(3, odds="-106", bid="0.49", ask="0.51"),
    ]
    result = responsiveness(records)
    assert result["source_change_events"] == 1
    assert result["events_with_book_change_within_300s"] == 1
    assert result["events"][0]["book_latency_seconds"] == 2


def test_responsiveness_ignores_unready_books_and_static_best_level():
    records = [
        row(0, odds="-105"),
        row(1, odds="-106"),
        row(3, odds="-106", bid=None, ask=None, state="INITIALIZING"),
    ]
    result = responsiveness(records)
    assert result["source_change_events"] == 1
    assert result["events_with_book_change_within_300s"] == 0


def bound_row(league, edge, fee, price_age_seconds=30, stale=False, valid=True):
    stamp = datetime(2026, 9, 17, 23, 0, tzinfo=UTC)
    return {
        "timestamp": stamp.isoformat(),
        "canonical_market": {"event": {"league": league}},
        "research_reasons": ["STALE_OR_INVALID_REFERENCE_TIMING"] if stale else [],
        "conditional_binary_edge": edge,
        "fee_per_contract": fee,
        "fair_value": {
            "valid": valid,
            "quotes": [
                {"source_timestamp": (stamp - timedelta(seconds=price_age_seconds)).isoformat()}
            ],
        },
    }


def test_fee_only_bound_separates_refresh_gate_from_price_clock():
    records = [
        bound_row("MLB", "0.004", "0.01", price_age_seconds=600),
        bound_row("MLB", "0.002", "0.01"),
        bound_row("MLB", "0.02", "0.01", stale=True),
        bound_row("MLB", "-0.001", "0.01", valid=False),
    ]
    subsets = fee_only_bound(records)["subsets"]
    refresh = subsets["refresh_gate"]["MLB"]
    assert refresh["fresh_rows"] == 2
    assert refresh["best_raw_edge"] == "0.004"
    assert refresh["edge_minus_fee_per_contract"] == "-0.006"
    assert refresh["fee_only_ratio"] == "2.5"
    two_clock = subsets["two_clock"]["MLB"]
    assert two_clock["fresh_rows"] == 1
    assert two_clock["best_raw_edge"] == "0.002"
    assert two_clock["edge_minus_fee_per_contract"] == "-0.008"


def test_fee_only_bound_reports_no_ratio_when_best_edge_is_negative():
    entry = fee_only_bound([bound_row("MLB", "-0.0028078", "0.01")])["subsets"]["refresh_gate"][
        "MLB"
    ]
    assert entry["best_raw_edge"] == "-0.0028078"
    assert entry["fee_only_ratio"] is None


def test_distribution_monitor_flags_implausible_rows():

    from research.distribution_monitor import monitor

    rows = [
        {
            "kalshi_ticker": "T",
            "side": "HOME",
            "received_at": "2026-09-18T00:00:00Z",
            "league": "MLB",
            "market_type": "MONEY",
            "fair_probability": "0.50",
            "raw_edge": "0.01",
            "net_edge": "-0.05",
        },
        {
            "kalshi_ticker": "U",
            "side": "HOME",
            "received_at": "2026-09-18T00:00:00Z",
            "league": "MLB",
            "market_type": "MONEY",
            "fair_probability": "1.4",
            "raw_edge": "0.40",
            "net_edge": "0.02",
        },
    ]
    summary, warnings = monitor(rows)
    assert summary["rows"] == 2
    assert summary["positive_raw_edges"] == 2
    assert summary["net_positive_rows"] == 1
    joined = " | ".join(warnings)
    assert "out of range" in joined
    assert "implausible raw edge" in joined
    assert "net-positive row" in joined


def test_distribution_monitor_is_quiet_on_clean_rows():
    from research.distribution_monitor import monitor

    rows = [
        {
            "kalshi_ticker": "T",
            "side": "HOME",
            "received_at": "2026-09-18T00:00:00Z",
            "league": "MLB",
            "market_type": "MONEY",
            "fair_probability": "0.42",
            "raw_edge": "-0.01",
            "net_edge": "-0.07",
        },
    ]
    _summary, warnings = monitor(rows)
    assert warnings == []
