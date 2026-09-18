"""Maker-fee arithmetic and the official fee-schedule check."""

from decimal import Decimal as D
from pathlib import Path

import pytest

from nfr.config import load_config
from research.maker_arithmetic import (
    MAKER_FORMULA_LINE,
    TAKER_FORMULA_LINE,
    fee_schedule_text,
    maker_fee,
    verify_taker_table,
    viability,
)

SCHEDULE = Path("data/reference/kalshi_fee_schedule.pdf")


def test_published_maker_formula_values():
    assert maker_fee(D("0.50"), D(1)) == D("0.004375")
    assert maker_fee(D("0.51"), D(1)) == D("0.004373")
    assert maker_fee(D("0.50"), D(0)) == D("0.000000")
    assert maker_fee(D("0.50"), D("0.5")) == D("0.002188")
    assert maker_fee(D("0.30"), D(1)) == maker_fee(D("0.70"), D(1))


def test_viability_reports_the_allowance_reduction_a_passive_entry_would_need():
    result = viability(D("0.0172913928296242578071885056"), D("0.004375"), D("0.045"))
    assert result["required_raw_edge"] == "0.049375"
    assert result["shortfall_factor"] == "2.86"
    assert result["affordable_allowance_fraction"] == "0.2870"
    assert result["allowance_reduction_required_percent"] == "71.3"


@pytest.mark.skipif(not SCHEDULE.exists(), reason="official fee schedule not retained here")
def test_retained_schedule_states_both_fee_formulas_and_an_effective_date():
    text = fee_schedule_text(SCHEDULE)
    assert TAKER_FORMULA_LINE in text
    assert MAKER_FORMULA_LINE in text
    assert "Last updated and effective:" in text


@pytest.mark.skipif(not SCHEDULE.exists(), reason="official fee schedule not retained here")
def test_modeled_taker_fee_matches_every_published_schedule_row():
    _, _, strategy = load_config()
    check = verify_taker_table(fee_schedule_text(SCHEDULE), strategy)
    assert check["rows_checked"] == 21
    assert check["mismatches"] == []
