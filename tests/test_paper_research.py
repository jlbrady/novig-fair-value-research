"""Research paper strategies (owner, 2026-12-07): each keeps best-venue candidates passing one
extra test. Paper only; never mirrored by real money."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select

from nfr import paper_research as research
from nfr.paper_best import FAMILY_STRATEGY_IDS, RESEARCH_STRATEGY_IDS, BestVariant, Candidate
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow
from nfr.safety import LIVE_MIRROR_VARIABLE, live_mirror_strategy
from nfr.services.record import record_scan
from tests.venues.test_best_venue import venue, venue_fees

NOW = datetime(2026, 9, 18, 12, 0, 30, tzinfo=UTC)
SCAN = "2026-09-18T12:00:00+00:00"


@pytest.fixture
def store(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'research.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    db.init_db(url)
    return url


def quote(ask, fair, at, **kw):
    return venue(
        "novig",
        ask,
        robust_fair_probability=fair,
        received_at=at,
        latest_quote_received_at=at,
        ingested_at=at,
        **kw,
    )


def candidate(ask="0.50", fee="0"):
    return Candidate(0, "novig", True, "", ask=Decimal(ask), fee_per_contract=Decimal(fee))


def gate(name):
    return next(v.gate for v in research.VARIANTS if v.strategy_id == name)


def test_every_research_strategy_settles_with_best_venue_and_is_never_mirrored():
    assert tuple(v.strategy_id for v in research.VARIANTS) == RESEARCH_STRATEGY_IDS
    assert set(RESEARCH_STRATEGY_IDS) < set(FAMILY_STRATEGY_IDS)
    for strategy_id in RESEARCH_STRATEGY_IDS:
        assert live_mirror_strategy({LIVE_MIRROR_VARIABLE: strategy_id}) != strategy_id


@pytest.mark.parametrize(
    ("name", "row", "price", "kept"),
    [
        ("ssd-paper-fresh", {"source_age_seconds": "15"}, "0.50", True),
        ("ssd-paper-fresh", {"source_age_seconds": "16"}, "0.50", False),
        ("ssd-paper-late", {"scheduled_start": "2026-09-18T13:00:00+00:00"}, "0.50", True),
        ("ssd-paper-late", {"scheduled_start": "2026-09-18T13:01:00+00:00"}, "0.50", False),
        ("ssd-paper-early", {"scheduled_start": "2026-09-18T18:00:30+00:00"}, "0.50", True),
        ("ssd-paper-early", {"scheduled_start": "2026-09-18T17:59:00+00:00"}, "0.50", False),
        ("ssd-paper-mid", {}, "0.30", True),
        ("ssd-paper-mid", {}, "0.70", True),
        ("ssd-paper-mid", {}, "0.29", False),
        ("ssd-paper-mid", {}, "0.71", False),
        ("ssd-paper-major", {"league": "NBA"}, "0.50", True),
        ("ssd-paper-major", {"league": "NCAAB"}, "0.50", False),
        ("ssd-paper-within6h", {"scheduled_start": "2026-09-18T18:00:30+00:00"}, "0.50", True),
        ("ssd-paper-within6h", {"scheduled_start": "2026-09-18T18:01:00+00:00"}, "0.50", False),
        ("ssd-paper-no-longshot", {}, "0.30", True),
        ("ssd-paper-no-longshot", {}, "0.29", False),
        # 1% of the price: 0.32c at 32c passes, 0.36c at 40c does not (0.9%).
        ("ssd-paper-pct", {"ev": "0.0032"}, "0.32", True),
        ("ssd-paper-pct", {"ev": "0.0036"}, "0.40", False),
        # The blanket 0.5c would refuse the first and pass this one (0.55% of a 90c price).
        ("ssd-paper-pct", {"ev": "0.005"}, "0.90", False),
    ],
)
def test_simple_research_filters(name, row, price, kept):
    probe = candidate(price)
    if "ev" in row:
        probe.ev_per_contract = Decimal(row["ev"])
    reason, _ = gate(name)(None, row, {}, NOW, probe)
    assert (reason is None) is kept


def test_persist_needs_the_edge_45_to_180_seconds_earlier(store):
    run = gate("ssd-paper-persist")
    rows = [quote("0.5000", "0.5600", SCAN)]
    with db.session_scope(store) as session:
        outcome = record_scan(rows).model_dump(mode="json")["outcomes"][0]
        reason, _ = run(session, rows[0], outcome, NOW, candidate())
        assert "the edge is new this scan" in reason
    record_scan([quote("0.5000", "0.5500", "2026-09-18T11:59:00+00:00")])  # 90 s earlier
    with db.session_scope(store) as session:
        reason, details = run(session, rows[0], outcome, NOW, candidate())
        assert reason is None and details["edge_then"] == "0.0500"
        reason, _ = run(session, rows[0], outcome, NOW, candidate(fee="0.06"))
        assert "no edge 45-180 s earlier" in reason


def test_steam_needs_a_two_cent_pinnacle_move(store):
    run = gate("ssd-paper-steam")
    record_scan([quote("0.5000", "0.5450", "2026-09-18T11:55:00+00:00")])
    rows = [quote("0.5000", "0.5600", SCAN)]
    with db.session_scope(store) as session:
        outcome = record_scan(rows).model_dump(mode="json")["outcomes"][0]
        reason, _ = run(session, rows[0], outcome, NOW, candidate())
        assert "needs +2.00c" in reason  # moved 1.5c: enough for ssd-paper-lead, not steam
        assert gate("ssd-paper-lead")(session, rows[0], outcome, NOW, candidate())[0] is None


def test_one_scan_runs_every_strategy_with_its_own_positions(store):
    rows = [quote("0.5000", "0.5600", SCAN, league="MLB")]
    outcomes = record_scan(rows).model_dump(mode="json")["outcomes"]
    results = research.process_research(
        rows, outcomes, now=NOW, database_url=store, fees_by_venue=venue_fees()
    )
    assert [r["strategy_id"] for r in results] == list(RESEARCH_STRATEGY_IDS)
    opened = {r["strategy_id"] for r in results if r.get("opened")}
    # Fresh quote (5 s), MLB, price 0.50, game 13 days out (tests/conftest widens the 3-day
    # window for these fixtures); no earlier quote for lead, steam or persist.
    # Price 0.50 (not a longshot) and 6c per contract (12% of the price): both new filters pass.
    assert opened == {
        "ssd-paper-fresh",
        "ssd-paper-early",
        "ssd-paper-mid",
        "ssd-paper-major",
        "ssd-paper-no-longshot",
        "ssd-paper-pct",
    }
    with db.session_scope(store) as session:
        ids = session.scalars(select(DemoTradeRow.strategy_id)).all()
    assert sorted(ids) == sorted(opened)


def test_nothing_qualified_skips_the_database(store, monkeypatch):
    rows = [quote("0.5000", "0.4000", SCAN)]  # no edge
    outcomes = record_scan(rows).model_dump(mode="json")["outcomes"]
    monkeypatch.setattr(research, "process_best", lambda *a, **k: pytest.fail("not needed"))
    results = research.process_research(
        rows, outcomes, now=NOW, database_url=store, fees_by_venue=venue_fees()
    )
    assert all(r["opened"] == 0 for r in results)


def test_one_failing_strategy_never_stops_the_others(store, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("boom")

    variants = (BestVariant("ssd-paper-broken", "0", gate=broken), *research.VARIANTS[1:2])
    monkeypatch.setattr(research, "VARIANTS", variants)
    record_scan([quote("0.5000", "0.5600", "2026-09-18T11:59:00+00:00")])
    rows = [quote("0.5000", "0.5600", SCAN)]
    outcomes = record_scan(rows).model_dump(mode="json")["outcomes"]
    results = research.process_research(
        rows, outcomes, now=NOW, database_url=store, fees_by_venue=venue_fees()
    )
    assert "boom" in results[0]["error"] and results[1]["opened"] == 1


def test_research_trades_are_hidden_from_every_default_view():
    from sqlalchemy.dialects import sqlite

    from nfr.venues.filters import trade_strategy_clause

    def sql(clause):
        return str(clause.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))

    for venue_name in (None, "kalshi", "novig", "prophetx", "all"):
        text = sql(trade_strategy_clause(None, venue_name))
        assert all(f"'{name}'" in text for name in RESEARCH_STRATEGY_IDS), venue_name
    assert "ssd-paper-mid" in sql(trade_strategy_clause("ssd-paper-mid", "all"))


def test_trade_report_splits_research_out_and_recuts_past_trades(store):
    from nfr.paper_best import process_best
    from nfr.services.closing_line import trade_report

    record_scan([quote("0.5000", "0.5500", "2026-09-18T11:59:00+00:00", league="MLB")])
    rows = [quote("0.5000", "0.5600", SCAN, league="MLB")]
    outcomes = record_scan(rows).model_dump(mode="json")["outcomes"]
    fees = venue_fees()
    assert process_best(rows, outcomes, now=NOW, database_url=store, fees_by_venue=fees)["opened"]
    research.process_research(rows, outcomes, now=NOW, database_url=store, fees_by_venue=fees)

    report = trade_report(environment="all", venue="all", now=NOW)
    # Re-cut of persist: no quote on the next scan yet, so the edge is taken to have gone.
    assert report["items"][0]["research_filters"]["ssd-paper-persist"] == "refused"
    record_scan([quote("0.5000", "0.5550", "2026-09-18T12:02:00+00:00", league="MLB")])
    report = trade_report(environment="all", venue="all", now=NOW)
    assert [item["strategy_id"] for item in report["items"]] == ["ssd-paper-ev-best"]
    assert report["summary"]["candidates"] == 1  # research trades never inflate the main view
    assert report["by_research_strategy"]["ssd-paper-persist"]["candidates"] == 1
    assert report["by_research_strategy"]["ssd-paper-late"]["candidates"] == 0
    # The same checks, run on the best-venue trade at its entry: the edge still there on the
    # next scan 90 s later (persist kept), no quote 3-15 min earlier (lead and steam refused),
    # 13 days out (early, not late).
    assert report["items"][0]["research_filters"] == {
        "ssd-paper-lead": "refused",
        "ssd-paper-persist": "kept",
        "ssd-paper-steam": "refused",
        "ssd-paper-fresh": "kept",
        "ssd-paper-late": "refused",
        "ssd-paper-early": "kept",
        "ssd-paper-mid": "kept",
        "ssd-paper-major": "kept",
        "ssd-paper-no-longshot": "kept",
        "ssd-paper-pct": "kept",
        "ssd-paper-within6h": "refused",
    }
    recut = report["by_research_filter"]
    assert recut["baseline"]["candidates"] == 1
    assert recut["ssd-paper-mid"]["candidates"] == 1 and recut["ssd-paper-late"]["candidates"] == 0
    # A research strategy named explicitly: its own trades, no re-cut of them.
    mid = trade_report(environment="all", venue="all", now=NOW, strategy_id="ssd-paper-mid")
    assert [i["strategy_id"] for i in mid["items"]] == ["ssd-paper-mid"]
    assert mid["items"][0]["research_filters"] is None
    assert all(c["candidates"] == 0 for c in mid["by_research_strategy"].values())
