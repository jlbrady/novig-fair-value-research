"""Explicit sport profiles and candidate matching; milestone verification is separate."""

import re
from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from nfr.config import Providers
from nfr.domain import utc
from nfr.three_way import is_three_way_league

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
        ("h2h", "spreads", "totals"),
        "KXMLBGAME",
    ),
    "EPL": (
        "soccer",
        "soccer",
        "soccer",
        "REGULATION_ONLY",
        "England - Premier League",
        "England - Premier League",
        ("h2h", "spreads", "totals"),
        "KXEPLTOTAL",
    ),
    "UCL": (
        "soccer",
        "soccer",
        "soccer",
        "REGULATION_ONLY",
        "UEFA - Champions League",
        "UEFA - Champions League",
        ("h2h", "spreads", "totals"),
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
        ("h2h", "spreads", "totals"),
        "KXNBAGAME",
    ),
    "NHL": (
        "nhl",
        "icehockey_nhl",
        "icehockey",
        "INCLUDING_OVERTIME_SHOOTOUT",
        "NHL",
        None,
        ("h2h", "spreads", "totals"),
        "KXNHLGAME",
    ),
    "NCAAF": (
        "ncaaf",
        "americanfootball_ncaaf",
        "americanfootball",
        "INCLUDING_OVERTIME",
        "NCAA",
        # Exact: Pinnacle's FBS label. Football and basketball are also told apart by
        # sport_key (americanfootball_ncaaf vs basketball_ncaab); women's games never pass.
        "NCAA",
        ("h2h", "spreads", "totals"),
        "KXNCAAFGAME",
    ),
    "NCAAB": (
        "ncaab",
        "basketball_ncaab",
        "basketball",
        "INCLUDING_OVERTIME",
        # Owls/Pinnacle file college basketball under league "NCAA" (as football); a
        # league=NCAAB filter returns an empty feed (available: false) on every poll.
        "NCAA",
        # Exact, so a women's game ("NCAA Women", "NCAAW", ...) can never be priced against
        # Kalshi's men's KXNCAAMB* contracts; sport_key keeps football out.
        "NCAA",
        ("h2h", "spreads", "totals"),
        "KXNCAAMBGAME",
    ),
}

# Hockey and basketball lead the demo rotation. The remaining configured routes follow so one
# league cannot consume the whole allowance merely by appearing first.
PAPER_LEAGUE_PRIORITY = ("NHL", "NBA", "NCAAB", "NFL", "MLB", "NCAAF", "EPL", "UCL", "ATP", "WTA")

