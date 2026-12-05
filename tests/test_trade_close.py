"""Trade closes from Pinnacle's closing ladder (nfr.trade_close, clv-trades-v3). Offline."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from nfr import line_conversion
from nfr.config import Risk
from nfr.domain import Event, Market
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow, ReferenceLadderRow, TradeCloseRow
from nfr.services.closing_line import entry_lead_bucket, merge_trade_close, trade_report
from nfr.trade_close import (
    CLOSE_WINDOW,
    NO_LADDER,
    ladder_snapshots,
    record_ladders,
    record_trade_closes,
    score_trade,
)
from tests.test_board_census import quote

START = datetime(2026, 12, 6, 1, 0, tzinfo=UTC)
CONFIG = {
    "version": "line-conversion-v1-test",
    "models": {
        "NBA:TOTAL": {
            "a": 17.0,
            "b": 0.0,
            "sigma": 17.0,
            "weights": {},
            "max_points": 2,
            "push_max_points": 1.5,
        },
        "MLB:TOTAL": {"a": 3.0, "b": 0.0, "sigma": 3.0, "weights": {}, "max_points": 2},
    },
}


@pytest.fixture(autouse=True)
def conversion_config(monkeypatch):
    monkeypatch.setattr(line_conversion, "_config", lambda path=None: CONFIG)


def ladder(lines, observed=START - timedelta(minutes=2), main="220.5", total="220.5"):
    return SimpleNamespace(
        observed_at=observed,
        main_strike=Decimal(main) if main else None,
        game_total=Decimal(total) if total else None,
        lines=lines,
    )


def line(over, valid=True, source="main", push=False):
    """A ladder line whose OVER probability is ``over`` under every de-vig method but power."""

    return {
        **({"push": True} if push else {}),
        "source": source,
        "valid": valid,
        "p": {"proportional": str(over), "power": str(Decimal(over) - Decimal("0.01")),
              "shin": str(over)},
    }  # fmt: skip


def score(**overrides):
    values = {
        "league": "NBA",
        "market_type": "TOTAL",
        "strike": "220.5",
        "selection": "OVER",
        "scheduled_start": START,
        "entry_price": Decimal("0.45"),
        "entry_fee": Decimal("0.0175"),
        "entry_fair": Decimal("0.48"),
        "entry_main_line": "219.5",
        "ladder": ladder({"220.5": line("0.52")}),
    }
    values.update(overrides)
    return score_trade(**values)


def test_exact_close_is_the_robust_fair_of_the_trades_own_line():
    result = score()
    assert result["method"] == "exact"
    # Least favourable de-vig for OVER is power: 0.51.
    assert result["close_fair_probability"] == Decimal("0.51")
    assert result["close_fair_proportional"] == Decimal("0.52")
    assert result["net_clv"] == Decimal("0.51") - Decimal("0.45") - Decimal("0.0175")
    assert result["conversion_points"] == 0
    # The main line rose a point toward the Over.
    assert result["line_move"] == Decimal(1)


def test_the_under_takes_the_complement_and_its_own_least_favourable_method():
    result = score(selection="UNDER", entry_main_line="221.5")
    # UNDER: 1 - 0.52 (proportional, shin) = 0.48, 1 - 0.51 (power) = 0.49 -> robust 0.48.
    assert result["close_fair_probability"] == Decimal("0.48")
    assert result["line_move"] == Decimal(1)


def test_an_unquoted_line_is_converted_from_the_nearest_quoted_line():
    lines = {"222.5": line("0.47"), "219.5": line("0.55", valid=False)}
    result = score(strike="220.5", ladder=ladder(lines, main="222.5"))
    assert result["method"] == "converted"
    assert result["conversion_points"] == 2  # the invalid 219.5 line is never an anchor
    assert result["conversion_version"] == "line-conversion-v1-test"
    # Two points lower is likelier for the Over, by about two sigma-17 normal slices.
    assert Decimal("0.50") < result["close_fair_probability"] < Decimal("0.53")


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"ladder": None}, NO_LADDER),
        (
            {"ladder": ladder({"220.5": line("0.5")}, observed=START - CLOSE_WINDOW * 2)},
            "no Pinnacle read in the final 30 minutes",
        ),
        ({"strike": "224.5", "ladder": ladder({"220.5": line("0.5")})}, "beyond the validated"),
        ({"league": "NFL"}, None),  # exact needs no model
        (
            {"league": "NFL", "strike": "221.5"},
            "no conversion model for NFL",
        ),
        ({"market_type": "MONEY", "selection": "OVER"}, "unsupported market"),
    ],
)
def test_no_close_says_why(overrides, reason):
    result = score(**overrides)
    if reason is None:
        assert result["method"] == "exact"
        return
    assert result["method"] == "none"
    assert reason in result["reason"]
    assert result["net_clv"] is None


@pytest.mark.parametrize(
    ("selection", "entry", "close", "move"),
    [("HOME", "-3.5", "-5.5", 2), ("AWAY", "-3.5", "-5.5", -2), ("OVER", "220.5", "218.5", -2)],
)
def test_line_move_is_signed_toward_the_trades_side(selection, entry, close, move):
    market_type = "TOTAL" if selection == "OVER" else "SPREAD"
    result = score(
        market_type=market_type,
        selection=selection,
        strike=close,
        entry_main_line=entry,
        ladder=ladder({close: line("0.5")}, main=close),
    )
    assert result["line_move"] == move


def test_entry_lead_buckets():
    assert entry_lead_bucket(Decimal(121)) == ">2h"
    assert entry_lead_bucket(Decimal(120)) == "30m-2h"
    assert entry_lead_bucket(Decimal(30)) == "<30m"
    assert entry_lead_bucket(None) == "unknown"


def _close(method, fair="0.50", proportional="0.51"):
    return SimpleNamespace(
        method=method,
        reason=None,
        conversion_points=Decimal(0),
        conversion_version=None,
        entry_main_line=None,
        close_main_line=None,
        line_move=None,
        close_fair_probability=Decimal(fair),
        close_fair_proportional=Decimal(proportional),
        close_observed_at=START - timedelta(minutes=1),
    )


def test_report_prefers_the_exact_pinnacle_close_then_the_venue_observation_then_conversion():
    closed = {"status": "closed", "net_clv": "0.01", "entry_fair_probability": "0.47"}
    censored = {"status": "censored", "net_clv": None, "entry_fair_probability": "0.47"}
    common = {
        "entry_price": Decimal("0.45"),
        "entry_fee": Decimal("0.02"),
        "scheduled_start": START,
    }

    exact = merge_trade_close(closed, _close("exact"), **common)
    assert exact["close_source"] == "pinnacle_exact"
    assert Decimal(exact["net_clv"]) == Decimal("0.03")
    assert Decimal(exact["fair_move"]) == Decimal("0.03")

    kept = merge_trade_close(closed, _close("converted"), **common)
    assert kept["close_source"] == "venue_observation" and kept["net_clv"] == "0.01"

    filled = merge_trade_close(censored, _close("converted"), **common)
    assert filled["status"] == "closed" and filled["close_source"] == "pinnacle_converted"
    assert Decimal(filled["close_minutes_before_start"]) == 1

    untouched = merge_trade_close(censored, _close("none"), **common)
    assert untouched["status"] == "censored" and untouched["close_method"] == "none"


def test_ladder_snapshots_price_each_line_like_the_pricer():
    now = START - timedelta(minutes=10)
    event = Event(league="NBA", scheduled_start=START, home_team="Home", away_team="Away")
    main = Market(event=event, market_type="TOTAL", strike=Decimal("220.5"))
    alt = Market(event=event, market_type="TOTAL", strike=Decimal("222.5"))
    spread = Market(event=event, market_type="SPREAD", strike=Decimal("-4.5"))
    quotes = []
    for market, over, under, source in (
        (main, -110, -110, "main"),
        (alt, 120, -140, "alternate"),
        (spread, -105, -115, "main"),
    ):
        for side, price in zip(SIDES_OF[market.market_type], (over, under), strict=True):
            q = quote(market, side, price, now)
            meta = {**q.provider_metadata, "line_source": source}
            meta["main_line"] = "220.5" if market.market_type == "TOTAL" else "-4.5"
            quotes.append(q.model_copy(update={"provider_metadata": meta}))

    snapshots = {s["market_type"]: s for s in ladder_snapshots(quotes, now, Risk())}

    total = snapshots["TOTAL"]
    assert total["main_strike"] == Decimal("220.5") and total["game_total"] == Decimal("220.5")
    assert set(total["lines"]) == {"220.5", "222.5"}
    assert total["lines"]["222.5"]["source"] == "alternate" and total["lines"]["222.5"]["valid"]
    assert Decimal(total["lines"]["220.5"]["p"]["proportional"]) == pytest.approx(Decimal("0.5"))
    assert snapshots["SPREAD"]["game_total"] == Decimal("220.5")
    assert set(snapshots["SPREAD"]["lines"]) == {"-4.5"}


SIDES_OF = {"TOTAL": ("OVER", "UNDER"), "SPREAD": ("HOME", "AWAY")}


def test_runner_keeps_the_latest_pre_start_ladder_and_scores_each_trade_once(tmp_path, monkeypatch):
    from nfr.paper_demo import process_scan_rows
    from tests.test_paper_demo import NOW, qualifying_row

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'close.db'}")
    db.init_db()
    row = qualifying_row(
        market_type="TOTAL",
        strike="8.5",
        side="OVER",
        yes_side="OVER",
        main_line="8.5",
        kalshi_ticker="KXMLBTOTAL-26OCT012305HOM0AWY0-8",
    )
    assert process_scan_rows([row], now=NOW)["opened"] == 1
    start = datetime.fromisoformat(row["scheduled_start"])
    event = Event(
        sport="baseball",
        league="MLB",
        scheduled_start=start,
        home_team=row["home_team"],
        away_team=row["away_team"],
    )
    market = Market(event=event, market_type="TOTAL", strike=Decimal("9.5"))

    def read(at, over_price):
        quotes = [
            quote(market, "OVER", over_price, at).model_copy(
                update={"provider_metadata": {"freshness": {"stale": False}, "main_line": "9.5"}}
            ),
            quote(market, "UNDER", -110, at).model_copy(
                update={"provider_metadata": {"freshness": {"stale": False}, "main_line": "9.5"}}
            ),
        ]
        return ladder_snapshots(quotes, at, Risk())

    with db.session_scope() as session:
        # Too early: not kept. Then two reads inside the hour; the later one wins.
        assert record_ladders(session, read(start - timedelta(hours=2), -110), start) == 0
        early = start - timedelta(minutes=40)
        assert record_ladders(session, read(early, -110), early) == 1
        late = start - timedelta(minutes=3)
        assert record_ladders(session, read(late, 100), late) == 1
        # Before the start nothing is scored.
        assert record_trade_closes(session, start - timedelta(minutes=1)) == {}
    with db.session_scope() as session:
        stored = session.scalars(select(ReferenceLadderRow)).one()
        assert stored.observed_at == late and stored.main_strike == Decimal("9.5")
        assert record_trade_closes(session, start + timedelta(minutes=5)) == {"converted": 1}
        assert record_trade_closes(session, start + timedelta(minutes=6)) == {}
        close = session.scalars(select(TradeCloseRow)).one()
        trade = session.scalars(select(DemoTradeRow)).one()
        assert close.demo_trade_id == trade.demo_trade_id
        assert close.close_observed_at == late
        assert close.conversion_points == 1 and close.entry_main_line == Decimal("8.5")
        assert close.line_move == 1  # main 8.5 at entry, 9.5 at close: toward the Over
        # Over 8.5 is likelier than the closing Over 9.5 (about 0.51 at +100 vs -110).
        assert close.close_fair_probability > Decimal("0.51")

    report = trade_report(now=start + timedelta(hours=1))
    [item] = report["items"]
    assert item["status"] == "closed" and item["close_source"] == "pinnacle_converted"
    assert item["entry_lead"] == ">2h"
    assert report["by_close_source"]["pinnacle_converted"]["closed"] == 1
    assert report["by_entry_lead"][">2h"]["closed"] == 1


def test_runner_close_step_runs_on_an_empty_read(tmp_path, monkeypatch):
    from research.board_census import record_closes

    url = f"sqlite:///{tmp_path / 'empty.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    db.init_db()
    assert record_closes([], START, Risk(), url) == {"ladders": 0, "scored": {}}


def test_ladders_are_priced_only_for_games_starting_soon():
    now = START - timedelta(hours=3)
    event = Event(league="NBA", scheduled_start=START, home_team="Home", away_team="Away")
    market = Market(event=event, market_type="TOTAL", strike=Decimal("220.5"))
    quotes = [quote(market, "OVER", -110, now), quote(market, "UNDER", -110, now)]
    assert ladder_snapshots(quotes, now, Risk(), starting_within=timedelta(hours=1)) == []
    assert len(ladder_snapshots(quotes, now, Risk(), starting_within=timedelta(hours=4))) == 1


def test_a_whole_number_main_line_anchors_a_conversion_within_its_own_range():
    lines = {"222": line("0.47", push=True)}
    result = score(strike="220.5", ladder=ladder(lines, main="222"), entry_main_line="221")
    assert result["method"] == "converted"
    assert result["conversion_points"] == Decimal("1.5")
    assert result["line_move"] == Decimal(1)
    # Robust: power's 46% (given no push) at 222 -> 0.46 * (1 - P(222)) + P(221) + P(222).
    assert result["close_fair_probability"] == pytest.approx(
        Decimal("0.4961"), abs=Decimal("0.0005")
    )
    # 2.5 points is beyond the whole-number range (1.5), though within the half-point one (2).
    far = score(strike="219.5", ladder=ladder(lines, main="222"))
    assert far["method"] == "none"
    assert "beyond the validated conversion range (1.5 points)" in far["reason"]


def test_a_further_half_point_line_is_used_when_the_whole_number_one_is_out_of_range():
    lines = {"222": line("0.47", push=True), "217.5": line("0.6", source="alternate")}
    result = score(strike="219.5", ladder=ladder(lines, main="222"))
    assert result["method"] == "converted"
    assert result["conversion_points"] == 2


def test_an_exact_close_matches_the_trades_kind_of_line():
    # A whole-number trade closes only on a whole-number (push) line, never on a line the
    # ladder did not mark as push-capable.
    result = score(strike="222", ladder=ladder({"222": line("0.47")}, main="222"))
    assert result["method"] == "none"
    assert "whole-number line not quoted" in result["reason"]


def test_a_whole_number_trade_closes_exactly_on_its_whole_number_line():
    lines = {"222": line("0.47", push=True), "221.5": line("0.5", source="alternate")}
    result = score(strike="222", ladder=ladder(lines, main="222"))
    assert result["method"] == "exact"
    assert result["close_fair_probability"] == Decimal("0.46")  # robust: power


def test_a_whole_number_trade_is_never_converted():
    result = score(strike="222", ladder=ladder({"221.5": line("0.5")}, main="221.5"))
    assert result["method"] == "none"
    assert "whole-number line not quoted at the close" in result["reason"]


def test_a_whole_number_alternate_is_not_a_conversion_anchor():
    lines = {
        "221": {**line("0.5", source="alternate"), "push": True},
        "217.5": line("0.6", source="alternate"),
    }
    result = score(strike="219.5", ladder=ladder(lines, main="217.5"))
    assert result["method"] == "converted"
    assert result["conversion_points"] == 2  # from 217.5, not the closer 221 alternate
