"""Alternate-line normalization: the exact strike must stay observable.

A sharp book migrates its main line as a game approaches, so the strike a Kalshi
contract names often drops to Pinnacle's alternate list. Discarding alternates made the
exact-strike reference vanish at precisely the moment it moved (see
docs/CYCLE9_FEASIBILITY_REPORT.md).
"""

import json
from decimal import Decimal as D
from pathlib import Path

import pytest

from nfr.config import Providers, Risk
from nfr.domain import utc
from nfr.fair_value import estimate
from nfr.providers import normalize
from nfr.sports import profile

T = utc("2026-09-17T18:00:00Z")


def body(home_point=-5, away_point=5, home_alts=None, away_alts=None, market_key="spreads"):
    return {
        "success": True,
        "data": [
            {
                "id": "ext-1",
                "sport_key": "americanfootball_nfl",
                "commence_time": "2026-09-20T17:00:00Z",
                "home_team": "Buffalo Bills",
                "away_team": "Kansas City Chiefs",
                "bookmakers": [
                    {
                        "key": "pinnacle",
                        "last_update": "2026-09-17T17:59:00Z",
                        "markets": [
                            {
                                "key": market_key,
                                "last_update": "2026-09-17T17:59:00Z",
                                "outcomes": [
                                    {
                                        "name": "Buffalo Bills"
                                        if market_key == "spreads"
                                        else "Over",
                                        "price": -104,
                                        "point": home_point,
                                        **(
                                            {"alternateLines": home_alts}
                                            if home_alts is not None
                                            else {}
                                        ),
                                    },
                                    {
                                        "name": "Kansas City Chiefs"
                                        if market_key == "spreads"
                                        else "Under",
                                        "price": -106,
                                        "point": away_point,
                                        **(
                                            {"alternateLines": away_alts}
                                            if away_alts is not None
                                            else {}
                                        ),
                                    },
                                ],
                            }
                        ],
                    }
                ],
            }
        ],
        "meta": {
            "source": "pinnacle-realtime",
            "available": True,
            "freshness": {"ageSeconds": 0, "stale": False},
        },
    }


def norm(payload):
    return normalize(
        payload["data"],
        T,
        T,
        "test",
        Providers(markets=("spreads", "totals"), rules_confirmed=True),
        provider="owls_insight",
        odds_format="american",
        metadata=payload["meta"],
    )


def strike(quotes, value):
    return [q for q in quotes if q.market.strike == D(value)]


def test_migrated_main_line_keeps_exact_strike_from_alternates():
    payload = body(
        home_alts=[{"point": -6, "price": -125}, {"point": -5.5, "price": 102}],
        away_alts=[{"point": 6, "price": 105}, {"point": 5.5, "price": -113}],
    )
    quotes, failures = norm(payload)
    assert not failures
    assert len(strike(quotes, "-5")) == 0  # integer main line is push-capable, not modeled
    pair = strike(quotes, "-5.5")
    assert {q.side for q in pair} == {"HOME", "AWAY"}
    assert {str(q.raw_odds) for q in pair} == {"102", "-113"}
    assert all(q.provider_metadata["line_source"] == "alternate" for q in pair)
    assert all(q.provider_metadata["main_line"] == "-5" for q in pair)
    assert all(q.provider_metadata["main_line_supported"] is False for q in pair)
    # Alternates inherit the market-level clock, and both sides share it, so the
    # coherent-pair rule in the fair-value engine still holds.
    assert {q.source_timestamp for q in pair} == {utc("2026-09-17T17:59:00Z")}
    assert {q.provider_event_id for q in pair} == {"ext-1"}
    fair = estimate(pair, "HOME", T, Risk())
    assert fair.valid
    assert fair.probability == pytest.approx(D("0.4827086071703757"), abs=D("1e-12"))


def test_integer_alternate_points_are_not_emitted():
    payload = body(
        home_alts=[{"point": -6, "price": -125}, {"point": -7, "price": -160}],
        away_alts=[{"point": 6, "price": 105}, {"point": 7, "price": 135}],
    )
    quotes, failures = norm(payload)
    assert not quotes
    assert failures[0]["reason"] == "push/split-line model unsupported"


def test_unpaired_alternate_points_are_ignored():
    payload = body(
        home_alts=[{"point": -5.5, "price": 102}, {"point": -8.5, "price": 220}],
        away_alts=[{"point": 5.5, "price": -113}],
    )
    quotes, _ = norm(payload)
    assert strike(quotes, "-5.5")
    assert not strike(quotes, "-8.5")


def test_main_line_strike_is_not_duplicated_by_alternates():
    payload = body(
        home_point=-3.5,
        away_point=3.5,
        home_alts=[{"point": -3.5, "price": -180}],
        away_alts=[{"point": 3.5, "price": 155}],
    )
    quotes, _ = norm(payload)
    assert len(quotes) == 2
    assert {q.provider_metadata["line_source"] for q in quotes} == {"main"}
    assert estimate(quotes, "HOME", T, Risk()).valid