# Paper entries require a full-game binary Kalshi contract whose normal result can be read from the
# public market record. Exceptional/void/scalar outcomes are never guessed: they remain unresolved.
SETTLEMENT_POLICIES = {
    league: {
        "market_types": ("MONEY", "SPREAD", "TOTAL"),
        "rules": PROFILES[league][3],
        "period": "FULL_GAME",
        "normal_result": "yes_or_no",
        "exceptional_result": "unresolved",
        "push": "not_applicable_to_half_point_binary",
        "void": "unresolved_without_authoritative_venue_disposition",
        "paper_supported": True,
    }
    for league in PAPER_LEAGUE_PRIORITY
    if league not in {"EPL", "UCL"}
}
SETTLEMENT_POLICIES["EPL"] = {
    # MONEY is the three-way result (nfr.three_way): each of Kalshi's three binary contracts
    # settles yes/no on the result after 90 minutes plus stoppage time.
    # SPREAD is the half-point Asian handicap ("wins by more than 1.5 goals"): binary, no push.
    "market_types": ("MONEY", "SPREAD", "TOTAL"),
    "rules": "REGULATION_ONLY",
    "period": "FULL_GAME",
    "normal_result": "yes_or_no",
    "exceptional_result": "unresolved",
    "push": "not_applicable_to_half_point_binary",
    "void": "unresolved_without_authoritative_venue_disposition",
    "paper_supported": True,
}
SETTLEMENT_POLICIES["UCL"] = {
    # MONEY is the three-way result (nfr.three_way): each of Kalshi's three binary contracts
    # settles yes/no on the result after 90 minutes plus stoppage time.
    # SPREAD is the half-point Asian handicap ("wins by more than 1.5 goals"): binary, no push.
    "market_types": ("MONEY", "SPREAD", "TOTAL"),
    "rules": "REGULATION_ONLY",
    "period": "FULL_GAME",
    "normal_result": "yes_or_no",
    "exceptional_result": "unresolved",
    "push": "not_applicable_to_half_point_binary",
    "void": "unresolved_without_authoritative_venue_disposition",
    "paper_supported": True,
}
for tennis_league in ("ATP", "WTA"):
    SETTLEMENT_POLICIES[tennis_league]["market_types"] = ("MONEY",)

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
    "NBA": {
        "Atlanta Hawks": "Atlanta",
        "Boston Celtics": "Boston",
        "Brooklyn Nets": "Brooklyn",
        "Charlotte Hornets": "Charlotte",
        "Chicago Bulls": "Chicago",
        "Cleveland Cavaliers": "Cleveland",
        "Dallas Mavericks": "Dallas",
        "Denver Nuggets": "Denver",
        "Detroit Pistons": "Detroit",
        "Golden State Warriors": "Golden State",
        "Houston Rockets": "Houston",
        "Indiana Pacers": "Indiana",
        "Los Angeles Clippers": "Los Angeles C",
        "Los Angeles Lakers": "Los Angeles L",
        "Memphis Grizzlies": "Memphis",
        "Miami Heat": "Miami",
        "Milwaukee Bucks": "Milwaukee",
        "Minnesota Timberwolves": "Minnesota",
        "New Orleans Pelicans": "New Orleans",
        "New York Knicks": "New York",
        "Oklahoma City Thunder": "Oklahoma City",
        "Orlando Magic": "Orlando",
        "Philadelphia 76ers": "Philadelphia",
        "Phoenix Suns": "Phoenix",
        "Portland Trail Blazers": "Portland",
        "Sacramento Kings": "Sacramento",
        "San Antonio Spurs": "San Antonio",
        "Toronto Raptors": "Toronto",
        "Utah Jazz": "Utah",
        "Washington Wizards": "Washington",
    },
    "NHL": {
        "Anaheim Ducks": "Anaheim",
        "Boston Bruins": "Boston",
        "Buffalo Sabres": "Buffalo",
        "Calgary Flames": "Calgary",
        "Carolina Hurricanes": "Carolina",
        "Chicago Blackhawks": "Chicago",
        "Colorado Avalanche": "Colorado",
        "Columbus Blue Jackets": "Columbus",
        "Dallas Stars": "Dallas",
        "Detroit Red Wings": "Detroit",
        "Edmonton Oilers": "Edmonton",
        "Florida Panthers": "Florida",
        "Los Angeles Kings": "Los Angeles",
        "Minnesota Wild": "Minnesota",
        "Montreal Canadiens": "Montreal",
        "Nashville Predators": "Nashville",
        "New Jersey Devils": "New Jersey",
        "New York Islanders": "New York I",
        "New York Rangers": "New York R",
        "Ottawa Senators": "Ottawa",
        "Philadelphia Flyers": "Philadelphia",
        "Pittsburgh Penguins": "Pittsburgh",
        "San Jose Sharks": "San Jose",
        "Seattle Kraken": "Seattle",
        "St. Louis Blues": "St. Louis",
        "Tampa Bay Lightning": "Tampa Bay",
        "Toronto Maple Leafs": "Toronto",
        "Utah Mammoth": "Utah",
        "Vancouver Canucks": "Vancouver",
        "Vegas Golden Knights": "Vegas",
        "Washington Capitals": "Washington",
        "Winnipeg Jets": "Winnipeg",
    },
    "EPL": {
        "Tottenham Hotspur": "Tottenham",
        "Wolverhampton Wanderers": "Wolverhampton",
        "Nottingham Forest": "Nottingham",
    },
    # Pinnacle name -> Kalshi rule name, from KXUCLGAME listings of 2026-11-24/25.
    "UCL": {
        "RB Leipzig": "Leipzig",
        "PSV": "Eindhoven",
        "Sabah FK": "Sabah Masazir",
        "Internazionale": "Inter",
        "Bodo Glimt": "Bodoe/Glimt",
        "LASK Linz": "LASK",
        "Paris Saint-Germain": "PSG",
        "Borussia Dortmund": "Dortmund",
    },
}


