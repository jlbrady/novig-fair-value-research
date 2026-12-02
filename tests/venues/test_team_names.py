"""The reviewed college name table: exact pairs only, one school per venue name."""

import json
import re
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from nfr.domain import Event, Market
from nfr.venues.team_names import (
    COLLEGE_ALIASES,
    INFERRED,
    SHARED_VENUE_NAMES,
    VERIFIED,
    venue_aliases,
)
from research.venue_census import match_events, match_prophetx_events, same_team

FIXTURE = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures" / "venues" / "college_names.json").read_text()
)
VENUE_NAMES = set(FIXTURE["venue_college_names"])
START = datetime(2026, 12, 5, 1, 0, tzinfo=UTC)


def norm(name):
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def test_every_verified_venue_name_was_listed_by_a_venue():
    assert set(VERIFIED.values()) <= VENUE_NAMES


def test_inferred_entries_do_not_overlap_verified_ones():
    assert not set(INFERRED) & set(VERIFIED)


def test_one_school_per_venue_name():
    by_value = defaultdict(list)
    for pinnacle, venue in COLLEGE_ALIASES.items():
        by_value[venue].append(pinnacle)
    shared = {venue for venue, keys in by_value.items() if len(keys) > 1}
    assert shared == SHARED_VENUE_NAMES, {v: by_value[v] for v in shared}


def test_no_alias_points_at_another_teams_exact_name():
    # A Pinnacle name that already equals a venue name must not also be some other team's alias
    # target ("Louisiana Ragin Cajuns" -> "Louisiana" vs "Louisiana-Monroe Warhawks").
    exact = {norm(p) for p in FIXTURE["pinnacle_ncaaf_names"]} & {norm(v) for v in VENUE_NAMES}
    for pinnacle, venue in COLLEGE_ALIASES.items():
        assert norm(venue) not in exact or norm(venue) == norm(pinnacle), (pinnacle, venue)


def test_the_known_traps_map_to_their_own_school():
    assert COLLEGE_ALIASES["Louisiana-Monroe Warhawks"] == "UL Monroe"
    assert COLLEGE_ALIASES["New Mexico State Aggies"] == "New Mexico State"
    assert COLLEGE_ALIASES["Virginia Tech Hokies"] == "Virginia Tech"
    assert COLLEGE_ALIASES["Miami Hurricanes"] == "Miami Florida"
    assert COLLEGE_ALIASES["Miami (OH) RedHawks"] == "Miami Ohio"
    assert not same_team("Texas Longhorns", "Texas Tech", "NCAAF")
    assert not same_team("Texas Tech Red Raiders", "Texas", "NCAAF")
    assert same_team("Texas Tech Red Raiders", "Texas Tech", "NCAAF")


def test_the_table_applies_to_college_leagues_only():
    aliases = venue_aliases()
    assert set(aliases) == {"NCAAF", "NCAAB"}
    assert not same_team("Utah Utes", "Utah", "NFL")
    assert same_team("Utah Utes", "Utah", "NCAAB")


def college_market(home="Utah Utes", away="Texas Tech Red Raiders"):
    event = Event(league="NCAAF", scheduled_start=START, home_team=home, away_team=away)
    return Market(event=event, market_type="MONEY")


def test_novig_college_events_now_match_exactly_through_the_table():
    novig_event = {
        "eventId": "nv1",
        "league": "NCAAF",
        "description": "Texas Tech @ Utah",
        "startsTs": int(START.timestamp() * 1000),
    }
    market = college_market()
    assert list(match_events({"k": market}, [novig_event])) == [market.event.canonical_event_id]
    other = college_market(away="Texas Longhorns")
    assert match_events({"k": other}, [novig_event]) == {}


def test_prophetx_college_events_match_through_the_same_table():
    snapshot = {
        "leagues": {
            "NCAAF": [
                {
                    "event_id": 1,
                    "home_team": "Utah",
                    "away_team": "Texas Tech",
                    "scheduled": START.isoformat(),
                    "lines": [],
                }
            ]
        }
    }
    market = college_market()
    assert list(match_prophetx_events({"k": market}, snapshot)) == [market.event.canonical_event_id]
