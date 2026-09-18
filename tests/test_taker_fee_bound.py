"""The decisive arithmetic: can a zero allowance stack rescue the taker framing?"""

from decimal import Decimal as D
from pathlib import Path

import pytest

from research.taker_fee_bound import best_measured_reference, fee_at


def test_fee_matches_the_documented_quadratic_model_at_reviewed_multipliers():
    assert fee_at(D("0.51"), 1) == D("0.017493")
    assert fee_at(D("0.50"), 1) == D("0.017500")
    assert fee_at(D("0.50"), D("0.5")) == D("0.008750")


def test_fee_bound_is_symmetric_in_price():
    assert fee_at(D("0.30"), 1) == fee_at(D("0.70"), 1)


@pytest.mark.skipif(
    not Path("data/derived/alt_line_coverage.json").exists(),
    reason="coverage artifact is produced by a capture replay and is not in this checkout",
)
def test_best_measured_reference_is_the_recovered_alternate_line_move():
    best = best_measured_reference()
    assert best["ticker"] == "KXNFLSPREAD-26SEP17DETBUF-BUF6"
    assert best["strike"] == "-5.5"
    assert best["line_source"] == "alternate"
    assert abs(best["move"] - D("0.0172913928296242578071885056")) < D("1e-18")
    # The recovered fair value is a BUF-side probability; its NO complement is what the
    # venue's NO ladder is compared against.
    assert abs((D(1) - D(best["fair_after"])) - D("0.5172913928296242578071885056")) < D("1e-24")
