"""Isolated multi-sport paper-demo coverage and lifecycle checks."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from nfr.api.monitoring import _paper_coverage
from nfr.api.schemas import PerformanceSummaryDTO
from nfr.domain import Event, Market, Quote
from nfr.paper_demo import (
    PAPER_STRATEGY_ID,
    assess_row,
    process_scan_rows,
    settle_open_paper_trades,
)
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow, EventRow, OpportunityRow
from nfr.services import performance
from nfr.sports import PAPER_LEAGUE_PRIORITY, PROFILES, profile, proposals, settlement_policy
from research.board_census import DEFAULT_LEAGUES, SERIES_BY_LEAGUE, coverage_by_league
from tests.test_services import scan_row

NOW = datetime(2026, 11, 14, 3, 30, tzinfo=UTC)


def multi_sport_row(index, league="NBA", **overrides):
    values = {
        "scheduled_start": (NOW + timedelta(hours=3)).isoformat(),
        "received_at": NOW.isoformat(),
        "latest_quote_received_at": (NOW - timedelta(seconds=5)).isoformat(),
        "scored_after_receipt": True,
        "fair_valid": True,
        "source_age_seconds": "5",
        "fair_probability": "0.5600",
        "fee_per_contract": "0.0200",
        "allowance": "0.045",
        "raw_edge": "0.0600",
        "net_edge": "0.0400",
        "required_threshold": "0",
        "scoring_version": "v3-robust-devig",
        "settlement_supported": True,
        "event_rules": PROFILES[league][3],
        "league": league,
        "sport": PROFILES[league][2],
    }
    values.update(overrides)
    values.setdefault("robust_fair_probability", values.get("fair_probability", "0.5600"))
    return scan_row(index, **values)


def quote(event, side, decimal_odds, now):
    return Quote(
        market=Market(event=event, market_type="MONEY"),
        source="pinnacle",
        provider_event_id="event-1",
        side=side,
        odds_decimal=Decimal(decimal_odds),
        source_timestamp=now,
        received_timestamp=now,
        processed_timestamp=now,
        raw_payload_id="raw-1",
    )


def test_national_basketball_profile_and_league_rotation_are_explicit():
    assert "NCAAB" in PROFILES
    assert PROFILES["NCAAB"][0] == "ncaab"
    assert set(profile("NCAAB").markets) == {"h2h", "spreads", "totals"}
    assert PAPER_LEAGUE_PRIORITY[:3] == ("NHL", "NBA", "NCAAB")
    assert len(PAPER_LEAGUE_PRIORITY) == len(set(PAPER_LEAGUE_PRIORITY))
    assert set(DEFAULT_LEAGUES) == set(PROFILES)
    for league in DEFAULT_LEAGUES:
        assert SERIES_BY_LEAGUE[league]
        assert profile(league).markets


@pytest.mark.parametrize(
    ("league", "market_type", "rules"),
    [
        ("NBA", "MONEY", "INCLUDING_OVERTIME"),
        ("NHL", "MONEY", "INCLUDING_OVERTIME_SHOOTOUT"),
        ("NCAAB", "SPREAD", "INCLUDING_OVERTIME"),
        ("EPL", "TOTAL", "REGULATION_ONLY"),
        ("MLB", "MONEY", "INCLUDING_EXTRA_INNINGS"),
    ],
)
def test_paper_lifecycle_policies_are_sport_specific(league, market_type, rules):
    policy, gap = settlement_policy(league, market_type)

    assert gap is None
    assert policy["rules"] == rules
    assert policy["period"] == "FULL_GAME"
    assert policy["exceptional_result"] == "unresolved"


@pytest.mark.parametrize(
    ("league", "market_type"),
    [("EPL", "SPREAD"), ("UCL", "SPREAD"), ("ATP", "SPREAD"), ("WTA", "TOTAL")],
)
def test_unmodelled_sport_market_lifecycle_is_not_admitted_to_paper(league, market_type):
    policy, gap = settlement_policy(league, market_type)

    assert policy is None
    assert "unsupported" in gap


def test_unabbreviated_venue_rule_names_match_nba_without_fuzzy_aliases():
    event = Event(
        sport="basketball",
        league="NBA",
        scheduled_start=NOW + timedelta(hours=3),
        home_team="San Antonio Spurs",
        away_team="Golden State Warriors",
        rules="INCLUDING_OVERTIME",
    )
    quotes = [
        quote(event, "HOME", "1.80", NOW),
        quote(event, "AWAY", "2.10", NOW),
    ]
    markets = [
        {
            "ticker": "KXNBAGAME-TEST-SAS",
            "event_ticker": "KXNBAGAME-TEST",
            "yes_sub_title": "SA",
            "rules_primary": "If San Antonio wins the San Antonio vs Golden State game",
            "occurrence_datetime": (NOW + timedelta(hours=5)).isoformat(),
        },
        {
            "ticker": "KXNBAGAME-TEST-GSW",
            "event_ticker": "KXNBAGAME-TEST",
            "yes_sub_title": "GS",
            "rules_primary": "If Golden State wins the San Antonio vs Golden State game",
            "occurrence_datetime": (NOW + timedelta(hours=5)).isoformat(),
        },
    ]

    matched = proposals(quotes, markets)

    assert len(matched) == 1
    assert matched[0]["yes_side"] == "HOME"
    assert matched[0]["kalshi_market"]["yes_sub_title"] == "SA"


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"event_rules": "REGULATION_ONLY"}, "do not match paper policy"),
        ({"period": "FIRST_HALF"}, "period is unsupported"),
        (
            {"market_type": "SPREAD", "strike": "3"},
            "unsupported push/split lifecycle",
        ),
        (
            {"market_type": "TOTAL", "strike": "3.25"},
            "unsupported push/split lifecycle",
        ),
    ],
)
def test_rule_or_line_lifecycle_mismatch_fails_closed(overrides, reason):
    decision = assess_row(multi_sport_row(0, **overrides), now=NOW)

    assert decision.qualified is False
    assert reason in decision.reason


def test_replay_is_idempotent_across_hockey_basketball_and_college_basketball(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'multisport.db'}")
    db.init_db()
    rows = [
        multi_sport_row(0, league="NHL"),
        multi_sport_row(1, league="NBA"),
        multi_sport_row(2, league="NCAAB"),
    ]

    first = process_scan_rows(rows, now=NOW)
    replay = process_scan_rows(rows, now=NOW + timedelta(minutes=5))
    db.init_db()
    restarted = process_scan_rows(rows, now=NOW + timedelta(minutes=10))

    assert first["opened"] == 3
    assert replay["opened"] == 0 and replay["duplicates"] == 3
    assert restarted["opened"] == 0 and restarted["duplicates"] == 3
    with db.session_scope() as session:
        trades = session.scalars(
            select(DemoTradeRow).where(DemoTradeRow.strategy_id == PAPER_STRATEGY_ID)
        ).all()
        assert len(trades) == 3


def test_coverage_summary_reports_each_league_and_equal_owl_allocation():
    event = Event(
        sport="basketball",
        league="NBA",
        scheduled_start=NOW + timedelta(hours=3),
        home_team="A",
        away_team="B",
    )
    quotes = [quote(event, "HOME", "1.8", NOW)]
    rows = [
        multi_sport_row(0, league="NBA"),
        multi_sport_row(1, league="NHL"),
        multi_sport_row(2, league="NCAAB"),
    ]
    for row in rows:
        row["fair_valid"] = True
        row["scored_after_receipt"] = True
        row["settlement_supported"] = True
    paper = {
        "decisions": [
            {"league": "NBA", "outcome": "opened"},
            {"league": "NHL", "outcome": "rejected", "reason": "stale quote"},
        ]
    }

    summary = coverage_by_league(("NHL", "NBA", "NCAAB"), quotes, rows, paper=paper)

    assert summary["NBA"]["events"] == 1
    assert summary["NBA"]["paper_entries_created"] == 1
    assert summary["NHL"]["rejection_reasons"] == {"stale quote": 1}
    for league in ("NHL", "NBA", "NCAAB"):
        assert summary[league]["owls_request_attempts"] == 1
        assert summary[league]["observations"] == 1


class FinalizedClient:
    async def market(self, ticker):
        return {
            "market": {
                "ticker": ticker,
                "status": "finalized",
                "result": "yes",
                "settlement_ts": (NOW + timedelta(hours=6)).isoformat(),
            }
        }


@pytest.mark.asyncio
async def test_hockey_and_basketball_settle_and_report_by_league(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'settled.db'}")
    db.init_db()
    rows = [
        multi_sport_row(0, league="NHL"),
        multi_sport_row(1, league="NBA"),
        multi_sport_row(2, league="NCAAB"),
    ]
    process_scan_rows(rows, now=NOW)

    result = await settle_open_paper_trades(
        FinalizedClient(),
        now=NOW + timedelta(hours=7),
    )
    summary = performance.summary(environment="live")
    validated = PerformanceSummaryDTO.model_validate(summary)

    assert result["settled"] == 3
    assert summary["wins"] == 3
    assert len(validated.breakdown_by_league) == 3
    by_league = {row["league"]: row for row in summary["breakdown_by_league"]}
    for league, sport in (("NHL", "icehockey"), ("NBA", "basketball"), ("NCAAB", "basketball")):
        assert by_league[league]["sport"] == sport
        assert by_league[league]["wins"] == 1
        assert Decimal(by_league[league]["realized_net_pnl"]) == Decimal("9.6")
    with db.session_scope() as session:
        assert {row.state for row in session.scalars(select(EventRow)).all()} == {"final"}
        assert {row.current_status for row in session.scalars(select(OpportunityRow)).all()} == {
            "settled"
        }


def test_monitoring_exposes_persisted_coverage_and_unsupported_gaps(tmp_path):
    data_dir = tmp_path / "data"
    derived = data_dir / "derived"
    derived.mkdir(parents=True)
    (derived / "board_census.json").write_text(
        json.dumps(
            {
                "retrieved_at": "2026-11-14T03:00:00Z",
                "coverage_by_league": {
                    "NBA": {
                        "sport": "basketball",
                        "events": 7,
                        "observations": 12,
                        "fresh_eligible_markets": 2,
                        "positive_net_ev_candidates": 0,
                        "paper_entries_created": 0,
                        "paper_duplicates": 0,
                        "rejection_reasons": {"net edge below threshold": 12},
                        "venue_series": ["KXNBAGAME", "KXNBASPREAD", "KXNBATOTAL"],
                        "coverage_gaps": [],
                    }
                },
            }
        )
    )

    coverage = _paper_coverage(data_dir)

    assert coverage.generated_at == "2026-11-14T03:00:00Z"
    assert coverage.leagues[0].league == "NBA"
    assert coverage.leagues[0].rejection_reasons == [
        {"reason": "net edge below threshold", "count": 12}
    ]
    assert any("EPL and UCL result (1X2)" in row.reason for row in coverage.unsupported)
