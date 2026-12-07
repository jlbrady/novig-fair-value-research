"""Multi-sport paper coverage and lifecycle policy tests; no provider calls."""

import copy
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from nfr.owls import SUPPORTED_REALTIME_SPORTS
from nfr.paper_demo import process_scan_rows
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow, EventRow
from nfr.providers import normalize
from nfr.sports import PAPER_LEAGUE_PRIORITY, PROFILES, profile, proposals, settlement_policy
from research.board_census import (
    DEFAULT_LEAGUES,
    SERIES_BY_LEAGUE,
    coverage_by_league,
)
from tests.test_services import scan_row

NOW = datetime(2026, 11, 14, 3, 0, tzinfo=UTC)


@pytest.fixture
def multisport_store(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'multisport-paper.db'}")
    db.init_db()
    return tmp_path


def paper_row(league, ticker, sport, **overrides):
    row = scan_row(
        league=league,
        sport=sport,
        kalshi_ticker=ticker,
        kalshi_event_ticker=ticker.rsplit("-", 1)[0],
        scheduled_start="2026-11-15T00:00:00+00:00",  # inside the 3-day start window
        latest_quote_received_at="2026-11-14T02:59:55+00:00",
        scored_after_receipt=True,
        source_age_seconds="5",
        net_edge="0.0400",
        required_threshold="0",
        scoring_version="v3-robust-devig",
        settlement_supported=True,
    )
    row.update(overrides)
    row.setdefault("robust_fair_probability", row["fair_probability"])
    return row


def test_discovery_prioritizes_hockey_and_basketball_and_models_their_families():
    assert DEFAULT_LEAGUES == PAPER_LEAGUE_PRIORITY
    assert DEFAULT_LEAGUES[:3] == ("NHL", "NBA", "NCAAB")
    assert set(PAPER_LEAGUE_PRIORITY) == set(PROFILES)
    assert profile("NCAAB").owls_sport == "ncaab"
    assert profile("NCAAB").sport_key == "basketball_ncaab"
    assert {"nhl", "nba", "ncaab"}.issubset(SUPPORTED_REALTIME_SPORTS)
    for league in ("NHL", "NBA", "NCAAB"):
        assert {"h2h", "spreads", "totals"}.issubset(profile(league).markets)
        assert len(SERIES_BY_LEAGUE[league]) == 3


def test_ncaab_source_payload_normalizes_with_overtime_semantics():
    event = copy.deepcopy(
        json.loads(Path("tests/fixtures/owls_response.json").read_text())["data"][0]
    )
    # Pinnacle labels men's college basketball "NCAA" (observed 2026-12-02), not "NCAAB".
    event.update(sport_key="basketball_ncaab", league="NCAA")

    quotes, failures = normalize(
        [event],
        datetime(2026, 9, 18, tzinfo=UTC),
        datetime(2026, 9, 18, tzinfo=UTC),
        "raw-ncaab",
        profile("NCAAB"),
        provider="owls_insight",
        odds_format="american",
    )

    assert quotes
    assert not failures
    assert {quote.market.event.sport for quote in quotes} == {"basketball"}
    assert {quote.market.event.rules for quote in quotes} == {"INCLUDING_OVERTIME"}


@pytest.mark.parametrize(
    ("league", "market_type", "rule"),
    [
        ("NHL", "TOTAL", "INCLUDING_OVERTIME_SHOOTOUT"),
        ("NBA", "SPREAD", "INCLUDING_OVERTIME"),
        ("NCAAB", "MONEY", "INCLUDING_OVERTIME"),
        ("MLB", "MONEY", "INCLUDING_EXTRA_INNINGS"),
        ("EPL", "TOTAL", "REGULATION_ONLY"),
    ],
)
def test_paper_settlement_policy_matches_sport_rules(league, market_type, rule):
    policy, gap = settlement_policy(league, market_type)

    assert gap is None
    assert policy["rules"] == rule
    assert policy["period"] == "FULL_GAME"
    assert policy["exceptional_result"] == "unresolved"


def test_unsupported_market_lifecycle_fails_closed():
    policy, gap = settlement_policy("ATP", "SPREAD")

    assert policy is None
    assert "unsupported" in gap
    # The three-way result is supported since ssd-paper-ev 2.5.0 (nfr.three_way).
    policy, gap = settlement_policy("EPL", "MONEY")
    assert policy is not None and policy["rules"] == "REGULATION_ONLY" and gap is None


def test_spread_matching_uses_line_and_participant_not_sport_specific_title_unit():
    start = datetime(2026, 11, 15, 0, tzinfo=UTC)
    event = SimpleNamespace(
        league="NHL",
        sport="icehockey",
        home_team="Boston Bruins",
        away_team="New York Rangers",
        scheduled_start=start,
    )
    quote = SimpleNamespace(
        market=SimpleNamespace(
            key="nhl-spread",
            market_type="SPREAD",
            strike=Decimal("-1.5"),
            event=event,
        )
    )
    kalshi = {
        "ticker": "KXNHLSPREAD-TEST-BOS",
        "event_ticker": "KXNHLSPREAD-TEST",
        "occurrence_datetime": start.isoformat(),
        "floor_strike": 1.5,
        "strike_type": "greater",
        "rules_primary": "Boston vs New York R professional hockey",
        "yes_sub_title": "Boston wins by over 1.5 goals",
    }

    matched = proposals([quote], [kalshi])

    assert len(matched) == 1
    assert matched[0]["yes_side"] == "HOME"


