"""The research-strategy replay over saved scans and the closing-line data screens (2026-12-08)."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from nfr.services.closing_line import (
    MAX_CLOSE_FAIR_MOVE,
    research_replay,
    screen_close,
    unscored_line_moved,
)
from research import replay_research_strategies as replay
from tests.venues.test_best_venue import venue, venue_fees

POLLS = [
    ("2026-09-18T12:00:00+00:00", "2026-09-18T12:00:05+00:00"),
    ("2026-09-18T12:01:30+00:00", "2026-09-18T12:01:35+00:00"),
    ("2026-09-18T12:03:00+00:00", "2026-09-18T12:03:05+00:00"),
]


def _at(text):
    return datetime.fromisoformat(text)


def novig_row(received, ask="0.5000", fair="0.5600"):
    return venue(
        "novig",
        ask,
        robust_fair_probability=fair,
        received_at=received,
        latest_quote_received_at="2026-09-18T11:59:58+00:00",
        source_age_seconds="5",
    )


@pytest.fixture
def rows_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(replay, "load_venue_fees", venue_fees)
    # Kalshi polls carry no qualifying row here; they set the scan clock.
    with (tmp_path / "board_census_rows.jsonl").open("w") as handle:
        for poll, read in POLLS:
            handle.write(json.dumps({"poll_started_at": poll, "received_at": read}) + "\n")
        handle.write('{"poll_started_at": "2026-09-18T12:0')  # a partial last line
    with (tmp_path / "venue_census_rows.jsonl").open("w") as handle:
        for received in ("2026-09-18T12:00:10+00:00", "2026-09-18T12:01:40+00:00"):
            handle.write(json.dumps(novig_row(received)) + "\n")
    return tmp_path


def test_replay_runs_each_strategy_scan_by_scan_with_its_own_history(rows_dir):
    strategies, _, coverage = replay.replay(rows_dir)
    entries = {s.variant.strategy_id: s.trades for s in strategies}
    assert coverage["scans"] == 3
    # First scan: best-venue and the history-free filters open at once.
    [best] = entries["ssd-paper-ev-best"]
    assert best["entered_at"] == _at(POLLS[0][1])
    assert best["venue"] == "novig" and best["entry_price"] == Decimal("0.5000")
    assert entries["ssd-paper-mid"][0]["entered_at"] == _at(POLLS[0][1])
    # Persist needs the edge 45-180 s earlier: the second scan (90 s after the first).
    [persist] = entries["ssd-paper-persist"]
    assert persist["entered_at"] == _at(POLLS[1][1])
    assert persist["gate"]["edge_then"] == "0.0600"
    # Lead and steam need a Pinnacle move 3-15 min earlier: none here.
    assert entries["ssd-paper-lead"] == [] and entries["ssd-paper-steam"] == []
    # One position per event: the second scan opens nothing more for best-venue.
    assert len(entries["ssd-paper-ev-best"]) == 1


def _trade(**kw):
    values = {
        "event_id": "evt_1",
        "side_key": ("novig", "t", "o", "HOME"),
        "league": "NBA",
        "market_type": "SPREAD",
        "strike": "-3.5",
        "selection": "HOME",
        "scheduled_start": datetime(2026, 12, 8, 0, 0, tzinfo=UTC),
        "entered_at": datetime(2026, 12, 7, 20, 0, tzinfo=UTC),
        "entry_price": Decimal("0.50"),
        "entry_fee": Decimal("0.01"),
        "entry_robust_fair": Decimal("0.52"),
    }
    values.update(kw)
    return values


def _ladder(lines, main="-3.5"):
    return SimpleNamespace(
        observed_at=datetime(2026, 12, 7, 23, 59, tzinfo=UTC),
        main_strike=Decimal(main),
        game_total=Decimal(225),
        lines=lines,
    )


LINE = {"valid": True, "p": {"proportional": "0.55", "power": "0.54"}}


def test_close_priority_exact_then_scan_row_then_conversion():
    trade = _trade()
    ladders = {"evt_1:SPREAD": _ladder({"-3.5": LINE})}
    scan_close = {
        trade["side_key"]: (datetime(2026, 12, 7, 23, 58, tzinfo=UTC), Decimal("0.53"), None)
    }
    exact = replay.close_of(trade, ladders, scan_close)
    # Robust close = least favourable method for the side.
    assert exact["close_source"] == "pinnacle_exact"
    assert exact["net_clv"] == Decimal("0.54") - Decimal("0.50") - Decimal("0.01")
    # The line is not quoted at the close: the side's last scan row before the start wins.
    moved = {"evt_1:SPREAD": _ladder({"-4.5": LINE}, main="-4.5")}
    assert replay.close_of(trade, moved, scan_close)["close_source"] == "venue_observation"
    # No scan row either: converted from the nearest quoted line.
    assert replay.close_of(trade, moved, {})["close_source"] == "pinnacle_converted"
    # Nothing at all: censored, with the reason.
    censored = replay.close_of(trade, {}, {})
    assert censored["status"] == "censored" and censored["reason"]


def test_a_line_past_the_conversion_range_is_bounded_in_the_right_direction():
    far = {"evt_1:SPREAD": _ladder({"-10.5": LINE}, main="-10.5")}
    # HOME -6.5 against a -10.5 market: home gives fewer points, better for HOME.
    better = replay.close_of(_trade(strike="-6.5"), far, {})
    assert better["status"] == "censored"
    assert better["bounded"]["bound"] == "lower" and better["bounded"]["bound_line"] == "-8.5"
    assert unscored_line_moved("SPREAD", "-6.5", "HOME", "-10.5") == "for"
    # AWAY at -6.5 (gets 6.5) against a +10.5 market: worse for AWAY, an upper bound.
    worse = replay.close_of(_trade(strike="-6.5", selection="AWAY"), far, {})
    assert worse["bounded"]["bound"] == "upper"
    assert unscored_line_moved("SPREAD", "-6.5", "AWAY", "-10.5") == "against"
    # Totals: OVER 230.5 against a 226.5 close is worse for OVER.
    assert unscored_line_moved("TOTAL", "230.5", "OVER", "226.5") == "against"
    assert unscored_line_moved("TOTAL", "230.5", "UNDER", "226.5") == "for"
    assert unscored_line_moved("MONEY", None, "HOME", None) is None


def test_integrity_flags_of_a_replayed_entry():
    row = {"series_ticker": "KXNBAGAME", "league": "NCAAB", "fair_probability": "0.5", "ask": "0.5"}
    assert replay.integrity_flag(row) == "wrong_game_mapping"
    row = {"series_ticker": "KXNBAGAME", "league": "NBA", "fair_probability": "0.80", "ask": "0.60"}
    assert replay.integrity_flag(row) == "implausible_entry_price"
    row = {"series_ticker": "KXNBAGAME", "league": "NBA", "fair_probability": "0.55", "ask": "0.50"}
    assert replay.integrity_flag(row) is None
    # A venue row is checked through the Kalshi contract it settles from.
    row = {
        "venue": "novig",
        "settlement_ref_ticker": "KXNFLGAME-26DEC07X-Y",
        "league": "NCAAF",
        "fair_probability": "0.5",
        "ask": "0.5",
    }
    assert replay.integrity_flag(row) == "wrong_game_mapping"


def test_close_screen_censors_implausible_moves_only():
    closed = {
        "status": "closed",
        "entry_fair_probability": "0.50",
        "close_fair_probability": str(Decimal("0.50") + MAX_CLOSE_FAIR_MOVE),
    }
    assert screen_close(closed) is closed  # at the limit: kept
    wild = {**closed, "close_fair_probability": "0.70"}
    assert screen_close(wild)["status"] == "censored"
    assert screen_close(wild)["close_excluded"] == "implausible_close_move"
    # No robust entry fair: the proportional one is the reference.
    legacy = {**wild, "entry_fair_probability": None, "entry_fair_probability_proportional": "0.6"}
    assert screen_close(legacy)["status"] == "closed"


def test_report_serves_the_latest_replay_or_nothing(tmp_path):
    path = tmp_path / "research_replay.json"
    assert research_replay(path) is None
    path.write_text(
        json.dumps(
            {
                "methodology_version": replay.REPLAY_VERSION,
                "coverage": {"scans": 3, "first": "a", "last": "b", "extra": 1},
                "by_strategy": {"ssd-paper-late": {"trades": 2, "closed_events": 1, "noise": 1}},
            }
        )
    )
    served = research_replay(path)
    assert served["coverage"]["scans"] == 3 and "extra" not in served["coverage"]
    assert served["by_strategy"]["ssd-paper-late"]["trades"] == 2
    assert "noise" not in served["by_strategy"]["ssd-paper-late"]


def test_replay_summary_weights_games_and_reports_bounds():
    items = [
        {"event_id": "a", "status": "closed", "net_clv": Decimal("0.02"), "fair_move": Decimal(0),
         "net_clv_proportional": None, "entry_price": Decimal("0.5")},
        {"event_id": "a", "status": "closed", "net_clv": Decimal("0.00"), "fair_move": Decimal(0),
         "net_clv_proportional": None, "entry_price": Decimal("0.5")},
        {"event_id": "b", "status": "censored", "entry_price": Decimal("0.5"),
         "bounded": {"bound": "upper", "net_clv": Decimal("-0.05")}},
    ]  # fmt: skip
    summary = replay.summarize(items)
    assert summary["closed_events"] == 1
    assert Decimal(summary["mean_net_clv_by_event"]) == Decimal("0.01")
    assert summary["censored_line_moved"] == {"against": 1}
    assert Decimal(summary["mean_net_clv_by_event_with_bounds"]) == Decimal("-0.02")


def test_segments_rotated_before_the_start_are_not_read(tmp_path):
    for name in (
        "board_census_rows-20261201T075905Z.jsonl.gz",
        "board_census_rows-20261201T111709Z.jsonl.gz",
        "board_census_rows.jsonl",
    ):
        (tmp_path / name).write_text("")
    names = [
        p.rsplit("/", 1)[-1]
        for p in replay._segments(tmp_path, "board_census_rows", replay.DEFAULT_SINCE)
    ]
    assert names == ["board_census_rows-20261201T111709Z.jsonl.gz", "board_census_rows.jsonl"]