def test_total_alternates_pair_on_identical_point():
    payload = body(
        home_point=55,
        away_point=55,
        market_key="totals",
        home_alts=[{"point": 54.5, "price": -108}, {"point": 55.0, "price": -104}],
        away_alts=[{"point": 54.5, "price": -102}, {"point": 55.0, "price": -106}],
    )
    quotes, failures = norm(payload)
    assert not failures
    alt = strike(quotes, "54.5")
    assert {q.side for q in alt} == {"OVER", "UNDER"}
    assert len(quotes) == 2  # integer main total suppressed, one paired alternate kept


def test_malformed_alternate_price_does_not_discard_a_supported_main_pair():
    payload = body(
        home_point=-3.5,
        away_point=3.5,
        home_alts=[{"point": -5.5, "price": "not-odds"}],
        away_alts=[{"point": 5.5, "price": -113}],
    )
    quotes, failures = norm(payload)
    assert not failures
    assert len(quotes) == 2
    assert {q.provider_metadata["line_source"] for q in quotes} == {"main"}


def test_malformed_alternate_pair_is_dropped_whole():
    """A half-quoted line is not a market and must not be emitted as one side."""
    payload = body(
        home_alts=[{"point": -5.5, "price": "not-odds"}],
        away_alts=[{"point": 5.5, "price": -113}],
    )
    quotes, failures = norm(payload)
    assert not quotes
    assert failures[0]["reason"] == "push/split-line model unsupported"


@pytest.mark.skipif(
    not Path("data/raw/owls_insight.jsonl").exists(),
    reason="captured raw provider payloads are not present in this checkout",
)
def test_real_near_kickoff_capture_recovers_the_named_strike():
    """Regression for the observed near-kickoff window: main line migrated to -5."""
    records = [
        json.loads(line) for line in Path("data/raw/owls_insight.jsonl").read_text().splitlines()
    ]
    snapshot = next(
        r
        for r in records
        if (r.get("metadata") or {}).get("league") == "NFL"
        and r["received_timestamp"].startswith("2026-09-17T23:54:25")
    )
    payload = json.loads(snapshot["payload"])
    quotes, _ = normalize(
        payload["data"],
        utc("2026-09-17T23:54:25Z"),
        utc("2026-09-17T23:54:25Z"),
        "raw",
        profile("NFL"),
        provider="owls_insight",
        odds_format="american",
        metadata=payload["meta"],
    )
    buff = [
        q
        for q in quotes
        if q.market.market_type == "SPREAD"
        and q.market.strike == D("-5.5")
        and q.market.event.home_team == "Buffalo Bills"
    ]
    assert {q.side for q in buff} == {"HOME", "AWAY"}
    assert {str(q.raw_odds) for q in buff} == {"102", "-113"}
    assert all(q.provider_metadata["line_source"] == "alternate" for q in buff)
    fair = estimate(buff, "HOME", utc("2026-09-17T23:54:25Z"), Risk())
    assert fair.valid
    assert fair.probability == pytest.approx(D("0.4827086071703757"), abs=D("1e-12"))


def _seen_market(home_alts, away_alts, market_seen="2026-09-17T17:59:30Z"):
    payload = body(home_point=8, away_point=-8, home_alts=home_alts, away_alts=away_alts)
    payload["data"][0]["bookmakers"][0]["markets"][0]["last_seen"] = market_seen
    return payload


def test_withdrawn_alternate_lines_are_not_priced():
    # Regression (DAL@CLE, 2026-11-14): the main line moved from about +3 to +8, but the
    # feed still listed "Cleveland -4.5 at +140" with last_seen 15 hours earlier. Pricing
    # it valued a ~15% Kalshi contract at ~40%.
    quotes, _ = norm(
        _seen_market(
            home_alts=[
                {"point": -4.5, "price": 140, "last_seen": "2026-09-17T03:00:00Z"},
                {"point": 7.5, "price": 108, "last_seen": "2026-09-17T17:59:30Z"},
            ],
            away_alts=[
                {"point": 4.5, "price": -170, "last_seen": "2026-09-17T17:59:29Z"},
                {"point": -7.5, "price": -122, "last_seen": "2026-09-17T17:59:30Z"},
            ],
        )
    )
    assert strike(quotes, "-4.5") == []  # home side withdrawn: no two-way market
    assert {str(q.raw_odds) for q in strike(quotes, "7.5")} == {"108", "-122"}


def test_alternate_without_sighting_is_dropped_when_feed_reports_sightings():
    quotes, _ = norm(
        _seen_market(
            home_alts=[{"point": 7.5, "price": 108}],
            away_alts=[{"point": -7.5, "price": -122, "last_seen": "2026-09-17T17:59:30Z"}],
        )
    )
    assert strike(quotes, "7.5") == []


def test_alternate_within_lag_of_market_sighting_is_kept():
    quotes, _ = norm(
        _seen_market(
            home_alts=[{"point": 7.5, "price": 108, "last_seen": "2026-09-17T17:58:40Z"}],
            away_alts=[{"point": -7.5, "price": -122, "last_seen": "2026-09-17T17:58:40Z"}],
        )
    )
    assert len(strike(quotes, "7.5")) == 2
    quotes, _ = norm(
        _seen_market(
            home_alts=[{"point": 7.5, "price": 108, "last_seen": "2026-09-17T17:58:00Z"}],
            away_alts=[{"point": -7.5, "price": -122, "last_seen": "2026-09-17T17:58:00Z"}],
        )
    )
    assert strike(quotes, "7.5") == []
