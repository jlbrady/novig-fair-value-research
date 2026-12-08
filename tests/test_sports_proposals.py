"""Discovery proposals must not match the same teams on a different date. Offline."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from nfr.domain import Event, Market, Quote
from nfr.sports import START_WINDOW_SECONDS, proposals, start_matches

NOW = datetime(2026, 9, 18, 1, 0, tzinfo=UTC)


def owls_market(start=NOW + timedelta(hours=1)):
    event = Event(
        league="NFL",
        scheduled_start=start,
        home_team="Buffalo Bills",
        away_team="Detroit Lions",
    )
    market = Market(event=event, market_type="MONEY")
    return [
        Quote(
            market=market,
            source="pinnacle",
            provider_event_id="ev-1",
            side="HOME",
            odds_decimal=Decimal("1.8"),
            source_timestamp=NOW,
            received_timestamp=NOW,
            processed_timestamp=NOW,
            raw_payload_id="raw-1",
        ),
        Quote(
            market=market,
            source="pinnacle",
            provider_event_id="ev-1",
            side="AWAY",
            odds_decimal=Decimal("2.1"),
            source_timestamp=NOW,
            received_timestamp=NOW,
            processed_timestamp=NOW,
            raw_payload_id="raw-1",
        ),
    ]


def venue_event(event_ticker, occurrence):
    """Both sides of a moneyline event; the matcher requires the exact participant set."""
    stamp = occurrence.isoformat().replace("+00:00", "Z")
    return [
        {
            "ticker": f"{event_ticker}-BUF",
            "event_ticker": event_ticker,
            "yes_sub_title": "Buffalo",
            "occurrence_datetime": stamp,
            "status": "active",
        },
        {
            "ticker": f"{event_ticker}-DET",
            "event_ticker": event_ticker,
            "yes_sub_title": "Detroit",
            "occurrence_datetime": stamp,
            "status": "active",
        },
    ]


def test_start_window_admits_venue_end_times_and_rejects_other_dates():
    start = NOW + timedelta(hours=2)
    assert start_matches(start, {"occurrence_datetime": start.isoformat()})
    # observed venue occurrence = kickoff + 3h
    assert start_matches(start, {"occurrence_datetime": (start + timedelta(hours=3)).isoformat()})
    # a market for the same teams two days later must not match
    assert not start_matches(
        start, {"occurrence_datetime": (start + timedelta(days=2)).isoformat()}
    )
    assert not start_matches(start, {})
    assert START_WINDOW_SECONDS == 6 * 3600


def test_moneyline_proposal_requires_a_temporally_consistent_market():
    start = NOW + timedelta(hours=1)
    quotes = owls_market(start)
    same_game = venue_event("KXNFLGAME-26SEP18BUFDET", start + timedelta(hours=3))
    other_date = venue_event("KXNFLGAME-26SEP20BUFDET", start + timedelta(days=2))
    undated = {
        "ticker": "KXNFLGAME-X-BUF",
        "event_ticker": "KXNFLGAME-X",
        "yes_sub_title": "Buffalo",
    }

    matched = proposals(quotes, same_game)
    assert [p["kalshi_market"]["ticker"] for p in matched] == ["KXNFLGAME-26SEP18BUFDET-BUF"]
    assert proposals(quotes, other_date) == []
    assert proposals(quotes, [undated]) == []
    # with both dates present only the consistent one is proposed
    both = proposals(quotes, same_game + other_date)
    assert [p["kalshi_market"]["ticker"] for p in both] == ["KXNFLGAME-26SEP18BUFDET-BUF"]


def test_a_provider_market_pairing_with_two_venue_events_is_dropped():
    # Same-day repeat pairing (an MLB doubleheader): game 1's venue occurrence is 3 h before
    # game 2's provider start and game 2's is 3 h after it, so both sit inside the window.
    # Pricing either from game 2's odds could value game 1's in-play contract (bug hunt C1).
    start = NOW + timedelta(hours=1)
    quotes = owls_market(start)
    game1 = venue_event("KXNFLGAME-26SEP18BUFDETG1", start - timedelta(hours=3))
    game2 = venue_event("KXNFLGAME-26SEP18BUFDETG2", start + timedelta(hours=3))
    assert len(proposals(quotes, game2)) == 1
    assert proposals(quotes, game1 + game2) == []


def test_each_venue_date_is_parsed_once_however_many_provider_markets(monkeypatch):
    # 2026-12-05: proposals re-parsed every venue date once per provider market (1.3 million
    # parses, 4-8 s a cycle). The result must not depend on the cache.
    from nfr import sports

    calls = []
    real = sports.utc

    def counting(value):
        calls.append(value)
        return real(value)

    venue = venue_event("KXNFLGAME-A", NOW + timedelta(hours=4)) + venue_event(
        "KXNFLGAME-B", NOW + timedelta(days=2)
    )
    quotes = []
    for hours in range(1, 6):  # five provider games, same teams, different starts
        quotes += owls_market(NOW + timedelta(hours=hours))
    expected = proposals(quotes, venue)
    monkeypatch.setattr(sports, "utc", counting)
    assert proposals(quotes, venue) == expected
    assert len(calls) == len(venue)


def _spread_quotes(league, home, away, strike, start):
    event = Event(league=league, scheduled_start=start, home_team=home, away_team=away)
    market = Market(event=event, market_type="SPREAD", strike=Decimal(strike))
    return [
        Quote(
            market=market,
            source="pinnacle",
            provider_event_id="ev-w",
            side=side,
            odds_decimal=Decimal("1.95"),
            source_timestamp=NOW,
            received_timestamp=NOW,
            processed_timestamp=NOW,
            raw_payload_id="raw-w",
        )
        for side in ("HOME", "AWAY")
    ]


def _nba_wizards_spread(start):
    stamp = start.isoformat().replace("+00:00", "Z")
    return [
        {
            "ticker": "KXNBASPREAD-26DEC06WASNYK-WAS11",
            "event_ticker": "KXNBASPREAD-26DEC06WASNYK",
            "yes_sub_title": "Washington wins by over 10.5 Points",
            "floor_strike": 10.5,
            "strike_type": "greater",
            "rules_primary": "If Washington wins the Washington vs New York professional "
            "basketball game by over 10.5 points, then the market resolves to Yes.",
            "occurrence_datetime": stamp,
            "status": "active",
        }
    ]


def test_a_college_game_is_never_paired_with_an_nba_contract():
    """2026-12-08 data audit: NCAAB N Dakota St at Washington St was priced against the NBA's
    Wizards-at-Knicks spread at the same start (a 6c ask against a 50c fair)."""

    start = NOW + timedelta(hours=1)
    quotes = _spread_quotes("NCAAB", "Washington St", "N Dakota St", "-10.5", start)
    assert proposals(quotes, _nba_wizards_spread(start)) == []


def test_a_name_prefix_never_matches_the_start_of_a_longer_word():
    from nfr.sports import _event_rule_matches, series_league

    rule = "If Washington wins the Washington vs New York professional basketball game"
    assert not _event_rule_matches(rule, "Washington St", "N Dakota St", "NCAAB")
    assert _event_rule_matches(rule, "Washington Wizards", "New York Knicks", "NBA")
    assert series_league("KXNBASPREAD") == "NBA" and series_league("KXNCAAMBGAME") == "NCAAB"
    assert series_league("EVT") is None
