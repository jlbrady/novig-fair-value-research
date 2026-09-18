"""The prospective ledger must be protected from contamination and invention."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from nfr.prospective import LedgerError, ProspectiveLedger, summarise

DECIDED = datetime(2026, 9, 18, 12, 0, tzinfo=UTC)


def decision(**overrides):
    record = {
        "decided_at": DECIDED.isoformat(),
        "decision_key": "nfl|KXNFLSPREAD-26SEP20|HOME|spread-2.5|m1.0",
        "market_id": "KXNFLSPREAD-26SEP20-BUF2",
        "selection": "HOME",
        "strategy_id": "owls-pinnacle-spread",
        "strategy_version": "m1.0",
        "fair_probability": "0.5340",
        "executable_price": "0.4900",
        "modeled_fee_per_contract": "0.0175",
        "latency_allowance": "0.0050",
        "uncertainty_allowance": "0.0200",
        "expected_value_per_contract": "0.0265",
        "decision": "qualified",
        "reason": "raw edge cleared fee plus allowances",
        "assumed_execution": "taker",
        "quantity": "10",
        "source_observation_ids": ["obs_1", "obs_2"],
    }
    record.update(overrides)
    return record


def ledger_at(tmp_path, when=DECIDED + timedelta(minutes=1)):
    return ProspectiveLedger(tmp_path, clock=lambda: when)


def test_decision_is_persisted_and_repeat_observations_do_not_duplicate(tmp_path):
    ledger = ledger_at(tmp_path)
    ledger.record_decision(**decision())
    assert len(ledger.decisions()) == 1
    assert ledger.decisions()[0]["provenance"] == "prospective"
    with pytest.raises(LedgerError, match="already recorded"):
        ledger.record_decision(**decision())  # same proposition/strategy/window again
    assert len(ledger.decisions()) == 1


@pytest.mark.parametrize("provenance", ["replay", "synthetic", "backtest"])
def test_non_prospective_evidence_is_refused(tmp_path, provenance):
    ledger = ledger_at(tmp_path)
    with pytest.raises(LedgerError, match="only accepts"):
        ledger.record_decision(**decision(provenance=provenance))


def test_qualified_decision_needs_positive_size_and_edge(tmp_path):
    ledger = ledger_at(tmp_path)
    with pytest.raises(LedgerError, match="positive quantity and positive expected value"):
        ledger.record_decision(**decision(expected_value_per_contract="-0.0100"))
    with pytest.raises(LedgerError, match="positive quantity and positive expected value"):
        ledger.record_decision(**decision(decision_key="k2", quantity="0"))


def test_future_decisions_are_refused(tmp_path):
    ledger = ledger_at(tmp_path, when=DECIDED)
    with pytest.raises(LedgerError, match="cannot.*use information"):
        ledger.record_decision(**decision(decided_at=(DECIDED + timedelta(minutes=5)).isoformat()))


def test_maker_fill_is_not_assumed_from_a_touched_price(tmp_path):
    ledger = ledger_at(tmp_path)
    ledger.record_decision(**decision(assumed_execution="maker"))
    with pytest.raises(LedgerError, match="needs explicit evidence"):
        ledger.record_fill(decision_key=decision()["decision_key"], status="filled", quantity="10")
    ledger.record_fill(
        decision_key=decision()["decision_key"],
        status="uncertain",
        quantity="10",
        note="queue position unknown; price traded through but no evidence of our fill",
    )
    position = ledger.positions()[0]
    assert position.fill_status == "uncertain"
    assert position.filled_quantity == 0  # uncertain is not a fill
    assert ledger.open_positions() == []


def test_rejections_are_recorded_and_cannot_be_filled(tmp_path):
    ledger = ledger_at(tmp_path)
    ledger.record_decision(
        **decision(
            decision="rejected",
            reason="raw edge 0.0080 below the 0.055 requirement",
            expected_value_per_contract="-0.0300",
            quantity="0",
        )
    )
    assert len(ledger.rejections()) == 1
    assert ledger.rejections()[0]["reason"].startswith("raw edge 0.0080")
    with pytest.raises(LedgerError, match="rejected decision cannot be filled"):
        ledger.record_fill(decision_key=decision()["decision_key"], status="filled", quantity="1")


def test_fill_size_cannot_exceed_the_authorised_decision(tmp_path):
    ledger = ledger_at(tmp_path)
    ledger.record_decision(**decision(quantity="5"))
    ledger.record_fill(decision_key=decision()["decision_key"], status="filled", quantity="3")
    with pytest.raises(LedgerError, match="exceeds"):
        ledger.record_fill(decision_key=decision()["decision_key"], status="filled", quantity="3")


def test_settlement_computes_realized_pl_and_performance(tmp_path):
    ledger = ledger_at(tmp_path)
    key = decision()["decision_key"]
    ledger.record_decision(**decision(quantity="10"))
    ledger.record_fill(
        decision_key=key, status="filled", quantity="10", filled_at=DECIDED.isoformat()
    )
    assert len(ledger.open_positions()) == 1

    settled_at = DECIDED + timedelta(days=2)
    settlement = ledger.settle(
        decision_key=key, settlement_price="1.0", settled_at=settled_at.isoformat()
    )
    # 10 contracts: payout 10.00 - stake 4.90 - fees 0.175
    assert Decimal(settlement["realized_net_pnl"]) == Decimal("4.925")
    assert ledger.open_positions() == []
    with pytest.raises(LedgerError, match="already settled"):
        ledger.settle(decision_key=key, settlement_price="1.0")

    performance = ledger.performance()
    assert performance["settled"] == 1
    assert performance["open"] == 0
    assert Decimal(performance["realized_net_pnl"]) == Decimal("4.925")
    by_version = performance["realized_by_strategy_version"]
    assert Decimal(by_version["owls-pinnacle-spread@m1.0"]) == Decimal("4.925")
    assert Decimal(performance["max_drawdown"]) == 0


def test_unfilled_and_out_of_order_settlement_are_refused(tmp_path):
    ledger = ledger_at(tmp_path)
    key = decision()["decision_key"]
    ledger.record_decision(**decision())
    with pytest.raises(LedgerError, match="nothing was filled"):
        ledger.settle(decision_key=key, settlement_price="1.0")
    ledger.record_fill(decision_key=key, status="filled", quantity="10")
    with pytest.raises(LedgerError, match="precedes the decision"):
        ledger.settle(
            decision_key=key,
            settlement_price="1.0",
            settled_at=(DECIDED - timedelta(minutes=1)).isoformat(),
        )


def test_summary_reports_zero_activity_honestly(tmp_path):
    ledger = ledger_at(tmp_path)
    summary = summarise(ledger)
    assert summary["performance"]["decisions"] == 0
    assert summary["performance"]["realized_net_pnl"] == "0"
    assert summary["recent_decisions"] == []
