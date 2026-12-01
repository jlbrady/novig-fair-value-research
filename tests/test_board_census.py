"""Board census: executable ask selection, diagnostic rows, distribution summary. Offline."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

from nfr.config import Risk, Strategy
from nfr.domain import Event, Market, Quote
from nfr.kalshi import fee_per_contract
from research.board_census import (
    DECISION,
    SERIES_BY_LEAGUE,
    adaptive_series_plan,
    census_config,
    census_series,
    dislocation_rows,
    executable_ask,
    league_cycle_plan,
    load_multipliers,
    summarize,
)

MARKET = {
    "ticker": "KXNFLSPREAD-26SEP20BUF-3",
    "yes_ask_dollars": "0.5300",
    "no_ask_dollars": "0.4800",
    "yes_ask_size_fp": "120.00",
    "yes_bid_size_fp": "75.00",
}


def test_executable_ask_uses_the_recorded_side_and_its_size():
    assert executable_ask(MARKET, "HOME", "HOME") == (Decimal("0.53"), Decimal("120.00"))
    assert executable_ask(MARKET, "AWAY", "HOME") == (Decimal("0.48"), Decimal("75.00"))


def test_adaptive_series_plan_uses_only_available_families_and_rotates(tmp_path):
    quotes = [
        SimpleNamespace(
            market=SimpleNamespace(
                event=SimpleNamespace(league=league),
                market_type=market_type,
            )
        )
        for league in ("NHL", "NBA", "NCAAB", "NFL")
        for market_type in ("MONEY", "SPREAD", "TOTAL")
    ]
    cursor = tmp_path / "cursor.json"

    first = adaptive_series_plan(quotes, ("NHL", "NBA", "NCAAB", "NFL"), 13, cursor_path=cursor)
    second = adaptive_series_plan(quotes, ("NHL", "NBA", "NCAAB", "NFL"), 13, cursor_path=cursor)

    assert first["capacity"] == 10
    assert len(first["series"]) == len(set(first["series"])) == 10
    assert second["cursor_before"] == 10
    assert set(first["deferred_by_league"]["NFL"]) - set(second["series"]) == set()
    assert first["settlement_reserve"] == 3


def test_minute_leagues_rotate_and_prioritize_near_upcoming_events(tmp_path):
    now = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)
    leagues = ("NHL", "NBA", "NCAAB", "NFL", "MLB", "NCAAF", "EPL", "UCL", "ATP", "WTA")
    hints = {
        "NFL": (now + timedelta(minutes=30)).isoformat(),
        "WTA": (now + timedelta(minutes=10)).isoformat(),
        "ATP": (now + timedelta(hours=9)).isoformat(),
    }
    cursor = tmp_path / "league-cursor.json"

    first = league_cycle_plan(
        leagues,
        6,
        cursor_path=cursor,
        next_event_by_league=hints,
        now=now,
    )
    second = league_cycle_plan(
        leagues,
        6,
        cursor_path=cursor,
        next_event_by_league=hints,
        now=now,
    )

    assert first["selected"][:2] == ["WTA", "NFL"]
    assert len(first["selected"]) == len(second["selected"]) == 6
    assert set(first["selected"]) - {"WTA", "NFL"} == {"NHL", "NBA", "NCAAB", "MLB"}
    assert set(first["selected"]) | set(second["selected"]) == set(leagues)


def test_adaptive_series_plan_skips_families_with_no_pregame_quotes(tmp_path):
    quotes = [
        SimpleNamespace(
            market=SimpleNamespace(
                event=SimpleNamespace(league="EPL"),
                market_type="TOTAL",
            )
        )
    ]

    plan = adaptive_series_plan(quotes, ("EPL", "MLB"), 13, cursor_path=tmp_path / "c.json")

    assert plan["series"] == ["KXEPLTOTAL"]
    assert plan["candidate_series"] == ["KXEPLTOTAL"]


def test_executable_ask_refuses_a_missing_or_valueless_quote():
    assert executable_ask({"no_ask_dollars": "0.0000"}, "AWAY", "HOME") is None
    assert executable_ask({"yes_ask_dollars": "1.0000"}, "HOME", "HOME") is None
    assert executable_ask({}, "HOME", "HOME") is None


def test_multipliers_come_from_the_verified_cross_check(tmp_path):
    path = tmp_path / "table.json"
    path.write_text(
        json.dumps({"cross_check": {"KXMLBGAME": {"api_taker_multiplier": 0.5}, "KXSKIP": {}}})
    )
    assert load_multipliers(path) == {"KXMLBGAME": Decimal("0.5")}
    assert load_multipliers(tmp_path / "missing.json") == {}


def test_census_widens_each_league_profile_and_dedupes_series():
    nfl = census_config("NFL")
    assert set(nfl.markets) == {"h2h", "spreads", "totals"}
    assert nfl.sport_key == "americanfootball_nfl"  # the rest of the profile is untouched
    assert census_series(("NFL", "MLB", "WTA")) == sorted(
        {
            "KXNFLSPREAD",
            "KXNFLGAME",
            "KXNFLTOTAL",
            "KXMLBGAME",
            "KXMLBSPREAD",
            "KXMLBTOTAL",
            "KXWTAMATCH",
        }
    )
    for league, series in SERIES_BY_LEAGUE.items():
        assert series, league


def quote(market, side, american, now):
    decimal = (
        Decimal(1) + Decimal(100) / Decimal(american)
        if american > 0
        else Decimal(1) - Decimal(100) / Decimal(american)
    )
    return Quote(
        market=market,
        source="pinnacle",
        provider_event_id="ev-1",
        side=side,
        odds_decimal=decimal,
        source_timestamp=now,
        received_timestamp=now,
        processed_timestamp=now,
        raw_payload_id="raw-1",
        provider_metadata={"freshness": {"stale": False}},
    )


def test_rows_carry_ask_fair_fee_allowance_and_stay_diagnostic():
    now = datetime.now(UTC)
    event = Event(
        league="NFL",
        scheduled_start=now + timedelta(hours=2),
        home_team="Buffalo Bills",
        away_team="Detroit Lions",
    )
    market = Market(event=event, market_type="SPREAD", strike=Decimal(-3))
    pairs = {
        market.key: [
            quote(market, "HOME", -120, now),
            quote(market, "AWAY", 110, now),
        ]
    }
    kalshi = [
        {
            "ticker": "KXNFLSPREAD-26SEP20BUFDET-BUF3",
            "event_ticker": "KXNFLSPREAD-26SEP20BUFDET",
            "yes_sub_title": "Buffalo wins by over 3 points",
            "floor_strike": "3",
            "strike_type": "greater",
            "rules_primary": "If Buffalo wins the Detroit vs Buffalo professional football game",
            "occurrence_datetime": (now + timedelta(hours=5)).isoformat(),
            **MARKET,
        },
        {
            "ticker": "KXNFLSPREAD-26SEP20BUFDET-DET3",
            "event_ticker": "KXNFLSPREAD-26SEP20BUFDET",
            "yes_sub_title": "Detroit wins by over 3 points",
            "floor_strike": "3",
            "strike_type": "greater",
            "rules_primary": "If Detroit wins the Buffalo vs Detroit professional football game",
            "occurrence_datetime": (now + timedelta(hours=5)).isoformat(),
        },
    ]
    risk = Risk(reference_max_age_seconds=120)
    rows = dislocation_rows(pairs, kalshi, now, risk, Strategy(), {"KXNFLSPREAD": Decimal(1)})

    assert len(rows) == 2
    for row in rows:
        assert row["decision"] == DECISION
        assert row["fair_valid"] is True
        assert Decimal(row["ask"]) in {Decimal("0.53"), Decimal("0.48")}
        assert row["venue_yes_ask"] == "0.5300" and row["venue_no_ask"] == "0.4800"
        # the recorded ask must be one of the venue's own asks for this side
        assert row["ask"] in {row["venue_yes_ask"], row["venue_no_ask"]}
        assert row["fee_per_contract"] is not None
        # Scoring v2: net_edge is the strict expected profit after the fee; the allowance
        # stack survives only as a separate diagnostic.
        assert row["scoring_version"] == "v3-robust-devig"
        robust = Decimal(row["robust_fair_probability"])
        assert robust == min(Decimal(v) for v in row["devig_probabilities"].values())
        assert robust <= Decimal(row["fair_probability"]) + Decimal("1e-12")
        assert row["net_edge"] == str(
            robust - Decimal(row["ask"]) - Decimal(row["fee_per_contract"])
        )
        assert row["allowance_adjusted_edge"] == str(
            Decimal(row["net_edge"]) - Decimal(row["allowance"])
        )
        # The fee is Kalshi's per-order fee at the $10 simulated quantity, not 1 contract.
        ask = Decimal(row["ask"])
        quantity = Decimal("10.00") / ask
        assert Decimal(row["evaluated_quantity"]) == quantity
        assert row["fee_per_contract"] == str(fee_per_contract(ask, quantity, Strategy()))
        assert Decimal(row["fee_per_contract"]) < fee_per_contract(ask, Decimal(1), Strategy())
        # Identity keys required by the durable store (spec section 4a): a row without
        # participants or start time must be rejectable, so the producer always emits them.
        assert row["sport"] == "americanfootball"
        assert row["home_team"] and row["away_team"] and row["home_team"] != row["away_team"]
        assert row["period"] and row["scheduled_start"]
    assert {row["side"] for row in rows} == {"HOME", "AWAY"}


def test_scoring_instant_must_follow_receipt_or_the_board_reads_as_stale():
    """Regression: scoring with the poll-start time marks every fresh quote as future data."""
    now = datetime.now(UTC)
    event = Event(
        league="NFL",
        scheduled_start=now + timedelta(hours=2),
        home_team="Buffalo Bills",
        away_team="Detroit Lions",
    )
    market = Market(event=event, market_type="SPREAD", strike=Decimal(-3))
    pairs = {market.key: [quote(market, "HOME", -120, now), quote(market, "AWAY", 110, now)]}
    kalshi = [
        {
            "ticker": "KXNFLSPREAD-26SEP20BUFDET-BUF3",
            "event_ticker": "KXNFLSPREAD-26SEP20BUFDET",
            "yes_sub_title": "Buffalo wins by over 3 points",
            "floor_strike": "3",
            "strike_type": "greater",
            "rules_primary": "If Buffalo wins the Detroit vs Buffalo professional football game",
            "occurrence_datetime": (now + timedelta(hours=5)).isoformat(),
            **MARKET,
        }
    ]
    risk = Risk(reference_max_age_seconds=120)
    scored_late = dislocation_rows(pairs, kalshi, now + timedelta(seconds=5), risk, Strategy(), {})
    scored_early = dislocation_rows(pairs, kalshi, now - timedelta(seconds=5), risk, Strategy(), {})

    assert all(row["fair_valid"] for row in scored_late)
    assert all(row["scored_after_receipt"] for row in scored_late)
    assert not any(row["fair_valid"] for row in scored_early)
    assert not any(row["scored_after_receipt"] for row in scored_early)
    assert {row["fair_reason"] for row in scored_early} == {"stale/future external data"}


def test_summary_counts_only_valid_references_and_keeps_invalid_reasons():
    rows = [
        {
            "league": "NFL",
            "market_type": "SPREAD",
            "kalshi_ticker": "KXNFLSPREAD-A",
            "side": "HOME",
            "raw_edge": "0.02",
            "net_edge": "-0.03",
            "fee_per_contract": "0.0175",
            "fair_valid": True,
            "fair_reason": "fresh two-sided source",
        },
        {
            "league": "NFL",
            "market_type": "SPREAD",
            "kalshi_ticker": "KXNFLSPREAD-A",
            "side": "HOME",
            "raw_edge": "0.06",
            "net_edge": "0.01",
            "fee_per_contract": "0.0175",
            "fair_valid": True,
            "fair_reason": "fresh two-sided source",
        },
        {
            "league": "NFL",
            "market_type": "SPREAD",
            "kalshi_ticker": "KXNFLSPREAD-A",
            "side": "AWAY",
            "raw_edge": "0.5",
            "net_edge": "0.45",
            "fee_per_contract": "0.0175",
            "fair_valid": False,
            "fair_reason": "provider freshness exceeds limit",
        },
        {
            "league": "MLB",
            "market_type": "MONEY",
            "kalshi_ticker": "KXMLBGAME-B",
            "side": "HOME",
            "raw_edge": None,
            "net_edge": None,
            "fee_per_contract": None,
            "fair_valid": True,
            "fair_reason": "fresh two-sided source",
        },
    ]
    summary = summarize(rows)
    assert summary["overall"]["observations"] == 4
    # three distinct sides carry four rows: repeated polls are one market, not four
    assert summary["overall"]["distinct_contract_sides"] == 3
    # only the ticker/side with a valid reference and a recorded ask is a scorable market
    assert summary["overall"]["valid_contract_sides"] == 1
    assert summary["overall"]["with_ask"] == 3
    assert summary["overall"]["valid_references"] == 2
    assert summary["overall"]["max_raw_edge"] == "0.06"
    assert summary["overall"]["raw_edge_above_fee"] == 2
    assert summary["overall"]["net_positive"] == 1
    assert summary["overall"]["invalid_reasons"] == ["provider freshness exceeds limit"]
    assert summary["by_family"]["MLB:MONEY"]["valid_references"] == 0


def test_owls_reads_drop_to_one_when_the_monthly_quota_is_nearly_spent(tmp_path):
    from research.board_census import owls_limit_for_quota, stored_owls_monthly_remaining

    summary = tmp_path / "board_census.json"
    summary.write_text(
        json.dumps(
            {
                "provider_rate_limits": {
                    "NHL": {"x-ratelimit-remaining-month": "8500"},
                    "NBA": {"x-ratelimit-remaining-month": "8499"},
                    "EPL": {},
                }
            }
        )
    )

    remaining = stored_owls_monthly_remaining(summary)

    assert remaining == 8499
    assert owls_limit_for_quota(6, remaining) == 1
    assert owls_limit_for_quota(6, 299_137) == 6
    assert owls_limit_for_quota(6, None) == 6  # no evidence: keep the configured limit
    nothing = tmp_path / "no_quota.json"
    assert stored_owls_monthly_remaining(tmp_path / "missing.json", nothing) is None


def test_quota_guard_falls_back_to_the_last_known_remaining_value(tmp_path):
    # Bug hunt M1: a cycle whose Owls reads all failed (or a torn summary) recorded no
    # headers, and the next cycle went back to full speed exactly when quota was lowest.
    from research.board_census import owls_limit_for_quota, stored_owls_monthly_remaining

    torn = tmp_path / "board_census.json"
    torn.write_text('{"provider_rate_limits": {"NHL": {"x-ratelimit-rem')
    quota = tmp_path / "owls_quota.json"
    quota.write_text(json.dumps({"remaining": 500}))

    remaining = stored_owls_monthly_remaining(torn, quota)
    assert remaining == 500 and owls_limit_for_quota(6, remaining) == 1


def test_owls_feed_state_is_recorded_and_merged_per_league(tmp_path):
    from types import SimpleNamespace

    from research import board_census as bc

    path = tmp_path / "owls_feed.json"
    frozen = SimpleNamespace(
        last_usable=False,
        last_meta={
            "available": False,
            "events": 0,
            "timestamp": "2026-12-01T15:18:55.267Z",
            "feed": {"state": "unknown"},
            "freshness": {"stale": True},
        },
    )
    bc.merge_owls_feed(path, {"NBA": bc.owls_feed_entry("2026-12-01T15:20:00+00:00", frozen)})
    bc.merge_owls_feed(
        path, {"EPL": bc.owls_feed_entry("2026-12-01T15:21:00+00:00", None, "Owls failed")}
    )
    leagues = json.loads(path.read_text())["leagues"]
    assert set(leagues) == {"NBA", "EPL"}
    assert leagues["NBA"]["provider_timestamp"] == "2026-12-01T15:18:55.267Z"
    assert leagues["NBA"]["usable"] is False and leagues["NBA"]["feed_state"] == "unknown"
    assert leagues["EPL"]["error"] == "Owls failed" and leagues["EPL"]["usable"] is False
    assert "api_key" not in path.read_text().lower()
