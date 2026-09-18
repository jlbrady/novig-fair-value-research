"""The coverage analyser must count alternate-only references and one-tick moves."""

import json
from decimal import Decimal as D
from types import SimpleNamespace

from nfr.domain import Market
from nfr.providers import american_to_decimal
from research.alt_line_coverage import fair_probability, series_for, summarise


def observation(received, fair, line_source, main_line="-5.5", valid=True):
    return {
        "received_at": received,
        "fair_probability": str(fair),
        "line_source": line_source,
        "main_line": main_line,
        "freshness_valid": valid,
    }


def test_summarise_counts_alternate_only_references_and_large_moves():
    series = [
        observation("2026-09-17T23:20:03Z", D("0.5"), "main"),
        observation("2026-09-17T23:54:25Z", D("0.4827086071703757"), "alternate"),
    ]
    summary = summarise(series)
    assert summary["snapshots"] == 2
    assert summary["snapshots_via_main_line"] == 1
    assert summary["snapshots_via_alternate_only"] == 1
    assert summary["moves_of_at_least_one_tick"] == 1
    assert summary["moves_sub_tick"] == 0
    assert D(summary["largest_observed_move"]["delta"]) == (D("0.4827086071703757") - D("0.5"))


def test_summarise_leaves_a_static_series_at_zero_moves():
    series = [
        observation("2026-09-17T23:00:00Z", D("0.5"), "main"),
        observation("2026-09-17T23:10:00Z", D("0.5"), "main"),
        observation("2026-09-17T23:20:00Z", D("0.5"), "main", valid=False),
    ]
    summary = summarise(series)
    assert summary["moves_of_at_least_one_tick"] == 0
    assert summary["snapshots_failing_freshness_policy"] == 1


def payload(main_line, alternate):
    return {
        "success": True,
        "meta": {"source": "pinnacle", "available": True, "freshness": {"ageSeconds": 1}},
        "data": [
            {
                "id": "ext-1",
                "sport_key": "americanfootball_nfl",
                "commence_time": "2026-09-17T23:59:00Z",
                "home_team": "Buffalo Bills",
                "away_team": "Detroit Lions",
                "freshness": {"refreshedAt": 1789689250000, "stale": False},
                "bookmakers": [
                    {
                        "key": "pinnacle",
                        "last_update": "2026-09-17T23:49:55Z",
                        "markets": [
                            {
                                "key": "spreads",
                                "last_update": "2026-09-17T23:49:55Z",
                                "outcomes": [
                                    {
                                        "name": "Buffalo Bills",
                                        "price": -104,
                                        "point": main_line,
                                        "alternateLines": alternate,
                                    },
                                    {
                                        "name": "Detroit Lions",
                                        "price": -106,
                                        "point": -main_line,
                                        "alternateLines": alternate,
                                    },
                                ],
                            }
                        ],
                    }
                ],
            }
        ],
    }


def test_series_for_replays_saved_payloads_through_the_production_normalizer():
    record = {
        "id": "raw",
        "received_timestamp": "2026-09-17T23:54:25+00:00",
        "metadata": {"league": "NFL"},
        "payload": json.dumps(
            payload(-5, [{"point": -5.5, "price": 102}, {"point": 5.5, "price": -113}])
        ),
    }
    market = Market.model_validate(
        {
            "event": {
                "sport": "americanfootball",
                "league": "NFL",
                "scheduled_start": "2026-09-17T23:59:00Z",
                "home_team": "Buffalo Bills",
                "away_team": "Detroit Lions",
                "rules": "INCLUDING_OVERTIME",
            },
            "market_type": "SPREAD",
            "strike": "-5.5",
        }
    )
    series = series_for([record], market)
    assert len(series) == 1
    assert series[0]["line_source"] == "alternate"
    assert series[0]["main_line"] == "-5"
    assert series[0]["main_line_supported"] is False
    assert D(series[0]["fair_probability"]).quantize(D("0.000000000000001")) == D(
        "0.482708607170376"
    )


def test_fair_probability_is_a_proportional_devig():
    pairs = [
        [
            SimpleNamespace(side="HOME", odds_decimal=american_to_decimal(-105)),
            SimpleNamespace(side="AWAY", odds_decimal=american_to_decimal(-105)),
        ],
        [
            SimpleNamespace(side="HOME", odds_decimal=american_to_decimal(102)),
            SimpleNamespace(side="AWAY", odds_decimal=american_to_decimal(-113)),
        ],
    ]
    assert abs(fair_probability(pairs[0], "HOME") - D("0.5")) < D("1e-12")
    assert abs(fair_probability(pairs[1], "HOME") - D("0.4827086071703757")) < D("1e-12")
