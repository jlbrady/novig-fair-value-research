"""Explicit sport profiles and candidate matching; milestone verification is separate."""

from collections import defaultdict
from decimal import Decimal

from nfr.config import Providers
from nfr.domain import utc

PROFILES = {
    "NFL": (
        "nfl",
        "americanfootball_nfl",
        "americanfootball",
        "INCLUDING_OVERTIME",
        "NFL",
        None,
        ("spreads",),
        "KXNFLSPREAD",
    ),
    "MLB": (
        "mlb",
        "baseball_mlb",
        "baseball",
        "INCLUDING_EXTRA_INNINGS",
        "MLB",
        None,
        ("h2h", "totals"),
        "KXMLBGAME",
    ),
    "EPL": (
        "soccer",
        "soccer",
        "soccer",
        "REGULATION_ONLY",
        "England - Premier League",
        "England - Premier League",
        ("totals",),
        "KXEPLTOTAL",
    ),
    "UCL": (
        "soccer",
        "soccer",
        "soccer",
        "REGULATION_ONLY",
        "UEFA - Champions League",
        "UEFA - Champions League",
        ("totals",),
        "KXUCLTOTAL",
    ),
    "ATP": ("tennis", "tennis", "tennis", "MATCH_WINNER", "ATP", None, ("h2h",), "KXATPMATCH"),
    "WTA": ("tennis", "tennis", "tennis", "MATCH_WINNER", "WTA", None, ("h2h",), "KXWTAMATCH"),
    "NBA": (
        "nba",
        "basketball_nba",
        "basketball",
        "INCLUDING_OVERTIME",
        "NBA",
        None,
        ("h2h",),
        "KXNBAGAME",
    ),
    "NHL": (
        "nhl",
        "icehockey_nhl",
        "icehockey",
        "INCLUDING_OVERTIME_SHOOTOUT",
        "NHL",
        None,
        ("h2h",),
        "KXNHLGAME",
    ),
    "NCAAF": (
        "ncaaf",
        "americanfootball_ncaaf",
        "americanfootball",
        "INCLUDING_OVERTIME",
        "NCAA",
        None,
        ("h2h",),
        "KXNCAAFGAME",
    ),
}

ALIASES = {
    "MLB": {
        "Chicago White Sox": "Chicago WS",
        "Detroit Tigers": "Detroit",
        "Texas Rangers": "Texas",
        "Boston Red Sox": "Boston",
        "New York Mets": "New York M",
        "Philadelphia Phillies": "Philadelphia",
        "Los Angeles Angels": "Los Angeles A",
        "Minnesota Twins": "Minnesota",
    },
    "NFL": {
        "Buffalo Bills": "Buffalo",
        "Detroit Lions": "Detroit",
        "Atlanta Falcons": "Atlanta",
        "Carolina Panthers": "Carolina",
        "San Francisco 49ers": "San Francisco",
        "Miami Dolphins": "Miami",
        "Denver Broncos": "Denver",
        "Jacksonville Jaguars": "Jacksonville",
        "Tennessee Titans": "Tennessee",
        "Philadelphia Eagles": "Philadelphia",
        "Los Angeles Chargers": "Los Angeles C",
        "Las Vegas Raiders": "Las Vegas",
        "Chicago Bears": "Chicago",
        "Minnesota Vikings": "Minnesota",
        "New England Patriots": "New England",
        "Pittsburgh Steelers": "Pittsburgh",
    },
    "EPL": {
        "Tottenham Hotspur": "Tottenham",
        "Wolverhampton Wanderers": "Wolverhampton",
        "Nottingham Forest": "Nottingham",
    },
}


def profile(league):
    sport, key, canonical_sport, rules, query, exact, markets, _ = PROFILES[league]
    return Providers(
        primary_provider="owls_insight",
        owls_sport=sport,
        owls_league=query,
        sport_key=key,
        event_sport=canonical_sport,
        canonical_rules=rules,
        league=league,
        exact_provider_league=exact,
        markets=markets,
        rules_confirmed=True,
        event_refresh_policy=True,
    )