# NCAAB: Pinnacle (Owls) lists college basketball by school with abbreviations; Kalshi's rules
# spell the school out. Reviewed 2026-12-02 against the 52 Pinnacle names of that night's feed
# and the 333 school names of Kalshi's open KXNCAAMBGAME markets: these 8 entries plus the
# trailing "St" -> "St." rule map every one of them. Kalshi says "Miami (FL)"/"Miami (OH)";
# Pinnacle's "Miami" is the Hurricanes. A pairing still needs both teams, the start window and
# a unique rule subject, so an unlisted abbreviation is a missed game, never a wrong one.
ALIASES["NCAAB"] = {
    "AR-Pine Bluff": "Arkansas-Pine Bluff",
    "C Arkansas": "Central Arkansas",
    "E Illinois": "Eastern Illinois",
    "FAU": "Florida Atlantic",
    "FIU": "Florida International",
    "Hou Christian": "Houston Christian",
    "Miami": "Miami (FL)",
    "Ohio State": "Ohio St.",
    # Kalshi KXNCAAMBTOTAL-26DEC05TARLPITT rule: "the Tarleton St. vs Pittsburgh men's college
    # basketball game" (2026-12-05); Pinnacle lists the school as "Pitt".
    "Pitt": "Pittsburgh",
}


def alias(league, team):
    """The venue's name for a provider participant: the reviewed table, else exact."""

    table = ALIASES.get(league, {})
    if team in table:
        return table[team]
    if league == "NCAAB" and team.endswith(" St"):
        return team + "."  # Pinnacle "Murray St" is Kalshi "Murray St."
    return team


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


def settlement_policy(league, market_type):
    """Explicit lifecycle support for a paper entry, or why it must remain out of scope."""

    policy = SETTLEMENT_POLICIES.get(str(league).upper())
    normalized = str(market_type).upper()
    if policy is None:
        return None, "league has no reviewed paper settlement policy"
    if normalized not in policy["market_types"]:
        return None, f"{normalized} lifecycle is unsupported for {league}"
    return policy, None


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


def _team_variants(team, league):
    """Exact naming variants observed for provider venues, never a fuzzy comparison."""

    variants = {team, alias(league, team)}
    words = team.split()
    variants.update(" ".join(words[:index]) for index in range(1, len(words) + 1))
    return variants


# Kalshi series prefix -> league. A venue event from another league's series is never a
# candidate (2026-12-08: NCAAB "N Dakota St at Washington St" was paired with the NBA's
# KXNBASPREAD-26DEC06WASNYK, whose rule reads "Washington vs New York": same start time,
# "Washington" a prefix of "Washington St" and "N" a prefix of "N Dakota St").
SERIES_LEAGUE_PREFIXES = {
    "KXNBA": "NBA",
    "KXNCAAMB": "NCAAB",
    "KXNCAAF": "NCAAF",
    "KXNFL": "NFL",
    "KXNHL": "NHL",
    "KXMLB": "MLB",
    "KXEPL": "EPL",
    "KXUCL": "UCL",
    "KXATP": "ATP",
    "KXWTA": "WTA",
}


def series_league(series: str) -> str | None:
    """The league a Kalshi series belongs to, or ``None`` when the prefix is unknown."""

    hits = [p for p in SERIES_LEAGUE_PREFIXES if series.upper().startswith(p)]
    return SERIES_LEAGUE_PREFIXES[max(hits, key=len)] if hits else None


def _names_pair(text, first, second):
    """``"<first> vs <second>"`` in ``text`` as whole names: a variant never matches the
    start of a longer word ("N" is not "New York")."""

    pattern = rf"(?<![\w.]){re.escape(first)} vs {re.escape(second)}(?![\w])"
    return re.search(pattern, text) is not None


