"""The feed must record real decisions and refuse to relabel history as prospective.

The row fixture below is shaped exactly like a captured scored row
(``kalshi_market_ticker`` / ``fair_value.probability`` / ``estimated_net_edge`` /
allowances / ``evaluated_contracts``), but its values are synthetic: it exercises the
mapping and the guards, and it is never evidence about a market.
"""

from datetime import UTC, datetime
from decimal import Decimal

from nfr.prospective import ProspectiveLedger
from nfr.prospective_feed import ProspectiveFeed

EPOCH = datetime(2026, 9, 18, 11, 0, tzinfo=UTC)
LEDGER_NOW = datetime(2026, 9, 18, 12, 5, tzinfo=UTC)


def scored_row(**overrides):
    row = {
        "timestamp": "2026-09-18T12:00:00+00:00",
        "decision": "TRADE_CANDIDATE",
        "research_decision": "RESEARCH_CANDIDATE",
        "research_reasons": [],
        "reasons": [],
        "fair_value": {
            "probability": "0.5340000000",
            "valid": True,
            "reason": None,
            "method": "proportional-v1/equal-fresh-sources",
            "uncertainty": "0.02",
        },
        "best_bid": "0.4700",
        "best_ask": "0.4900",
        "fee_per_contract": "0.0175",
        "raw_edge": "0.0440",
        "estimated_net_edge": "0.0265",
        "required_threshold": "0.005",
        "adverse_selection_allowance": "0.005",
        "latency_allowance": "0.005",
        "model_risk_allowance": "0.01",
        "evaluated_contracts": "10",
        "displayed_participation_capacity_contracts": "50",
        "liquidity_metrics": {"best_level_contracts": "40", "spread_ticks": "1"},
        "strategy_version": "kalshi-baseline-v2",
        "kalshi_market_ticker": "KXNFLSPREAD-26SEP20-BUF2",
        "kalshi_contract_side": "yes",
        "edge_basis": "NET",
        "book_state": "SEQUENCED",
        "decision_id": "dec_1",
        "canonical_event_id": "evt_1",
    }
    row.update(overrides)
    return row


def feed_and_ledger(tmp_path, **kwargs):
    ledger = ProspectiveLedger(tmp_path / "prospective", clock=lambda: LEDGER_NOW)
    return ProspectiveFeed(ledger, EPOCH, **kwargs), ledger


def test_qualifying_row_is_recorded_with_its_decision_time_evidence(tmp_path):
    feed, ledger = feed_and_ledger(tmp_path)
    result = feed.consider(scored_row())
    assert result.recorded is True
    assert result.decision == "qualified"

    decision = ledger.decisions()[0]
    assert decision["provenance"] == "prospective"
    assert decision["market_id"] == "KXNFLSPREAD-26SEP20-BUF2"
    assert decision["selection"] == "YES"
    assert Decimal(decision["fair_probability"]) == Decimal("0.534")
    assert Decimal(decision["executable_price"]) == Decimal("0.49")
    assert Decimal(decision["modeled_fee_per_contract"]) == Decimal("0.0175")
    assert Decimal(decision["latency_allowance"]) == Decimal("0.005")
    assert Decimal(decision["uncertainty_allowance"]) == Decimal("0.01")
    assert Decimal(decision["expected_value_per_contract"]) == Decimal("0.0265")
    assert Decimal(decision["quantity"]) == Decimal(10)
    assert decision["assumed_execution"] == "taker"
    assert decision["strategy_version"] == "kalshi-baseline-v2"
    assert decision["source_observation_ids"] == ["dec_1", "evt_1"]
    assert ledger.performance()["decisions"] == 1


def test_historical_observations_cannot_enter_the_prospective_ledger(tmp_path):
    feed, ledger = feed_and_ledger(tmp_path)
    historical = scored_row(timestamp="2026-09-17T22:21:06.187375+00:00")
    result = feed.consider(historical)
    assert result.recorded is False
    assert "belongs to the replay" in result.reason
    assert ledger.decisions() == []


def test_rejections_are_recorded_with_their_reason_and_no_size(tmp_path):
    feed, ledger = feed_and_ledger(tmp_path)
    unusable = scored_row(
        decision="NO_TRADE",
        research_reasons=["STALE_OR_INVALID_REFERENCE_TIMING"],
        fair_value={
            "probability": "0.7642594884",
            "valid": False,
            "reason": "stale/future external data",
            "uncertainty": "0.02",
        },
        best_ask=None,
        fee_per_contract=None,
        estimated_net_edge=None,
        evaluated_contracts=None,
    )
    result = feed.consider(unusable)
    assert result.recorded is True
    assert result.decision == "rejected"
    assert "stale/future external data" in result.reason
    rejection = ledger.rejections()[0]
    assert Decimal(rejection["quantity"]) == 0
    assert rejection["reason"]
    assert ledger.performance()["rejected"] == 1


def test_missing_cost_evidence_fails_closed_rather_than_qualifying(tmp_path):
    feed, ledger = feed_and_ledger(tmp_path)
    result = feed.consider(scored_row(fee_per_contract=None))
    assert result.decision == "rejected"
    assert "fee evidence unavailable" in result.reason
    assert ledger.open_positions() == []


def test_no_executable_price_fails_closed(tmp_path):
    feed, _ = feed_and_ledger(tmp_path)
    result = feed.consider(scored_row(best_ask=None))
    assert result.decision == "rejected"
    assert "no executable" in result.reason


def test_repeated_observations_in_one_window_do_not_duplicate(tmp_path):
    now = [LEDGER_NOW]
    ledger = ProspectiveLedger(tmp_path / "prospective", clock=lambda: now[0])
    feed = ProspectiveFeed(ledger, EPOCH)
    assert feed.consider(scored_row()).recorded is True
    repeat = feed.consider(scored_row(timestamp="2026-09-18T12:42:00+00:00"))
    assert repeat.recorded is False
    assert "already recorded" in repeat.reason
    assert len(ledger.decisions()) == 1

    now[0] = datetime(2026, 9, 18, 13, 10, tzinfo=UTC)
    later = feed.consider(scored_row(timestamp="2026-09-18T13:05:00+00:00"))
    assert later.recorded is True
    assert len(ledger.decisions()) == 2
