"""API reads that must not re-scan the whole store on every call (2026-11-18 outage).

The store outgrew the server's memory and full scans made /opportunities and /health take
20-90 s, so the dashboard's board stopped refreshing. These pin the incremental paths to the
same answers as a full read.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from nfr.api import routes
from nfr.api.app import create_app
from nfr.persistence import db
from nfr.persistence.repositories import OpportunityRepository
from nfr.services import record
from tests.test_services import scan_row


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'scan.db'}")
    db.init_db()
    routes._metrics_memo.clear()
    routes._health_aggregates.clear()
    yield tmp_path
    routes._metrics_memo.clear()
    routes._health_aggregates.clear()


def poll(minute: int, expected_return: str) -> dict:
    moment = f"2026-09-18T12:{minute:02d}:00+00:00"
    return scan_row(
        0, received_at=moment, latest_quote_received_at=moment, net_edge=expected_return
    )


def test_resumed_metrics_match_a_full_read(store):
    record.record_scan([poll(0, "0.0100")])
    record.record_scan([poll(1, "0.0300")])  # the best so far
    memo: dict = {}
    with db.session_scope(read_only=True) as session:
        [opportunity_id] = [
            o.opportunity_id
            for o, _ in OpportunityRepository(session).list(
                routes.OpportunityFilters(environment="live"), 10, 0
            )[0]
        ]
        first = OpportunityRepository(session).metrics([opportunity_id], memo=memo)

    record.record_scan([poll(2, "0.0500")])  # a new best after the memo was filled
    with db.session_scope(read_only=True) as session:
        resumed = OpportunityRepository(session).metrics([opportunity_id], memo=memo)
        full = OpportunityRepository(session).metrics([opportunity_id])

    assert resumed == full
    assert (
        resumed[opportunity_id]["best_expected_return"]
        > first[opportunity_id]["best_expected_return"]
    )
    assert resumed[opportunity_id]["best_observed_at"].minute == 2
    assert resumed[opportunity_id]["observation_count"] == 3


def test_best_edge_ignores_placeholder_fairs(store):
    """An invalid fair (0.5 placeholder) attached to an existing opportunity is not its best."""

    record.record_scan([poll(0, "0.0100")])
    moment = "2026-09-18T12:01:00+00:00"
    invalid = scan_row(
        0, received_at=moment, latest_quote_received_at=moment, net_edge="0.4000", raw_edge="0.4100"
    )
    invalid.update(
        fair_valid=False,
        fair_reason="missing provider timestamp",
        fair_probability="0.5",
        ask="0.0900",
    )
    record.record_scan([invalid])
    with db.session_scope(read_only=True) as session:
        [opportunity_id] = [
            o.opportunity_id
            for o, _ in OpportunityRepository(session).list(
                routes.OpportunityFilters(environment="live"), 10, 0
            )[0]
        ]
        metrics = OpportunityRepository(session).metrics([opportunity_id])[opportunity_id]

    assert metrics["observation_count"] == 2
    assert metrics["best_expected_return"] < 0.4
    assert metrics["best_probability_edge"] < 0.4
    assert metrics["best_observed_at"].minute == 0


def test_health_serves_cached_counts_but_live_ingest_freshness(store):
    record.record_scan([poll(0, "0.0100")])
    with TestClient(create_app()) as client:
        first = client.get("/api/v1/health").json()
        record.record_scan([poll(5, "0.0100")])
        second = client.get("/api/v1/health").json()

    assert first["observations"] == second["observations"] == 1  # counts cached for the TTL
    assert second["last_ingest_at"]["owls_insight"] > first["last_ingest_at"]["owls_insight"]
