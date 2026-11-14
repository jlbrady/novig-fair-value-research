"""Robust de-vig: a trade must be profitable under every standard method, not just one."""

from decimal import Decimal

from nfr.fair_value import devig
from nfr.paper_demo import assess_row
from tests.test_paper_demo import NOW, qualifying_row


def implied(decimal_odds_home, decimal_odds_away):
    return {"HOME": 1 / Decimal(decimal_odds_home), "AWAY": 1 / Decimal(decimal_odds_away)}


def test_power_and_shin_shrink_longshots_below_proportional():
    longshot = devig(implied("5.57", "1.15"), "HOME")

    assert longshot["power"] < longshot["shin"] < longshot["proportional"]
    # About 2.6 points of probability separate the methods on a 17% longshot: more than
    # every edge the strategy found on 2026-11-14.
    assert longshot["proportional"] - longshot["power"] > Decimal("0.02")


def test_methods_agree_on_an_even_market_and_without_overround():
    even = devig(implied("1.95", "1.95"), "HOME")
    assert all(abs(value - Decimal("0.5")) < Decimal("1e-12") for value in even.values())

    fair_book = devig({"HOME": Decimal("0.3"), "AWAY": Decimal("0.7")}, "HOME")
    assert all(abs(value - Decimal("0.3")) < Decimal("1e-12") for value in fair_book.values())


def test_longshot_profitable_only_under_proportional_devig_is_rejected():
    # The observed v2 pattern: 0.14 ask, proportional fair 0.1644 (+1.6c after fee), but the
    # least favourable method (power) puts fair at 0.145 (-0.35c).
    row = qualifying_row(
        ask="0.1400",
        fee_per_contract="0.0085",
        fair_probability="0.1644",
        robust_fair_probability="0.1450",
        ask_size_contracts="1000",
    )

    decision = assess_row(row, now=NOW)

    assert decision.qualified is False
    assert "least favourable de-vig" in decision.reason


def test_near_even_line_profitable_under_every_method_qualifies():
    row = qualifying_row(
        ask="0.4100",
        fee_per_contract="0.0172",
        fair_probability="0.4417",
        robust_fair_probability="0.4395",
        ask_size_contracts="1000",
    )

    assert assess_row(row, now=NOW).qualified is True
