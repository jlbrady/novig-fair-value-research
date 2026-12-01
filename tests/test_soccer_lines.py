"""Soccer totals and Asian-handicap spreads, main and alternate lines (2026-12-01).

Owls publishes soccer alternates without per-line ``last_seen`` (0 of ~87k on 2026-11-17/18),
so the ladder is accepted only as a whole contiguous quarter-goal window around the current
main line (``nfr.providers._unsighted_ladder``). Kalshi words soccer spreads "wins by more
than 1.5 goals".
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from nfr.providers import _alternate_points, normalize
from nfr.sports import proposals
from research.board_census import census_config

NOW = datetime(2026, 11, 29, 11, 0, tzinfo=UTC)
KICKOFF = datetime(2026, 11, 29, 14, 5, tzinfo=UTC)
LAST_SEEN = "2026-11-29T10:59:30Z"

# Brighton -1 (Pinnacle, 2026-11-18): the real ladder shape, alternates -2 .. 0.
HOME_LADDER = {
    "name": "Brighton",
    "price": -109,
    "point": -1,
    "alternateLines": [
        {"point": -2, "price": 284},
        {"point": -1.75, "price": 194},
        {"point": -1.5, "price": 148},
        {"point": -1.25, "price": 120},
        {"point": -0.75, "price": -145},
        {"point": -0.5, "price": -182},
        {"point": -0.25, "price": -260},
        {"point": 0, "price": -437},
    ],
}
AWAY_LADDER = {
    "name": "Newcastle United",
    "price": -107,
    "point": 1,
    "alternateLines": [
        {"point": 0, "price": 326},
        {"point": 0.25, "price": 205},
        {"point": 0.5, "price": 150},
        {"point": 0.75, "price": 122},
        {"point": 1.25, "price": -143},
        {"point": 1.5, "price": -180},
        {"point": 1.75, "price": -245},
        {"point": 2, "price": -373},
    ],
}
REFERENCE = datetime(2026, 11, 29, 10, 59, 30, tzinfo=UTC)


def test_a_contiguous_ladder_around_the_main_line_is_kept_whole():
    points = _alternate_points(HOME_LADDER, REFERENCE)
    assert set(points) == {Decimal(str(a["point"])) for a in HOME_LADDER["alternateLines"]}


def test_a_gapped_or_distant_ladder_is_dropped_whole():
    gapped = {**HOME_LADDER, "alternateLines": HOME_LADDER["alternateLines"][:3]}  # -2,-1.75,-1.5
    assert _alternate_points(gapped, REFERENCE) == {}
    stale = {
        **HOME_LADDER,
        "alternateLines": [*HOME_LADDER["alternateLines"], {"point": -3.5, "price": 900}],
    }
    assert _alternate_points(stale, REFERENCE) == {}


def test_a_ladder_priced_the_wrong_way_is_dropped():
    inverted = {
        **HOME_LADDER,
        "alternateLines": [
            {**alt, "price": 400} if alt["point"] == -0.5 else alt
            for alt in HOME_LADDER["alternateLines"]
        ],
    }
    # -0.5 at +400 would be less likely than -1.5 at +148: impossible for a live ladder.
    assert _alternate_points(inverted, REFERENCE) == {}


def test_sighted_feeds_keep_the_per_line_rule():
    sighted = {
        **HOME_LADDER,
        "alternateLines": [
            {"point": -1.5, "price": 148, "last_seen": LAST_SEEN},
            {"point": -2.5, "price": 400, "last_seen": "2026-11-29T08:00:00Z"},  # withdrawn
            {"point": -0.5, "price": -182},  # unverifiable beside sighted lines
        ],
    }
    assert set(_alternate_points(sighted, REFERENCE)) == {Decimal("-1.5")}


def owls_event():
    return {
        "id": "1640217307",
        "sport_key": "soccer",
        "league": "England - Premier League",
        "commence_time": KICKOFF.isoformat().replace("+00:00", "Z"),
        "home_team": "Brighton",
        "away_team": "Newcastle United",
        "status": "scheduled",
        "isLive": False,
        "freshness": {"refreshedAt": int((NOW - timedelta(seconds=30)).timestamp() * 1000)},
        "bookmakers": [
            {
                "key": "pinnacle",
                "last_update": "2026-11-29T10:59:00Z",
                "markets": [
                    {
                        "key": "spreads",
                        "last_update": "2026-11-29T10:59:00Z",
                        "last_seen": LAST_SEEN,
                        "outcomes": [HOME_LADDER, AWAY_LADDER],
                    }
                ],
            }
        ],
    }


def kalshi_spread(code, team, line):
    return {
        "ticker": f"KXEPLSPREAD-26NOV29BHANEW-{code}{int(line + Decimal('0.5'))}",
        "event_ticker": "KXEPLSPREAD-26NOV29BHANEW",
        "yes_sub_title": f"{team} wins by more than {line} goals",
        "floor_strike": str(line),
        "strike_type": "greater",
        "rules_primary": (
            f"If {team} wins by more than {line} goals in the Brighton vs Newcastle United "
            "professional EPL soccer game originally scheduled for Nov 29, 2026 after 90 "
            "minutes plus stoppage time"
        ),
        "occurrence_datetime": (KICKOFF + timedelta(hours=3)).isoformat(),
    }


def test_soccer_spread_alternates_match_kalshis_goal_wording():
    quotes, failures = normalize(
        [owls_event()],
        NOW,
        NOW,
        "raw-1",
        census_config("EPL"),
        provider="owls_insight",
        odds_format="american",
    )
    assert not failures
    strikes = {q.market.strike for q in quotes}
    # Main -1 is push-capable (unsupported); the mirrored half-point alternates remain.
    # Strikes are home-anchored: Brighton -1.5 / Newcastle +1.5, and -0.5 / +0.5.
    assert strikes == {Decimal("-1.5"), Decimal("-0.5")}
    contracts = [
        kalshi_spread("BHA", "Brighton", Decimal("1.5")),
        kalshi_spread("NEW", "Newcastle United", Decimal("1.5")),
    ]
    matched = {
        (p["market"].strike, p["kalshi_market"]["ticker"]) for p in proposals(quotes, contracts)
    }
    # Home -0.5 is "Brighton wins": the result contract, never a Kalshi spread.
    assert matched == {(Decimal("-1.5"), "KXEPLSPREAD-26NOV29BHANEW-BHA2")}
