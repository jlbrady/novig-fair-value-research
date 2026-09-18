"""Parser and bound tests for the published fee-multiplier table. No network."""

from research.fee_multiplier_table import cross_check, maker_fee_bounds, multiplier_table

SAMPLE = """
Trading Fees
    fees = round up(M x 0.07 x C x P x (1-P))

    Non-Standard Fees
                                                    Maker       Taker
    Series                                          Multipler   Multiplier

    KXATPMATCH          ATP Tennis Match                 1            1


                Professional
KXMLBGAME       Professional Baseball Game         1   1


    KXBTCY              BTC price range EOY              0            0


    Perpetual Futures Fees
Table 1: Exchange Taker Fee Schedule
"""


def test_table_reads_same_line_and_wrapped_rows():
    rows = multiplier_table(SAMPLE)
    assert rows["KXATPMATCH"] == {
        "description": "ATP Tennis Match",
        "maker_multiplier": 1,
        "taker_multiplier": 1,
    }
    assert rows["KXMLBGAME"]["taker_multiplier"] == 1
    assert rows["KXBTCY"]["maker_multiplier"] == 0


def test_table_ignores_trading_fee_formula_and_later_sections():
    rows = multiplier_table(SAMPLE)
    assert "KXATPMATCH" in rows
    assert len(rows) == 3


def test_missing_sections_fail_closed():
    try:
        multiplier_table("no table here")
    except ValueError as error:
        assert "sections not found" in str(error)
    else:  # pragma: no cover - the parser must never silently return nothing
        raise AssertionError("expected ValueError")


def test_listed_series_resolves_the_maker_multiplier_exactly():
    row = {"maker_multiplier": 1, "taker_multiplier": 1}
    assert maker_fee_bounds("quadratic_with_maker_fees", 0.5, row) == {
        "lower": 1,
        "upper": 1,
        "resolved": True,
    }


def test_unlisted_series_keeps_a_bounded_not_guessed_multiplier():
    assert maker_fee_bounds("quadratic_with_maker_fees", 1, None) == {
        "lower": 0,
        "upper": 1,
        "resolved": False,
    }
    assert maker_fee_bounds("quadratic", 1, None) == {
        "lower": 0,
        "upper": 0,
        "resolved": False,
    }


def test_cross_check_reports_agreement_disagreement_and_absence():
    rows = {"KXBTCY": {"maker_multiplier": 0, "taker_multiplier": 0}}
    published = {
        "KXBTCY": {"status": 200, "fee_type": "quadratic", "fee_multiplier": 0},
        "KXMLBGAME": {
            "status": 200,
            "fee_type": "quadratic_with_maker_fees",
            "fee_multiplier": 0.5,
        },
        "KXNFLSPREAD": {
            "status": 200,
            "fee_type": "quadratic_with_maker_fees",
            "fee_multiplier": 1,
        },
    }
    rows["KXMLBGAME"] = {"maker_multiplier": 1, "taker_multiplier": 1}
    checks = cross_check(rows, published)
    assert checks["KXBTCY"]["agrees"] is True
    assert checks["KXMLBGAME"]["agrees"] is False
    assert checks["KXNFLSPREAD"]["agrees"] is None
    assert "not listed" in checks["KXNFLSPREAD"]["reason"]
