"""Points -> probability conversion (nfr.line_conversion). Offline."""

import json
import statistics
from decimal import Decimal
from pathlib import Path

import pytest

from nfr import line_conversion
from nfr.line_conversion import convert, convert_probability, survival

PLAIN = {"a": 12.0, "b": 0.0, "sigma": 12.0, "weights": {}, "max_points": 7}
CONFIG = {"version": "test", "models": {"NFL:SPREAD": PLAIN, "NBA:TOTAL": {**PLAIN, "a": 17.0}}}


def test_converting_a_line_to_itself_returns_its_probability():
    for strike, probability in ((Decimal("-3.5"), 0.58), (Decimal("7.5"), 0.31)):
        back = convert_probability(
            PLAIN,
            "SPREAD",
            anchor_strike=strike,
            anchor_probability=probability,
            target_strike=strike,
            game_total=None,
        )
        assert back == pytest.approx(probability, abs=1e-9)


def test_a_more_generous_line_is_more_likely():
    home_minus = convert_probability(
        PLAIN,
        "SPREAD",
        anchor_strike=Decimal("-3.5"),
        anchor_probability=0.5,
        target_strike=Decimal("-2.5"),
        game_total=None,
    )
    over_lower = convert_probability(
        {**PLAIN, "a": 17.0},
        "TOTAL",
        anchor_strike=Decimal("220.5"),
        anchor_probability=0.5,
        target_strike=Decimal("218.5"),
        game_total=Decimal("220.5"),
    )
    assert home_minus > 0.5 and over_lower > 0.5


def test_totals_without_weights_match_the_normal_distribution():
    # A whole-number total with half-point lines behaves like the continuous normal.
    sigma = 17.0
    moved = convert_probability(
        {**PLAIN, "a": sigma},
        "TOTAL",
        anchor_strike=Decimal("220.5"),
        anchor_probability=0.5,
        target_strike=Decimal("222.5"),
        game_total=Decimal("220.5"),
    )
    expected = statistics.NormalDist(220.5, sigma).cdf(222.5)
    assert 1 - moved == pytest.approx(expected, abs=0.002)


def test_a_spread_has_no_ties_so_crossing_pick_em_moves_less():
    # -1.5 -> +1.5 crosses margins -1, 0 and +1; a tie is impossible, so only two of the
    # three whole margins carry probability (the 2026-12-05 NBA validation finding).
    across = convert_probability(
        PLAIN,
        "SPREAD",
        anchor_strike=Decimal("-1.5"),
        anchor_probability=0.5,
        target_strike=Decimal("1.5"),
        game_total=None,
    )
    beside = convert_probability(
        PLAIN,
        "SPREAD",
        anchor_strike=Decimal("-4.5"),
        anchor_probability=0.4,
        target_strike=Decimal("-1.5"),
        game_total=None,
    )
    assert across - 0.5 < (beside - 0.4)


def test_key_number_weight_concentrates_probability_on_three():
    keyed = {**PLAIN, "weights": {"3": 2.4}}
    common = {
        "anchor_strike": Decimal("-2.5"),
        "anchor_probability": 0.55,
        "target_strike": Decimal("-3.5"),
        "game_total": None,
    }
    plain = convert_probability(PLAIN, "SPREAD", **common)
    with_key = convert_probability(keyed, "SPREAD", **common)
    # Laying 3.5 instead of 2.5 loses the games won by exactly 3: more of them with the key.
    assert 0.55 - with_key > 0.55 - plain > 0


def test_survival_is_a_probability():
    for mu in (-30.0, 0.0, 4.0, 40.0):
        value = survival(0.5, mu, 12.0, PLAIN, spread=True)
        assert 0 <= value <= 1


def test_convert_refuses_unknown_models_moneylines_and_lines_beyond_the_validated_range():
    common = {"anchor_probability": Decimal("0.5"), "game_total": None, "config": CONFIG}
    ok = convert(
        "NFL", "SPREAD", anchor_strike=Decimal("-3.5"), target_strike=Decimal("-6.5"), **common
    )
    assert ok is not None and Decimal("0.2") < ok < Decimal("0.5")
    for league, market_type, target in (
        ("NHL", "SPREAD", Decimal("-2.5")),  # no model
        ("NFL", "MONEY", Decimal("-6.5")),
        ("NFL", "SPREAD", Decimal("-11.5")),  # 8 points: beyond max_points 7
    ):
        assert (
            convert(
                league,
                market_type,
                anchor_strike=Decimal("-3.5"),
                target_strike=target,
                **common,
            )
            is None
        )


