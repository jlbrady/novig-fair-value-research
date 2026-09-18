"""De-vig method sensitivity: the estimator's own spread. Offline, synthetic quotes."""

import math

from research.devig_sensitivity import (
    METHODS,
    additive,
    american_to_implied,
    logit_shift,
    method_spread,
    power,
    proportional,
    quotes_from_payload,
    shin,
    summarize,
)


def test_american_odds_convert_both_signs():
    assert american_to_implied(-110) == 110 / 210
    assert american_to_implied(150) == 100 / 250
    assert american_to_implied(None) is None


def test_every_method_sums_to_one_and_preserves_order():
    prices = [american_to_implied(-250), american_to_implied(210)]
    for name, method in METHODS.items():
        values = method(list(prices))
        assert math.isclose(sum(values), 1.0, abs_tol=1e-6), name
        assert values[0] > values[1], name
        assert all(0 < value < 1 for value in values), name


def test_proportional_matches_the_standard_two_way_result():
    values = proportional([american_to_implied(-110), american_to_implied(-110)])
    assert math.isclose(values[0], 0.5, abs_tol=1e-12)
    assert math.isclose(sum(values), 1.0, abs_tol=1e-12)


def test_additive_removes_half_the_vig_from_each_side():
    prices = [american_to_implied(-150), american_to_implied(130)]
    vig = sum(prices) - 1
    values = additive(list(prices))
    assert math.isclose(values[0], prices[0] - vig / 2, abs_tol=1e-12)
    assert math.isclose(sum(values), 1.0, abs_tol=1e-12)


def test_extreme_prices_separate_the_methods_while_balanced_ones_do_not():
    balanced = [american_to_implied(-110), american_to_implied(-110)]
    _, balanced_spread = method_spread(balanced)
    assert balanced_spread < 1e-12

    heavy = [american_to_implied(-2000), american_to_implied(1000)]
    methods, heavy_spread = method_spread(heavy)
    assert heavy_spread > 0.02
    assert methods["power"] > methods["proportional"]


def test_power_and_shin_and_logit_solve_their_own_constraints():
    prices = [american_to_implied(-160), american_to_implied(140)]
    assert math.isclose(sum(power(list(prices))), 1.0, abs_tol=1e-6)
    assert math.isclose(sum(shin(list(prices))), 1.0, abs_tol=1e-6)
    assert math.isclose(sum(logit_shift(list(prices))), 1.0, abs_tol=1e-9)


def payload(outcomes, key="h2h", book="pinnacle"):
    return {
        "data": [
            {
                "id": "evt-1",
                "bookmakers": [
                    {
                        "key": book,
                        "markets": [{"key": key, "outcomes": outcomes}],
                    }
                ],
            }
        ]
    }


def test_quotes_are_extracted_only_for_two_way_pinnacle_markets():
    good = payload([{"name": "A", "price": -110}, {"name": "B", "price": -110}])
    assert len(quotes_from_payload(good, "nfl")) == 1

    three_way = payload(
        [
            {"name": "A", "price": -110},
            {"name": "B", "price": 200},
            {"name": "C", "price": 300},
        ]
    )
    assert quotes_from_payload(three_way, "soccer") == []
    assert quotes_from_payload(payload([{"name": "A", "price": -110}]), "nfl") == []
    assert quotes_from_payload(good, "nfl")[0]["league"] == "nfl"

    other_book = payload(
        [{"name": "A", "price": -110}, {"name": "B", "price": -110}], book="draftkings"
    )
    assert quotes_from_payload(other_book, "nfl") == []


def test_summarize_bands_show_sensitivity_rising_with_price():
    rows = []
    for implied, spread in ((0.5, 0.001), (0.75, 0.02), (0.95, 0.03)):
        prices = [implied, 1.0 - implied]
        rows.append(
            {
                "market": "h2h",
                "spread": spread,
                "favorite_implied": max(prices),
                "vig": 0.04,
                "methods": {name: implied for name in METHODS},
            }
        )
    summary = summarize(rows)
    assert summary["quotes"] == 3
    assert summary["by_price_band"]["0.3-0.7"]["n"] == 1
    assert summary["by_price_band"]["0.7-0.9"]["median"] == 0.02
    assert summary["by_price_band"]["0.9-1.0"]["max"] == 0.03
    assert summary["quotes_over_model_risk_allowance"] == 2