# Venue ``occurrence_datetime`` is the expected end of the event, not its start: for the
# 2026-09-18T00:15Z NFL kickoff it reads 03:15Z, and for a 2026-09-18T01:38Z MLB first pitch it
# reads 04:38Z. A discovery proposal therefore needs a window, not an equality test. Six hours
# admits every observed start/occurrence offset and still rejects the failure this exists to
# catch: the same teams playing on a different date were being matched to each other, which
# manufactures a cross-date "edge" out of two unrelated games.
START_WINDOW_SECONDS = 6 * 3600


def occurrence_offset_seconds(scheduled_start, market):
    """Seconds between a provider start time and the venue's recorded occurrence, or ``None``.

    ``None`` means the market cannot be temporally identified, so it never matches.
    """
    raw = market.get("occurrence_datetime")
    if not raw:
        return None
    return abs((utc(raw) - scheduled_start).total_seconds())


def start_matches(scheduled_start, market, window_seconds=START_WINDOW_SECONDS):
    offset = occurrence_offset_seconds(scheduled_start, market)
    return offset is not None and offset <= window_seconds


def proposals(quotes, markets):
    """Only exact aliases/participant sets, main lines and a temporally consistent event.

    No fuzzy matching and no approval. A candidate whose venue occurrence time is missing or
    further than ``START_WINDOW_SECONDS`` from the provider's scheduled start is dropped: a
    missed opportunity is preferable to a false semantic match.
    """
    groups = defaultdict(list)
    for m in markets:
        groups[m["event_ticker"]].append(m)
    result = []
    seen = set()
    for q in quotes:
        market, event = q.market, q.market.event
        if market.key in seen:
            continue
        seen.add(market.key)
        aliases = ALIASES.get(event.league, {})
        home = aliases.get(event.home_team, event.home_team)
        away = aliases.get(event.away_team, event.away_team)
        for ticker, candidates in groups.items():
            candidates = [m for m in candidates if start_matches(event.scheduled_start, m)]
            if not candidates:
                continue
            if market.market_type == "MONEY":
                if {m.get("yes_sub_title") for m in candidates} != {home, away}:
                    continue
                chosen = next(m for m in candidates if m["yes_sub_title"] == home)
                side = "HOME"
            else:
                pair = (f"{home} vs {away}", f"{away} vs {home}")
                line = abs(market.strike) if market.market_type == "SPREAD" else market.strike
                matches = [
                    m
                    for m in candidates
                    if m.get("floor_strike") is not None
                    and Decimal(str(m["floor_strike"])) == line
                    and m.get("strike_type") == "greater"
                    and any(p in m.get("rules_primary", "") for p in pair)
                ]
                if market.market_type == "SPREAD":
                    favored = home if market.strike < 0 else away
                    matches = [
                        m
                        for m in matches
                        if m.get("yes_sub_title") == f"{favored} wins by over {line} points"
                    ]
                    side = "HOME" if market.strike < 0 else "AWAY"
                else:
                    side = "OVER"
                    matches = [m for m in matches if m.get("yes_sub_title", "").startswith("Over ")]
                if len(matches) != 1:
                    continue
                chosen = matches[0]
            result.append(
                {
                    "market": market,
                    "kalshi_market": chosen,
                    "yes_side": side,
                    "event_ticker": ticker,
                    "series_ticker": ticker.split("-")[0],
                }
            )
    return result


def verify_start(proposal, response):
    matching = [
        m
        for m in response.get("milestones", [])
        if proposal["event_ticker"] in m.get("related_event_tickers", [])
    ]
    return (
        len(matching) == 1
        and utc(matching[0]["start_date"]) == proposal["market"].event.scheduled_start
    )