def _event_rule_matches(text, home, away, league):
    homes = _team_variants(home, league)
    aways = _team_variants(away, league)
    return any(_names_pair(text, h, a) or _names_pair(text, a, h) for h in homes for a in aways)


def proposals(quotes, markets):
    """Only exact aliases/rule subjects, main lines and a temporally consistent event.

    No fuzzy matching and no approval. A candidate whose venue occurrence time is missing or
    further than ``START_WINDOW_SECONDS`` from the provider's scheduled start is dropped: a
    missed opportunity is preferable to a false semantic match. When the venue abbreviates
    ``yes_sub_title`` (for example NBA city names), the subject of its generated "If X wins..."
    rule must uniquely prefix one of the provider's full participant names.

    A provider market that pairs with more than one venue event is dropped entirely. The
    start window is symmetric because venue occurrence times are sometimes placeholders that
    precede the real start (observed: NCAAF 23:00Z for later kickoffs, NFL 21:00Z for a 21:25Z
    game), so the window alone cannot separate the two games of a same-day repeat pairing (an
    MLB doubleheader): game 2's pregame odds would otherwise price game 1's in-play contract.
    """
    groups = defaultdict(list)
    for m in markets:
        groups[m["event_ticker"]].append(m)
    # Per-call caches (2026-12-05 reaction-time work). Every venue date was re-parsed, and every
    # rule subject re-derived, once per provider market: ~240 market keys x ~5,500 contracts =
    # 1.3 million date parses, 98% of the scoring step (4-8 s a cycle on the server). The start
    # window depends only on the event's scheduled start, so it is computed once per start; the
    # matching rules themselves are unchanged.
    occurrences: dict[int, datetime | None] = {}
    subjects: dict[int, str | None] = {}
    near: dict[datetime, list[tuple[str, list]]] = {}

    def groups_near(scheduled_start):
        """``(event_ticker, contracts)`` with each event's contracts that pass
        :func:`start_matches`, in listing order; events with none are left out."""

        hit = near.get(scheduled_start)
        if hit is None:
            hit = []
            for ticker, members in groups.items():
                kept = []
                for m in members:
                    if id(m) not in occurrences:
                        raw = m.get("occurrence_datetime")
                        occurrences[id(m)] = utc(raw) if raw else None
                    occurred = occurrences[id(m)]
                    if (
                        occurred is not None
                        and abs((occurred - scheduled_start).total_seconds())
                        <= START_WINDOW_SECONDS
                    ):
                        kept.append(m)
                if kept:
                    hit.append((ticker, kept))
            near[scheduled_start] = hit
        return hit

    def rule_subject(candidate):
        if id(candidate) not in subjects:
            subjects[id(candidate)] = _rule_subject(candidate)
        return subjects[id(candidate)]

    result = []
    seen = set()
    for q in quotes:
        market, event = q.market, q.market.event
        if market.key in seen:
            continue
        seen.add(market.key)
        matched = []
        home = alias(event.league, event.home_team)
        away = alias(event.league, event.away_team)
        for ticker, candidates in groups_near(event.scheduled_start):
            owner = series_league(ticker.split("-")[0])
            if owner is not None and owner != event.league:
                continue
            if market.market_type == "MONEY" and is_three_way_league(event.league):
                triple = three_way_contracts(candidates, event)
                if triple is None:
                    continue
                matched.append(
                    [
                        {
                            "market": market,
                            "kalshi_market": contract,
                            "yes_side": yes_side,
                            "event_ticker": ticker,
                            "series_ticker": ticker.split("-")[0],
                        }
                        for yes_side, contract in triple.items()
                    ]
                )
                continue
            if market.market_type == "MONEY":
                # Venue rules name the full participant even when yes_sub_title is an
                # abbreviated city/team label. Prefer that exact rule reference before the
                # finite alias table so NBA, NHL and NCAAB do not require speculative aliases.
                # (rule_subject: the cached _rule_subject, defined above.) Each contract's
                # rule text and subject are read once for both the home and away test.
                home_folded, away_folded = home.casefold(), away.casefold()
                home_rules, away_rules = [], []
                for m in candidates:
                    rules = m.get("rules_primary") or ""
                    subject = rule_subject(m)
                    names_home = home in rules
                    names_away = away in rules
                    starts_home = bool(subject) and home_folded.startswith(subject)
                    starts_away = bool(subject) and away_folded.startswith(subject)
                    if (names_home and not names_away) or (starts_home and not starts_away):
                        home_rules.append(m)
                    if (names_away and not names_home) or (starts_away and not starts_home):
                        away_rules.append(m)
                if len(home_rules) == 1 and len(away_rules) == 1:
                    chosen = home_rules[0]
                elif {m.get("yes_sub_title") for m in candidates} == {home, away}:
                    chosen = next(m for m in candidates if m["yes_sub_title"] == home)
                else:
                    continue
                side = "HOME"
            else:
                line = abs(market.strike) if market.market_type == "SPREAD" else market.strike
                matches = [
                    m
                    for m in candidates
                    if m.get("floor_strike") is not None
                    and Decimal(str(m["floor_strike"])) == line
                    and m.get("strike_type") == "greater"
                    and _event_rule_matches(
                        m.get("rules_primary", ""),
                        event.home_team,
                        event.away_team,
                        event.league,
                    )
                ]
                if market.market_type == "SPREAD":
                    favored = home if market.strike < 0 else away
                    matches = [
                        m
                        for m in matches
                        # Venue titles use sport-specific units ("points", "goals", ...). The
                        # participant and exact half-point line are the semantic anchors.
                        # Soccer titles say "wins by more than 1.5 goals".
                        if any(
                            m.get("yes_sub_title", "").startswith(
                                f"{variant} wins by {wording} {line}"
                            )
                            for variant in _team_variants(favored, event.league)
                            for wording in ("over", "more than")
                        )
                    ]
                    side = "HOME" if market.strike < 0 else "AWAY"
                else:
                    side = "OVER"
                    matches = [m for m in matches if m.get("yes_sub_title", "").startswith("Over ")]
                if len(matches) != 1:
                    continue
                chosen = matches[0]
            matched.append(
                [
                    {
                        "market": market,
                        "kalshi_market": chosen,
                        "yes_side": side,
                        "event_ticker": ticker,
                        "series_ticker": ticker.split("-")[0],
                    }
                ]
            )
        if len(matched) == 1:
            result.extend(matched[0])
    return result


