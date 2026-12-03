"""NCAAB: Pinnacle's league name and school abbreviations against Kalshi's names. Offline.

Owls/Pinnacle file college basketball as league "NCAA"; a league=NCAAB filter returned an empty
feed on every poll, so no NCAAB game was ever stored (found 2026-12-02).
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from nfr.domain import Event, Market, Quote
from nfr.sports import PROFILES, alias, profile, proposals

NOW = datetime(2026, 12, 3, 0, 0, tzinfo=UTC)


def test_ncaab_requests_pinnacle_league_ncaa():
    assert profile("NCAAB").owls_league == "NCAA"
    assert profile("NCAAB").owls_sport == "ncaab"
    assert PROFILES["NCAAB"][-1] == "KXNCAAMBGAME"


def test_ncaab_alias_maps_pinnacle_abbreviations_to_kalshi_names():
    assert alias("NCAAB", "Murray St") == "Murray St."
    assert alias("NCAAB", "Ohio State") == "Ohio St."
    assert alias("NCAAB", "Ohio") == "Ohio"
    assert alias("NCAAB", "Miami") == "Miami (FL)"
    assert alias("NCAAB", "C Arkansas") == "Central Arkansas"
    assert alias("NCAAB", "Texas A&M") == "Texas A&M"
    # the "St" rule is NCAAB-only
    assert alias("NCAAF", "Murray St") == "Murray St"
    assert alias("NBA", "Boston Celtics") == "Boston"


def _quotes(home, away, start):
    event = Event(league="NCAAB", scheduled_start=start, home_team=home, away_team=away)
    market = Market(event=event, market_type="MONEY")
    return [
        Quote(
            market=market,
            source="pinnacle",
            provider_event_id="ev-1",
            side=side,
            odds_decimal=Decimal(odds),
            source_timestamp=NOW,
            received_timestamp=NOW,
            processed_timestamp=NOW,
            raw_payload_id="raw-1",
        )
        for side, odds in (("HOME", "1.5"), ("AWAY", "2.7"))
    ]


def _kalshi(ticker, first, second, occurrence):
    stamp = occurrence.isoformat().replace("+00:00", "Z")
    return [
        {
            "ticker": f"{ticker}-{code}",
            "event_ticker": ticker,
            "yes_sub_title": name,
            "rules_primary": f"If {name} wins the {first} vs {second} men's college basketball "
            "game originally scheduled for Dec 2, 2026, then the market resolves to Yes.",
            "occurrence_datetime": stamp,
            "status": "active",
        }
        for code, name in (("A", first), ("B", second))
    ]


def test_abbreviated_pinnacle_names_pair_with_the_right_kalshi_contract():
    start = NOW + timedelta(hours=2)
    markets = _kalshi("KXNCAAMBGAME-26DEC02GTMSST", "Georgia Tech", "Mississippi St.", start)
    markets += _kalshi("KXNCAAMBGAME-26DEC02ALAMIA", "Alabama", "Miami (FL)", start)
    markets += _kalshi("KXNCAAMBGAME-26DEC02CMUMOH", "Central Michigan", "Miami (OH)", start)
    found = proposals(_quotes("Mississippi St", "Georgia Tech", start), markets)
    assert [p["kalshi_market"]["yes_sub_title"] for p in found] == ["Mississippi St."]
    found = proposals(_quotes("Miami", "Alabama", start), markets)
    assert [p["kalshi_market"]["ticker"] for p in found] == ["KXNCAAMBGAME-26DEC02ALAMIA-B"]
    assert found[0]["yes_side"] == "HOME"


def test_unlisted_abbreviation_is_a_missed_game_not_a_wrong_one():
    start = NOW + timedelta(hours=2)
    markets = _kalshi("KXNCAAMBGAME-26DEC02XY", "Northern Kentucky", "Wright St.", start)
    assert proposals(_quotes("Wright St", "N Kentucky", start), markets) == []


def test_ncaab_names_reach_novig_and_prophetx_school_names():
    from research.venue_census import _prophetx_same_team, same_team

    assert same_team("Mississippi St", "Mississippi State", "NCAAB")
    assert same_team("Miami", "Miami Florida", "NCAAB")
    assert not same_team("Miami", "Miami Ohio", "NCAAB")
    assert same_team("Southern Miss", "Southern Mississippi", "NCAAB")
    assert _prophetx_same_team("Murray St", "Murray State", "NCAAB")
    assert _prophetx_same_team("UNLV", "UNLV", "NCAAB")
    # the St rule is NCAAB-only; football still needs the reviewed mascot table
    assert not same_team("Murray St", "Murray State", "NCAAF")
    assert not same_team("Ohio", "Ohio State", "NCAAB")


def _owls_event(league, sport_key):
    return {
        "id": "1",
        "sport_key": sport_key,
        "commence_time": "2026-12-03T03:00:00Z",
        "home_team": "Nevada",
        "away_team": "Pacific",
        "league": league,
        "bookmakers": [
            {
                "key": "pinnacle",
                "last_update": "2026-12-03T01:59:37Z",
                "markets": [
                    {
                        "key": "h2h",
                        "last_update": "2026-12-03T01:59:37Z",
                        "last_seen": "2026-12-03T01:59:37Z",
                        "outcomes": [
                            {"name": "Nevada", "price": -200},
                            {"name": "Pacific", "price": 170},
                        ],
                    }
                ],
            }
        ],
    }


@pytest.mark.parametrize(
    ("league", "event_league", "sport_key", "kept"),
    [
        ("NCAAB", "NCAA", "basketball_ncaab", True),
        ("NCAAB", "NCAA Women", "basketball_ncaab", False),
        ("NCAAB", "NCAAW", "basketball_ncaab", False),
        ("NCAAB", "NCAA", "basketball_wncaab", False),
        ("NCAAB", "NCAA", "americanfootball_ncaaf", False),
        ("NCAAF", "NCAA", "basketball_ncaab", False),
        ("NCAAF", "NCAA", "americanfootball_ncaaf", True),
    ],
)
def test_college_football_mens_and_womens_basketball_never_mix(
    league, event_league, sport_key, kept
):
    from nfr.providers import normalize

    now = datetime(2026, 12, 3, 2, 0, tzinfo=UTC)
    quotes, _ = normalize(
        [_owls_event(event_league, sport_key)],
        now,
        now,
        "raw",
        profile(league),
        provider="owls_insight",
        odds_format="american",
    )
    assert bool(quotes) is kept
    assert all(q.market.event.league == league for q in quotes)


def test_kalshi_series_and_game_keys_keep_the_three_apart():
    from nfr.paper_demo import venue_game_key
    from research.board_census import SERIES_BY_LEAGUE

    assert SERIES_BY_LEAGUE["NCAAB"] == ("KXNCAAMBGAME", "KXNCAAMBSPREAD", "KXNCAAMBTOTAL")
    assert not any("NCAAW" in s for series in SERIES_BY_LEAGUE.values() for s in series)
    football = venue_game_key("KXNCAAFGAME-26DEC05ALAMIA-ALA")
    basketball = venue_game_key("KXNCAAMBGAME-26DEC05ALAMIA-ALA")
    womens = venue_game_key("KXNCAAWBGAME-26DEC05ALAMIA-ALA")
    assert len({football, basketball, womens}) == 3


def test_novig_and_prophetx_leagues_are_mens_basketball_only():
    from nfr.venues.prophetx import PROPHETX_TOURNAMENTS, is_womens
    from research.venue_census import NOVIG_LEAGUES

    assert NOVIG_LEAGUES["NCAAB"] == "NCAAB"  # Novig's women's league is NCAAWB
    assert NOVIG_LEAGUES["NCAAF"] == "NCAAF"
    assert PROPHETX_TOURNAMENTS["NCAAB"] == "College Basketball"
    assert is_womens({"name": "Alabama (W) @ Miami Florida (W)"})