def test_the_shipped_config_is_validated_and_bounded():
    config = json.loads(Path("config/line_conversion.json").read_text())
    assert config["version"].startswith("line-conversion-v2")
    assert line_conversion.version() == config["version"]
    assert config["models"], "no league passed validation"
    for name, model in config["models"].items():
        _league, market_type = name.split(":")
        assert market_type in {"SPREAD", "TOTAL"}
        assert model["max_points"] > 0
        # Every band up to max_points with enough held-out lines was within the error bounds,
        # and the nearest band always had enough of them.
        judged = 0
        for band, row in model["validation"].items():
            high = float(band.split("-")[1])
            if high <= model["max_points"] and row["pairs"] >= 100:
                judged += 1
                assert row["mean_abs_error"] <= 0.02, (name, band)
                assert abs(row["bias"]) <= 0.005, (name, band)
        assert model["validation"]["0-1"]["pairs"] >= 100 and judged
        # The same for whole-number anchors (a range of 0 means they never convert).
        push = model["push_validation"]
        for band, row in push.items():
            if float(band.split("-")[1]) <= model["push_max_points"] and row["pairs"] >= 100:
                assert row["mean_abs_error"] <= 0.02, (name, "push", band)
                assert abs(row["bias"]) <= 0.005, (name, "push", band)
        if model["push_max_points"]:
            assert push["0-1"]["pairs"] >= 100
        if market_type == "SPREAD":
            assert "0" not in model["weights"]


def test_a_whole_number_anchor_is_read_as_wins_given_no_push():
    # Fair 215 total: the Over wins, given no push, half the time. Under the plain normal the
    # half-point lines either side are then symmetric, and the push mass sits between them.
    params = {**PLAIN, "a": 17.0, "sigma": 17.0}
    common = {"anchor_strike": Decimal(215), "anchor_probability": 0.5, "game_total": None}
    below = convert_probability(params, "TOTAL", target_strike=Decimal("214.5"), **common)
    above = convert_probability(params, "TOTAL", target_strike=Decimal("215.5"), **common)
    assert below + above == pytest.approx(1.0, abs=1e-6)
    push = below - above
    expected = statistics.NormalDist(215, 17).cdf(215.5) - statistics.NormalDist(215, 17).cdf(214.5)
    assert push == pytest.approx(expected, abs=1e-3)
    # Read wrongly as an unconditional P(X > 215), the line at 215.5 would come out at 0.5.
    assert above < 0.5 - push / 3


def test_a_whole_number_round_trip_recovers_its_conditional_probability():
    params = {**PLAIN, "a": 17.0, "sigma": 17.0}
    there = convert_probability(
        params, "TOTAL", anchor_strike=Decimal(215), anchor_probability=0.56,
        target_strike=Decimal("216.5"), game_total=None,
    )  # fmt: skip
    back = convert_probability(
        params, "TOTAL", anchor_strike=Decimal("216.5"), anchor_probability=there,
        target_strike=Decimal("217.5"), game_total=None,
    )  # fmt: skip
    mu = line_conversion.solve_mu(215.0, 0.56, 17.0, params, False, push=True)
    assert survival(215.0, mu, 17.0, params, False, given_no_push=True) == pytest.approx(0.56)
    assert back == pytest.approx(survival(217.5, mu, 17.0, params, False), abs=1e-6)


def test_whole_number_anchors_have_their_own_validated_range():
    params = {**PLAIN, "max_points": 2, "push_max_points": 1}
    config = {"version": "test", "models": {"NBA:TOTAL": params}}
    common = {"anchor_probability": Decimal("0.5"), "game_total": None, "config": config}
    assert convert(
        "NBA", "TOTAL", anchor_strike=Decimal(215), target_strike=Decimal("215.5"), **common
    )
    assert (
        convert(
            "NBA", "TOTAL", anchor_strike=Decimal(215), target_strike=Decimal("216.5"), **common
        )
        is None
    )
    assert convert(
        "NBA", "TOTAL", anchor_strike=Decimal("214.5"), target_strike=Decimal("216.5"), **common
    )
    # Without a validated whole-number range a whole-number anchor never converts.
    config["models"]["NBA:TOTAL"] = {**PLAIN, "max_points": 2}
    assert (
        convert(
            "NBA", "TOTAL", anchor_strike=Decimal(215), target_strike=Decimal("215.5"), **common
        )
        is None
    )