def _rule_subject(contract):
    text = (contract.get("rules_primary") or "").strip()
    if text.startswith("If ") and " wins " in text:
        return text[3:].split(" wins ", 1)[0].strip().casefold()
    return None


def three_way_contracts(candidates, event):
    """Kalshi's three result contracts for one soccer match, keyed by YES side, or ``None``.

    The venue event must hold exactly three contracts: one whose rule subject is the home
    team, one whose subject is the away team, and the "Tie" contract, each rule naming this
    exact match. Anything else (a missing or extra contract, an ambiguous subject) is not
    matched: a missed opportunity is preferable to a false semantic match.
    """

    if len(candidates) != 3 or len({c.get("ticker") for c in candidates}) != 3:
        return None
    homes = {event.home_team.casefold(), alias(event.league, event.home_team).casefold()}
    aways = {event.away_team.casefold(), alias(event.league, event.away_team).casefold()}

    def names(subject, teams):
        return any(team.startswith(subject) for team in teams)

    found = {}
    for contract in candidates:
        rules = contract.get("rules_primary") or ""
        if not _event_rule_matches(rules, event.home_team, event.away_team, event.league):
            return None
        subject = _rule_subject(contract)
        if rules.startswith("If Tie is the result") and contract.get("yes_sub_title") == "Tie":
            side = "DRAW"
        elif subject and names(subject, homes) and not names(subject, aways):
            side = "HOME"
        elif subject and names(subject, aways) and not names(subject, homes):
            side = "AWAY"
        else:
            return None
        if side in found:
            return None
        found[side] = contract
    return found if set(found) == {"HOME", "AWAY", "DRAW"} else None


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