def test_nba_and_nhl_city_aliases_are_exact_provider_venue_mappings():
    start = datetime(2026, 11, 15, 0, tzinfo=UTC)
    for league, home, away, home_short, away_short in (
        (
            "NBA",
            "Los Angeles Clippers",
            "Golden State Warriors",
            "Los Angeles C",
            "Golden State",
        ),
        ("NHL", "New York Rangers", "Vegas Golden Knights", "New York R", "Vegas"),
    ):
        event = SimpleNamespace(
            league=league,
            sport="basketball" if league == "NBA" else "icehockey",
            home_team=home,
            away_team=away,
            scheduled_start=start,
        )
        quote = SimpleNamespace(
            market=SimpleNamespace(
                key=f"{league}-money",
                market_type="MONEY",
                strike=None,
                event=event,
            )
        )
        markets = [
            {
                "ticker": f"{league}-HOME",
                "event_ticker": f"{league}-EVENT",
                "occurrence_datetime": start.isoformat(),
                "yes_sub_title": home_short,
            },
            {
                "ticker": f"{league}-AWAY",
                "event_ticker": f"{league}-EVENT",
                "occurrence_datetime": start.isoformat(),
                "yes_sub_title": away_short,
            },
        ]

        matched = proposals([quote], markets)

        assert len(matched) == 1
        assert matched[0]["yes_side"] == "HOME"
        assert matched[0]["kalshi_market"]["yes_sub_title"] == home_short


def test_college_spread_matches_exact_school_subject_and_half_point_line():
    start = datetime(2026, 11, 15, 0, tzinfo=UTC)
    event = SimpleNamespace(
        league="NCAAB",
        sport="basketball",
        home_team="Duke Blue Devils",
        away_team="Michigan Wolverines",
        scheduled_start=start,
    )
    quote = SimpleNamespace(
        market=SimpleNamespace(
            key="ncaab-spread",
            market_type="SPREAD",
            strike=Decimal("-3.5"),
            event=event,
        )
    )
    market = {
        "ticker": "KXNCAAMBSPREAD-TEST-DUKE",
        "event_ticker": "KXNCAAMBSPREAD-TEST",
        "occurrence_datetime": start.isoformat(),
        "floor_strike": 3.5,
        "strike_type": "greater",
        "rules_primary": "If Duke wins by over 3.5 in Duke vs Michigan",
        "yes_sub_title": "Duke wins by over 3.5 points",
    }

    matched = proposals([quote], [market])

    assert len(matched) == 1
    assert matched[0]["yes_side"] == "HOME"


def test_replay_and_restart_are_idempotent_across_three_sports(multisport_store):
    rows = [
        paper_row("NHL", "KXNHLGAME-TEST-HOME", "icehockey"),
        paper_row("NBA", "KXNBAGAME-TEST-HOME", "basketball"),
        paper_row("NCAAB", "KXNCAAMBGAME-TEST-HOME", "basketball"),
    ]

    first = process_scan_rows(rows, now=NOW)
    replay = process_scan_rows(rows, now=NOW.replace(minute=5))
    db.init_db()
    restart = process_scan_rows(rows, now=NOW.replace(minute=10))

    assert first["opened"] == 3
    assert replay["duplicates"] == 3 and replay["opened"] == 0
    assert restart["duplicates"] == 3 and restart["opened"] == 0
    with db.session_scope() as session:
        trades = session.scalars(select(DemoTradeRow)).all()
        leagues = {session.get(EventRow, trade.event_id).league for trade in trades}
    assert leagues == {"NHL", "NBA", "NCAAB"}
    assert len(trades) == 3


def test_cycle_coverage_reports_each_league_and_rejection_reasons():
    rows = [
        paper_row("NHL", "KXNHLGAME-TEST-HOME", "icehockey"),
        paper_row("NBA", "KXNBAGAME-TEST-HOME", "basketball"),
        paper_row(
            "NCAAB",
            "KXNCAAMBGAME-TEST-HOME",
            "basketball",
            net_edge="-0.0100",
        ),
    ]
    rows[0]["settlement_policy"] = "FULL_GAME:INCLUDING_OVERTIME_SHOOTOUT"
    rows[1]["settlement_policy"] = "FULL_GAME:INCLUDING_OVERTIME"
    rows[2]["settlement_policy"] = "FULL_GAME:INCLUDING_OVERTIME"
    quotes = [
        SimpleNamespace(
            provider_event_id=f"{row['league']}-event",
            market=SimpleNamespace(event=SimpleNamespace(league=row["league"])),
        )
        for row in rows
    ]
    paper = {
        "decisions": [
            {"league": "NHL", "outcome": "opened"},
            {"league": "NBA", "outcome": "opened"},
            {"league": "NCAAB", "outcome": "rejected", "reason": "net edge below threshold"},
        ]
    }

    summary = coverage_by_league(DEFAULT_LEAGUES[:3], quotes, rows, paper)

    assert summary["NHL"]["events"] == 1
    assert summary["NHL"]["positive_net_ev_candidates"] == 1
    assert summary["NBA"]["paper_entries_created"] == 1
    assert summary["NCAAB"]["positive_net_ev_candidates"] == 0
    assert summary["NCAAB"]["rejection_reasons"] == {"net edge below threshold": 1}
    assert summary["NHL"]["venue_series"] == [
        "KXNHLGAME",
        "KXNHLSPREAD",
        "KXNHLTOTAL",
    ]
