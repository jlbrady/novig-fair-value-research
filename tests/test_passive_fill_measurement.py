"""Passive/maker framing: documented fee formula, allowance arithmetic, fill evidence."""

import json
from decimal import Decimal
from decimal import InvalidOperation as DecimalError

import pytest

from research.passive_fill_measurement import (
    EvidenceMissing,
    allowance_components,
    allowance_power,
    allowance_total,
    main,
    maker_fee_per_contract,
    maker_regime,
    passive_fill_evidence,
)


def trade(price, taker_side, when, count="10.00", ticker="KXTEST"):
    return {
        "ticker": ticker,
        "no_price_dollars": price,
        "taker_outcome_side": taker_side,
        "count_fp": count,
        "created_time": when,
    }


def write_trades(path, records):
    path.write_text("\n".join(json.dumps(record) for record in records) + "\n")
    return path


def test_allowance_stack_is_read_from_configuration():
    components = allowance_components()
    assert components == {
        "uncertainty_floor": Decimal("0.02"),
        "model_risk": Decimal("0.01"),
        "latency": Decimal("0.005"),
        "adverse_selection": Decimal("0.005"),
        "required_net_edge": Decimal("0.005"),
    }
    assert allowance_total() == Decimal("0.045")


def test_maker_fee_uses_the_documented_coefficient():
    # 0.0175 x 1 x 0.5 x 0.5 = 0.004375, a quarter of the 0.0175 taker fee
    assert maker_fee_per_contract("0.50", 1) == Decimal("0.004375")
    assert maker_fee_per_contract("0.50", 0.5) == Decimal("0.002188")
    assert maker_fee_per_contract("0.50", 0) == Decimal("0.000000")
    # 0.0175 x 0.51 x 0.49 = 0.00437325, rounded up to the venue's six-decimal granularity
    assert maker_fee_per_contract("0.51", 1) == Decimal("0.004374")
    with pytest.raises(DecimalError):
        maker_fee_per_contract("1.00", 1)
    with pytest.raises(DecimalError):
        maker_fee_per_contract("0.50", -1)


def test_maker_fee_never_exceeds_a_quarter_of_the_taker_fee():
    for price in ("0.10", "0.30", "0.50", "0.70", "0.90"):
        taker = (Decimal(".07") * Decimal(price) * (1 - Decimal(price))).quantize(
            Decimal(".000001")
        )
        assert maker_fee_per_contract(price, 1) <= taker / 4 + Decimal(".000001")


def test_regime_reports_required_edge_and_stack_reduction():
    regime = maker_regime("0.50", 1, "0.5172913928296242578071885058", 1)
    assert Decimal(regime["raw_edge_at_passive_price"]) == Decimal("0.0172913928296242578071885058")
    assert Decimal(regime["required_raw_edge"]) == Decimal("0.049375")
    assert Decimal(regime["net_per_contract_after_allowances"]) < 0
    assert Decimal(regime["net_per_contract_before_allowances"]) > 0
    assert Decimal(regime["allowance_reduction_required_percent"]) == Decimal("71.3")


def test_zero_fee_bound_still_fails_the_allowance_stack():
    regime = maker_regime("0.50", 1, "0.5172913928296242578071885058", 0)
    assert regime["maker_fee_per_contract"] == "0.000000"
    assert Decimal(regime["net_per_contract_after_allowances"]) < 0
    assert Decimal(regime["shortfall_factor"]) > 2


def test_passive_fill_evidence_classifies_only_yes_taker_prints(tmp_path):
    log = write_trades(
        tmp_path / "trades.jsonl",
        [
            trade("0.5000", "yes", "2026-09-17T23:55:00Z", "100.00"),
            trade("0.4900", "yes", "2026-09-17T23:56:00Z", "5.00"),
            # the NO buy is the aggressor here: the resting order at 0.50 did not fill
            trade("0.5000", "no", "2026-09-17T23:57:00Z", "7.00"),
            # above the passive price, another ticker and outside the window are ignored
            trade("0.5100", "yes", "2026-09-17T23:58:00Z", "9.00"),
            trade("0.5000", "yes", "2026-09-17T23:59:00Z", "11.00", ticker="OTHER"),
            trade("0.5000", "yes", "2026-09-18T00:20:00Z", "13.00"),
        ],
    )
    evidence = passive_fill_evidence(
        log,
        "KXTEST",
        "2026-09-17T23:54:25Z",
        "2026-09-18T00:15:00Z",
        "0.50",
        Decimal("0.5173"),
        Decimal("0.004375"),
    )
    assert evidence["trades_in_window"] == 4
    assert evidence["fill_trades"] == 2
    assert evidence["fill_contracts"] == "105.00"
    assert evidence["aggressor_no_buy_trades"] == 1
    assert evidence["aggressor_no_buy_contracts"] == "7.00"
    assert Decimal(evidence["net_per_contract_before_allowances"]) > 0


def test_allowance_power_is_a_conservative_sample_requirement():
    assert allowance_power("0.02", z="1.96") == 2402
    assert allowance_power("0.02", z=2) == 2501
    assert allowance_power("0.01", z=2) == 10001
    assert allowance_power("0.02") > allowance_power("0.045")
    with pytest.raises(ValueError):
        allowance_power("0")


def test_main_writes_artifact_from_saved_evidence(tmp_path):
    out = tmp_path / "passive.json"
    try:
        main(out=out)
    except EvidenceMissing as missing:
        # The saved evidence lives under git-ignored data/derived/, so a clean checkout or CI
        # cannot reproduce it. Skip visibly instead of failing on absent local artifacts.
        pytest.skip(f"local research evidence not present: {missing}")
    result = json.loads(out.read_text())
    assert result["allowance_stack_total"] == "0.045"
    assert result["fee_basis"]["maker_fee_formula"].startswith("round up(M x 0.0175")
    assert result["conservative_bound"]["shortfall_factor"] == "2.86"
    # both the fee-paying and the zero-fee bounds fail the allowance stack
    for regime in result["regimes"].values():
        assert Decimal(regime["net_per_contract_after_allowances"]) < 0
