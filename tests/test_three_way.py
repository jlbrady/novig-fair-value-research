"""Soccer 1X2 against Kalshi's three result contracts (nfr.three_way, ssd-paper-ev 2.5.0).

Prices are Pinnacle's Brighton v Newcastle United line recorded 2026-11-18 (-180 / +439,
draw +346); Kalshi contract rules follow the wording of KXEPLGAME markets listed 2026-12-01.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from nfr import three_way
from nfr.config import Risk, Strategy
from nfr.domain import Event, Market, Quote
from nfr.fair_value import devig, estimate
from nfr.paper_demo import PAPER_STRATEGY_VERSION, process_scan_rows, settle_open_paper_trades
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow, MarketRow
from nfr.providers import american_to_decimal, normalize
from nfr.services import record
from nfr.sports import proposals, settlement_policy, three_way_contracts
from research.board_census import census_config, dislocation_rows

NOW = datetime(2026, 11, 29, 11, 0, tzinfo=UTC)
KICKOFF = datetime(2026, 11, 29, 14, 5, tzinfo=UTC)
PRICES = {"HOME": -180, "AWAY": 439, "DRAW": 346}


def implied():
    return {side: 1 / american_to_decimal(price) for side, price in PRICES.items()}


def event(league="EPL"):
    return Event(
        sport="soccer",
        league=league,
        scheduled_start=KICKOFF,
        home_team="Brighton",
        away_team="Newcastle United",
        rules="REGULATION_ONLY",
    )


def quotes(sides=("HOME", "AWAY", "DRAW"), league="EPL"):
    market = Market(event=event(league), market_type="MONEY")
    return [
        Quote(
            market=market,
            provider="owls_insight",
            source="pinnacle",
            source_family="pinnacle_ps3838",
            provider_event_id="1640217307",
            side=side,
            odds_decimal=american_to_decimal(PRICES[side]),
            source_timestamp=NOW - timedelta(seconds=5),
            received_timestamp=NOW - timedelta(seconds=2),
            processed_timestamp=NOW - timedelta(seconds=2),
            raw_payload_id="raw-soccer",
        )
        for side in sides
    ]


RISK = Risk(reference_max_age_seconds=120)


# -- de-vig -----------------------------------------------------------------------------------


def test_every_method_devigs_the_three_outcomes_jointly():
    values = implied()
    assert sum(values.values()) > 1  # Pinnacle's overround
    by_method = {side: devig(values, side) for side in three_way.OUTCOMES}
    for method in ("proportional", "power", "shin"):
        total = sum(Decimal(str(by_method[side][method])) for side in three_way.OUTCOMES)
        assert total == pytest.approx(Decimal(1), abs=Decimal("1e-9")), method
    # Power and Shin move probability away from the longshot (Newcastle) compared with
    # proportional, as they do two-way.
    assert by_method["AWAY"]["power"] < by_method["AWAY"]["proportional"]
    assert by_method["AWAY"]["shin"] < by_method["AWAY"]["proportional"]


def test_no_side_is_the_complement_and_its_robust_value_is_the_least_favourable():
    yes = estimate(quotes(), "HOME", NOW, RISK)
    no = estimate(quotes(), "NOT_HOME", NOW, RISK)
    assert yes.valid and no.valid
    assert yes.probability + no.probability == 1
    for method, value in yes.method_probabilities.items():
        assert no.method_probabilities[method] == 1 - value
    assert no.robust_probability == min(1 - v for v in yes.method_probabilities.values())
    assert yes.robust_probability == min(yes.method_probabilities.values())
    draw = estimate(quotes(), "DRAW", NOW, RISK).probability
    away = estimate(quotes(), "AWAY", NOW, RISK).probability
    assert yes.probability + draw + away == pytest.approx(Decimal(1), abs=Decimal("1e-18"))


def test_a_soccer_result_without_its_draw_quote_is_never_priced_two_way():
    fair = estimate(quotes(("HOME", "AWAY")), "HOME", NOW, RISK)
    assert not fair.valid and fair.reason == "missing/duplicate side"


# -- provider normalization -------------------------------------------------------------------


def owls_event(outcomes):
    return {
        "id": "1640217307",
        "sport_key": "soccer",
        "league": "England - Premier League",
        "commence_time": "2026-11-29T14:05:00Z",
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
                    {"key": "h2h", "last_update": "2026-11-29T10:59:00Z", "outcomes": outcomes},
                    {
                        "key": "totals",
                        "last_update": "2026-11-29T10:59:00Z",
                        "outcomes": [
                            {"name": "Over", "price": -117, "point": 2.5},
                            {"name": "Under", "price": -101, "point": 2.5},
                        ],
                    },
                ],
            }
        ],
    }


THREE = [
    {"name": "Brighton", "price": -180},
    {"name": "Newcastle United", "price": 439},
    {"name": "Draw", "price": 346},
]


def test_soccer_h2h_normalizes_to_three_result_quotes_beside_totals():
    found, failures = normalize(
        [owls_event(THREE)],
        NOW,
        NOW,
        "raw-1",
        census_config("EPL"),
        provider="owls_insight",
        odds_format="american",
    )
    assert not failures
    money = [q for q in found if q.market.market_type == "MONEY"]
    assert sorted(q.side for q in money) == ["AWAY", "DRAW", "HOME"]
    assert len({q.market.key for q in money}) == 1
    assert {q.side for q in found if q.market.market_type == "TOTAL"} == {"OVER", "UNDER"}


def test_a_soccer_moneyline_missing_the_draw_is_rejected():
    found, failures = normalize(
        [owls_event(THREE[:2])],
        NOW,
        NOW,
        "raw-1",
        census_config("EPL"),
        provider="owls_insight",
        odds_format="american",
    )
    assert not [q for q in found if q.market.market_type == "MONEY"]
    assert {"event_id": "1640217307", "reason": "not exact three-way market"} in failures


# -- Kalshi contract matching -----------------------------------------------------------------


def kalshi_contract(code, subject, tie=False, **prices):
    rule_head = "If Tie is the result of" if tie else f"If {subject} wins"
    return {
        "ticker": f"KXEPLGAME-26NOV29BHANEW-{code}",
        "event_ticker": "KXEPLGAME-26NOV29BHANEW",
        "yes_sub_title": "Tie" if tie else subject,
        "rules_primary": (
            f"{rule_head} the Brighton vs Newcastle United professional EPL soccer game "
            "originally scheduled for Nov 29, 2026 after 90 minutes plus stoppage time "
            "(does not include extra time or penalties), then the market resolves to Yes."
        ),
        # Kalshi records soccer occurrence as kickoff + 3 h (27 of 27 matched in November).
        "occurrence_datetime": (KICKOFF + timedelta(hours=3)).isoformat(),
        "yes_ask_size_fp": "5000",
        "yes_bid_size_fp": "5000",
        **prices,
    }


def triple():
    return [
        kalshi_contract(
            "BHA",
            "Brighton",
            yes_ask_dollars="0.6400",
            no_ask_dollars="0.3700",
            yes_bid_dollars="0.6300",
        ),
        kalshi_contract(
            "NEW",
            "Newcastle United",
            yes_ask_dollars="0.1700",
            no_ask_dollars="0.8400",
            yes_bid_dollars="0.1600",
        ),
        kalshi_contract(
            "TIE",
            None,
            tie=True,
            yes_ask_dollars="0.2100",
            no_ask_dollars="0.7600",
            yes_bid_dollars="0.2400",
        ),
    ]


def test_the_three_contracts_map_to_home_away_and_draw():
    found = three_way_contracts(triple(), event())
    assert {side: c["ticker"][-3:] for side, c in found.items()} == {
        "HOME": "BHA",
        "AWAY": "NEW",
        "DRAW": "TIE",
    }
    matched = proposals(quotes(), triple())
    assert sorted(p["yes_side"] for p in matched) == ["AWAY", "DRAW", "HOME"]


def test_an_incomplete_or_foreign_event_is_not_matched():
    assert three_way_contracts(triple()[:2], event()) is None
    other = triple()
    other[2] = {
        **other[2],
        "rules_primary": other[2]["rules_primary"].replace("Brighton", "Fulham"),
    }
    assert three_way_contracts(other, event()) is None
    assert proposals(quotes(), triple()[:2]) == []


# -- scoring, recording, paper entry and settlement ------------------------------------------


def rows():
    pairs = {quotes()[0].market.key: quotes()}
    return dislocation_rows(pairs, triple(), NOW, RISK, Strategy(), {})


def test_six_sides_are_scored_with_the_right_ask_and_fair_value():
    scored = {row["side"]: row for row in rows()}
    assert set(scored) == three_way.SIDES
    assert scored["HOME"]["ask"] == "0.6400" and scored["NOT_HOME"]["ask"] == "0.3700"
    assert scored["DRAW"]["ask"] == "0.2100" and scored["NOT_DRAW"]["ask"] == "0.7600"
    assert scored["NOT_DRAW"]["yes_side"] == "DRAW"
    for outcome in three_way.OUTCOMES:
        yes = Decimal(scored[outcome]["fair_probability"])
        no = Decimal(scored["NOT_" + outcome]["fair_probability"])
        assert yes + no == 1
        assert scored[outcome]["fair_valid"] is True
    # Net edge is the robust (least favourable) fair minus ask minus the real-size fee.
    row = scored["NOT_DRAW"]
    assert Decimal(row["net_edge"]) == (
        Decimal(row["robust_fair_probability"])
        - Decimal(row["ask"])
        - Decimal(row["fee_per_contract"])
    )


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'soccer.db'}")
    db.init_db()
    return tmp_path


def soccer_rows():
    return [
        {
            **row,
            "kalshi_event_ticker": "KXEPLGAME-26NOV29BHANEW",
            "data_environment": "live",
        }
        for row in rows()
    ]


def test_each_contract_is_its_own_market_and_every_side_is_storable(store):
    summary = record.record_scan(soccer_rows())
    assert summary.rejected == 0
    with db.session_scope() as session:
        markets = session.scalars(select(MarketRow)).all()
        assert sorted((m.venue_ticker[-3:], m.yes_side) for m in markets) == [
            ("BHA", "HOME"),
            ("NEW", "AWAY"),
            ("TIE", "DRAW"),
        ]


def test_paper_entry_takes_the_one_positive_side_and_caps_the_match_at_one(store):
    # With these asks only NO on the draw clears the fee under the least favourable de-vig
    # (robust 0.7870 vs ask 0.76 + 1.29c fee); every other side is negative.
    positive = [r["side"] for r in soccer_rows() if Decimal(r["net_edge"]) > 0]
    assert positive == ["NOT_DRAW"]
    result = process_scan_rows(soccer_rows(), now=NOW)
    assert result["opened"] == 1
    with db.session_scope() as session:
        trade = session.scalars(select(DemoTradeRow)).one()
        assert trade.strategy_version == PAPER_STRATEGY_VERSION == "2.5.0"
        assert trade.selection == "NOT_DRAW"
    # A second positive side on the same match (any of its three contracts) is capped.
    again = [
        {**r, "raw_edge": "0.05", "net_edge": "0.04", "robust_fair_probability": "0.99"}
        for r in soccer_rows()
        if r["side"] == "HOME"
    ]
    assert process_scan_rows(again, now=NOW)["opened"] == 0


class Venue:
    def __init__(self, results):
        self.results = results

    async def market(self, ticker):
        return {
            "market": {
                "ticker": ticker,
                "status": "finalized",
                "result": self.results[ticker[-3:]],
                "settlement_ts": "2026-11-29T16:10:00Z",
            }
        }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("side", "results", "outcome"),
    [
        ("NOT_HOME", {"BHA": "no", "NEW": "no", "TIE": "yes"}, "won"),  # drawn: not Brighton
        ("NOT_HOME", {"BHA": "yes", "NEW": "no", "TIE": "no"}, "lost"),
        ("DRAW", {"BHA": "no", "NEW": "no", "TIE": "yes"}, "won"),
        ("NOT_DRAW", {"BHA": "no", "NEW": "yes", "TIE": "no"}, "won"),
        ("AWAY", {"BHA": "yes", "NEW": "no", "TIE": "no"}, "lost"),
    ],
)
async def test_settlement_pays_each_side_on_its_own_contract(store, side, results, outcome):
    row = next(r for r in soccer_rows() if r["side"] == side)
    forced = {
        **row,
        "raw_edge": "0.05",
        "net_edge": "0.04",
        "robust_fair_probability": str(
            Decimal(row["ask"]) + Decimal(row["fee_per_contract"]) + Decimal("0.04")
        ),
    }
    assert process_scan_rows([forced], now=NOW)["opened"] == 1
    settled = await settle_open_paper_trades(Venue(results), now=KICKOFF + timedelta(hours=3))
    assert settled["settled"] == 1 and settled["unresolved"] == 0
    with db.session_scope() as session:
        assert session.scalars(select(DemoTradeRow)).one().status == outcome


def test_soccer_results_spreads_and_totals_are_all_regulation_lifecycles():
    for league in ("EPL", "UCL"):
        for market_type in ("MONEY", "SPREAD", "TOTAL"):
            assert settlement_policy(league, market_type)[0]["rules"] == "REGULATION_ONLY"


def test_ucl_names_use_the_exact_alias_table():
    match = Event(
        sport="soccer",
        league="UCL",
        scheduled_start=KICKOFF,
        home_team="Internazionale",
        away_team="Stuttgart",
        rules="REGULATION_ONLY",
    )

    def contract(code, head):
        return {
            "ticker": f"KXUCLGAME-26NOV29INTVFB-{code}",
            "event_ticker": "KXUCLGAME-26NOV29INTVFB",
            "yes_sub_title": "Tie" if code == "TIE" else head,
            "rules_primary": (
                f"If {'Tie is the result of' if code == 'TIE' else head + ' wins'} the Inter vs "
                "Stuttgart professional Champions League soccer game originally scheduled for "
                "Nov 29, 2026 after 90 minutes plus stoppage time"
            ),
            "occurrence_datetime": (KICKOFF + timedelta(hours=3)).isoformat(),
        }

    found = three_way_contracts(
        [contract("INT", "Inter"), contract("VFB", "Stuttgart"), contract("TIE", None)], match
    )
    assert {side: c["ticker"][-3:] for side, c in found.items()} == {
        "HOME": "INT",
        "AWAY": "VFB",
        "DRAW": "TIE",
    }
