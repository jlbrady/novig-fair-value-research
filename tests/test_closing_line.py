"""Closing-line value evaluation (clv-v2; clv-v1 via basis="proportional"): entry/close selection, no look-ahead, clustering."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from nfr.api.app import create_app
from nfr.persistence import db
from nfr.services import closing_line, record
from tests.test_services import scan_row

START = datetime(2030, 5, 1, 23, 0, tzinfo=UTC)


@pytest.fixture
def store(tmp_path, monkeypatch):
    from nfr.api import routes

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'clv.db'}")
    db.init_db()
    routes._closing_line_cache.clear()  # process-wide cache must not leak between stores
    yield tmp_path
    routes._closing_line_cache.clear()


def observed(index, minutes_before_start, **overrides):
    """One stored scan row ``minutes_before_start`` before the shared start (negative = after)."""

    moment = START - timedelta(minutes=minutes_before_start)
    values = {
        "scheduled_start": START.isoformat(),
        "received_at": moment.isoformat(),
        "latest_quote_received_at": moment.isoformat(),
        "ask": "0.5000",
        "fair_probability": "0.5100",
        "raw_edge": "0.0100",
        "fee_per_contract": "0.0200",
        "net_edge": "-0.0500",
    }
    values.update(overrides)
    # Most tests use one fair value; the robust-basis tests set the two apart explicitly.
    values.setdefault("robust_fair_probability", values["fair_probability"])
    return scan_row(index, **values)


def edge(fair, ask="0.5000"):
    return {"fair_probability": fair, "ask": ask, "raw_edge": str(Decimal(fair) - Decimal(ask))}


def test_entry_is_first_fee_clearing_valid_observation_and_close_ignores_post_start(store):
    record.record_scan(
        [
            observed(0, 300, **edge("0.5100")),  # raw 0.01 < fee 0.02: not an entry
            observed(0, 240, fair_valid=False, **edge("0.6000")),  # big edge but invalid
            observed(0, 180, **edge("0.5300")),  # first valid fee-clearing -> entry
            observed(0, 120, **edge("0.5400")),
            observed(0, 10, **edge("0.5250", ask="0.5100")),  # last valid pre-start -> close
            observed(0, 5, fair_valid=False, **edge("0.4000")),  # invalid: never a close
            observed(0, -5, **edge("0.9000")),  # after the start: must never be read
        ]
    )

    result = closing_line.report(now=START + timedelta(hours=1))
    [item] = result["items"]

    assert item["status"] == "closed"
    assert item["entry_observed_at"] == (START - timedelta(minutes=180)).isoformat().replace(
        "+00:00", "Z"
    )
    assert Decimal(item["entry_ask"]) == Decimal("0.5")
    assert Decimal(item["close_fair_probability"]) == Decimal("0.525")
    assert Decimal(item["close_minutes_before_start"]) == Decimal(10)
    # net CLV = close fair - entry ask - entry fee = 0.525 - 0.50 - 0.02
    assert Decimal(item["gross_clv"]) == Decimal("0.025")
    assert Decimal(item["net_clv"]) == Decimal("0.005")
    assert Decimal(item["fair_move"]) == Decimal("-0.005")
    assert Decimal(item["venue_move"]) == Decimal("0.01")


def test_candidates_wait_until_start_and_are_censored_without_a_near_start_close(store):
    record.record_scan(
        [
            observed(0, 600, **edge("0.5400")),
            observed(1, 600, **edge("0.5400")),
            observed(1, 15, **edge("0.5200")),
        ]
    )

    before = closing_line.report(now=START - timedelta(minutes=1))
    assert before["summary"]["awaiting_close"] == 2
    assert before["summary"]["closed"] == 0

    after = closing_line.report(now=START + timedelta(minutes=1))
    statuses = {item["event_name"]: item["status"] for item in after["items"]}
    assert sorted(statuses.values()) == ["censored", "closed"]
    censored = next(item for item in after["items"] if item["status"] == "censored")
    # The only observation is the entry itself, which is never its own close (bug hunt M13).
    assert censored["close_minutes_before_start"] is None
    assert censored["net_clv"] is None


def test_summary_clusters_correlated_lines_by_event(store):
    # Event 0 has two lines (both move +0.04 net); event 1 one line (-0.02 net). Unclustered
    # the mean is +0.02; clustered by event it is +0.01.
    record.record_scan(
        [
            observed(0, 100, **edge("0.5300")),
            observed(0, 5, **edge("0.5600")),
            observed(
                0,
                100,
                market_type="TOTAL",
                strike="8.5",
                side="OVER",
                yes_side="OVER",
                kalshi_ticker="KXMLBTOTAL-X-8",
                **edge("0.5300"),
            ),
            observed(
                0,
                5,
                market_type="TOTAL",
                strike="8.5",
                side="OVER",
                yes_side="OVER",
                kalshi_ticker="KXMLBTOTAL-X-8",
                **edge("0.5600"),
            ),
            observed(1, 100, **edge("0.5300")),
            observed(1, 5, **edge("0.5000")),
        ]
    )

    summary = closing_line.report(now=START + timedelta(minutes=1))["summary"]

    assert summary["closed"] == 3
    assert summary["closed_events"] == 2
    assert Decimal(summary["mean_net_clv"]) == Decimal("0.02")
    assert Decimal(summary["mean_net_clv_by_event"]) == Decimal("0.01")
    assert summary["sample_sufficient"] is False


def test_api_serves_live_only_by_default(store):
    record.record_scan(
        [
            observed(0, 100, **edge("0.5300")),
            observed(1, 100, data_environment="synthetic", **edge("0.5300")),
        ]
    )
    with TestClient(create_app()) as client:
        live = client.get("/api/v1/evaluation/closing-line").json()
        both = client.get("/api/v1/evaluation/closing-line", params={"environment": "all"})

    assert live["methodology_version"] == "clv-v2"
    assert live["summary"]["candidates"] == 1
    assert {item["data_environment"] for item in live["items"]} == {"live"}
    assert both.json()["summary"]["candidates"] == 2


def test_report_splits_main_and_alternate_reference_lines(store):
    record.record_scan(
        [
            observed(0, 100, line_source="main", **edge("0.5300")),
            observed(0, 5, line_source="main", **edge("0.5300")),
            observed(1, 100, line_source="alternate", **edge("0.5300")),
            observed(1, 5, line_source="alternate", **edge("0.5000")),
            observed(2, 100, **edge("0.5300")),  # v1 row without provenance
        ]
    )

    result = closing_line.report(now=START + timedelta(minutes=1))

    assert set(result["by_line_source"]) == {"main", "alternate", "unknown"}
    assert Decimal(result["by_line_source"]["main"]["mean_net_clv"]) == Decimal("0.01")
    assert Decimal(result["by_line_source"]["alternate"]["mean_net_clv"]) == Decimal("-0.02")


def test_api_caches_the_report_for_a_short_ttl(store, monkeypatch):
    from nfr.api import routes

    routes._closing_line_cache.clear()
    calls = []
    real = closing_line.report
    monkeypatch.setattr(routes.closing_line, "report", lambda **kw: calls.append(1) or real(**kw))
    with TestClient(create_app()) as client:
        client.get("/api/v1/evaluation/closing-line")
        client.get("/api/v1/evaluation/closing-line")
        monkeypatch.setattr(routes, "CLOSING_LINE_TTL_SECONDS", 0.0)
        routes._closing_line_cache.clear()
        client.get("/api/v1/evaluation/closing-line")

    assert len(calls) == 2
    routes._closing_line_cache.clear()


def test_entered_after_ignores_earlier_entries(store):
    record.record_scan(
        [
            observed(0, 180, **edge("0.5300")),  # fee-clearing, but before the cutoff
            observed(0, 120, **edge("0.5400")),  # first fee-clearing entry after it
            observed(0, 10, **edge("0.5250", ask="0.5100")),
            observed(1, 180, **edge("0.5300")),  # only clears the fee before the cutoff
            observed(1, 10, **edge("0.5050")),
        ]
    )
    cutoff = START - timedelta(minutes=150)

    result = closing_line.report(now=START + timedelta(hours=1), entered_after=cutoff)
    [item] = result["items"]

    assert item["entry_observed_at"] == (START - timedelta(minutes=120)).isoformat().replace(
        "+00:00", "Z"
    )
    assert len(closing_line.report(now=START + timedelta(hours=1))["items"]) == 2


def test_clv_is_scored_on_the_robust_fair_with_proportional_as_a_secondary_column(store):
    # Bug hunt H1: the strategy decides on the robust de-vig; scoring CLV on the (higher)
    # proportional one reported an edge even when Pinnacle never moved.
    longshot = {"ask": "0.2000", "fee_per_contract": "0.0112"}
    unchanged = {"fair_probability": "0.2294", "robust_fair_probability": "0.2135"}
    record.record_scan(
        [
            observed(0, 120, raw_edge="0.0294", **longshot, **unchanged),
            observed(0, 10, raw_edge="0.0294", **longshot, **unchanged),
        ]
    )

    robust = closing_line.report(now=START + timedelta(hours=1))
    [item] = robust["items"]
    assert robust["methodology_version"] == "clv-v2" and robust["fair_basis"] == "robust"
    assert Decimal(item["net_clv"]) == Decimal("0.0023")
    assert Decimal(item["net_clv_proportional"]) == Decimal("0.0182")
    assert Decimal(robust["summary"]["mean_net_clv_by_event_proportional"]) == Decimal("0.0182")

    legacy = closing_line.report(now=START + timedelta(hours=1), basis="proportional")
    assert legacy["methodology_version"] == "clv-v1"
    assert Decimal(legacy["items"][0]["net_clv"]) == Decimal("0.0182")


def test_an_entry_is_never_its_own_close(store):
    # Bug hunt M13: an entry inside the close window with no later valid observation used to
    # be "closed" against itself, reporting its own entry edge as CLV.
    record.record_scan([observed(0, 10, **edge("0.5300"))])

    [item] = closing_line.report(now=START + timedelta(hours=1))["items"]
    assert item["status"] == "censored" and item["net_clv"] is None


def test_closing_line_cache_is_bounded_and_computes_each_key_once(store):
    # Bug hunt M14: every distinct public query added a cache entry forever, and one global
    # lock queued all requests behind any compute.
    from nfr.api import routes

    calls = []
    for index in range(routes.CLOSING_LINE_CACHE_MAX + 10):
        routes._cached_report(("k", index), lambda index=index: calls.append(index) or index)
    assert len(routes._closing_line_cache) == routes.CLOSING_LINE_CACHE_MAX
    assert routes._cached_report(("k", 41), lambda: calls.append("again")) == 41
    assert "again" not in calls
