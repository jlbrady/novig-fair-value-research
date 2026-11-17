"""Read API invariants (spec section 8, items 4-5 and 10-13)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from nfr.api.app import allowed_origins, create_app
from nfr.persistence import db
from nfr.persistence.models import OpportunityRow
from nfr.services import record, trading
from tests.test_services import scan_row


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'api.db'}")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))  # no runner files: never started
    db.init_db()

    # Start times are far in the future: status is derived from the wall clock, so a fixed
    # near-term date silently turns every "active" fixture into "event_started" once it passes.
    def future(index):
        return {"scheduled_start": f"2099-10-{index + 1:02d}T23:05:00+00:00"}

    rows = [
        scan_row(0, **future(0)),  # live, positive edge -> opportunity
        scan_row(0, side="AWAY", **future(0)),  # same market, other side
        scan_row(
            1, raw_edge="-0.02", fair_probability="0.40", ask="0.42", **future(1)
        ),  # census only
        scan_row(2, data_environment="synthetic", **future(2)),  # synthetic, separable
    ]
    record.record_scan(rows)
    with db.session_scope() as session:
        opportunity = session.scalars(
            select(OpportunityRow).where(OpportunityRow.selection == "HOME")
        ).first()
    trade = trading.open_demo_trade(
        opportunity.opportunity_id,
        stake=Decimal("100.00"),
        strategy_id="api-test",
        strategy_version="v1",
    )
    trading.settle_demo_trade(trade.demo_trade_id, result="won")
    with TestClient(create_app()) as test_client:
        yield test_client


def test_health_reports_the_store_counts(client, monkeypatch):
    from nfr.api import routes

    fresh = datetime.now(UTC) + timedelta(minutes=1)
    monkeypatch.setattr(routes, "health_clock", lambda: fresh)
    body = client.get("/api/v1/health").json()

    assert body["status"] == "ok" and body["degraded_reasons"] == []
    assert body["database"] == "ok"
    assert body["observations"] == 4
    assert body["trades"] == 1


def test_health_is_degraded_when_ingest_stops(client, monkeypatch):
    # Bug hunt M8: a stopped or idle runner used to leave health "ok" over hours-old data.
    from nfr.api import routes

    later = datetime.now(UTC) + timedelta(hours=1)  # fixtures are ingested at wall-clock time
    monkeypatch.setattr(routes, "health_clock", lambda: later)
    body = client.get("/api/v1/health").json()

    assert body["status"] == "degraded"
    assert body["degraded_reasons"][0].startswith("no new observation for")


def test_opportunities_are_paginated_with_a_total(client):
    body = client.get("/api/v1/opportunities", params={"limit": 1, "offset": 0}).json()

    assert set(body) == {"items", "total", "limit", "offset"}
    assert body["limit"] == 1 and len(body["items"]) == 1
    assert body["total"] == 2
    second = client.get("/api/v1/opportunities", params={"limit": 1, "offset": 1}).json()
    assert second["items"][0]["opportunity_id"] != body["items"][0]["opportunity_id"]


def test_all_observations_expose_rejection_and_census_provenance(client):
    body = client.get("/api/v1/observations", params={"environment": "all", "limit": 50}).json()

    assert body["total"] == 4
    assert all("event" in item and "market" in item for item in body["items"])

    census = client.get(
        "/api/v1/observations",
        params={"environment": "all", "scope": "census", "limit": 50},
    ).json()
    assert census["total"] == 1
    assert census["items"][0]["opportunity_id"] is None


def test_limit_above_the_cap_is_rejected(client):
    assert client.get("/api/v1/opportunities", params={"limit": 201}).status_code == 422
    assert client.get("/api/v1/opportunities", params={"offset": -1}).status_code == 422


def test_opportunity_detail_carries_event_market_latest_and_history(client):
    listing = client.get("/api/v1/opportunities").json()
    opportunity_id = listing["items"][0]["opportunity_id"]

    detail = client.get(f"/api/v1/opportunities/{opportunity_id}").json()
    history = client.get(f"/api/v1/opportunities/{opportunity_id}/observations").json()

    assert detail["event"]["home_participant"]
    assert detail["market"]["venue"] == "kalshi"
    assert detail["latest_observation"]["observation_id"]
    assert detail["observation_count"] >= 1
    assert history["total"] >= 1
    assert all(item["opportunity_id"] == opportunity_id for item in history["items"])


def test_unknown_ids_return_404(client):
    assert client.get("/api/v1/opportunities/nope").status_code == 404
    assert client.get("/api/v1/trades/nope").status_code == 404
    assert client.get("/api/v1/markets/nope").status_code == 404


def test_filters_actually_filter(client):
    by_status = client.get("/api/v1/opportunities", params={"status": "active"}).json()
    by_sport = client.get("/api/v1/opportunities", params={"sport": "baseball"}).json()
    no_match = client.get("/api/v1/opportunities", params={"league": "NHL"}).json()
    too_high = client.get("/api/v1/opportunities", params={"min_expected_value": "0.5"}).json()

    assert by_status["total"] == 2
    assert by_sport["total"] == 2
    assert no_match["total"] == 0
    assert too_high["total"] == 0


def test_trades_are_presented_as_simulated_and_read_only(client):
    body = client.get("/api/v1/trades").json()
    trade = body["items"][0]

    assert body["total"] == 1
    assert trade["is_simulated"] is True
    assert trade["status"] == "won"
    assert trade["net_pnl"] == pytest.approx(96.0)  # 100 stake at 0.50, won, minus 0.02 x 200 fee
    assert trade["return_fraction"] == pytest.approx(0.96)
    assert trade["settlement_status"] == "resolved"
    assert trade["entry_source"] == "owls_insight"
    assert trade["entry_observed_at"] == "2026-09-18T12:00:00Z"
    assert trade["entry_fees_total"] == pytest.approx(4.0)
    assert "identity_key" not in trade
    assert trade["event"]["league"] == "MLB"


def test_performance_summary_and_series_match_the_ledger(client):
    summary = client.get("/api/v1/performance/summary").json()
    points = client.get("/api/v1/performance/series", params={"bucket": "day"}).json()

    assert summary["closed_trades"] == 1
    assert summary["wins"] == 1
    assert summary["realized_net_pnl"] == pytest.approx(96.0)
    assert len(points) == 1
    assert points[0]["cumulative_realized_net_pnl"] == pytest.approx(96.0)
    assert client.get("/api/v1/performance/series", params={"bucket": "week"}).status_code == 422


def test_synthetic_data_is_separable(client):
    live = client.get("/api/v1/opportunities").json()
    synthetic = client.get("/api/v1/opportunities", params={"environment": "synthetic"}).json()
    everything = client.get("/api/v1/opportunities", params={"environment": "all"}).json()

    assert live["total"] == 2
    assert synthetic["total"] == 1
    assert everything["total"] == 3
    assert all(item["data_environment"] == "synthetic" for item in synthetic["items"])


def test_units_and_timestamps_follow_the_contract(client):
    observation = client.get("/api/v1/opportunities").json()["items"][0]["latest_observation"]

    assert 0 <= observation["market_price"] <= 1
    assert 0 <= observation["market_implied_probability"] <= 1
    assert observation["market_price"] == observation["market_implied_probability"]
    assert observation["observed_at"].endswith("Z")
    assert observation["ingested_at"].endswith("Z")
    assert isinstance(observation["market_price"], float)
    # edges are signed per-$1 quantities, not probabilities
    assert observation["expected_return"] < 0


def test_no_write_route_exists(client):
    methods: set[str] = set()
    for route in create_app().routes:
        methods |= set(getattr(route, "methods", set()) or set())

    assert not methods & {"POST", "PUT", "PATCH", "DELETE"}
    assert client.post("/api/v1/opportunities", json={}).status_code == 405


def test_openapi_is_served(client):
    schema = client.get("/openapi.json").json()

    assert schema["info"]["title"]
    assert "/api/v1/opportunities" in schema["paths"]


def test_market_observations_expose_the_census_including_unattached_rows(client):
    """A row with no positive edge has no opportunity but must still be readable."""
    market_id = client.get("/api/v1/opportunities").json()["items"][0]["market"]["market_id"]
    page = client.get(f"/api/v1/markets/{market_id}/observations").json()

    assert page["total"] >= 2  # positive-edge row plus the census-only row
    assert all(item["market_id"] == market_id for item in page["items"])
    assert all(item["selection"] for item in page["items"])
    filtered = client.get(
        f"/api/v1/markets/{market_id}/observations", params={"selection": "AWAY"}
    ).json()
    assert filtered["total"] <= page["total"]
    assert client.get("/api/v1/markets/does-not-exist/observations").status_code == 404


def test_cors_origins_are_configurable_but_a_wildcard_is_refused(monkeypatch):
    monkeypatch.setenv("API_ALLOWED_ORIGINS", "http://localhost:3000, https://dash.example")
    assert allowed_origins() == ["http://localhost:3000", "https://dash.example"]

    monkeypatch.setenv("API_ALLOWED_ORIGINS", "*")
    with pytest.raises(ValueError, match="wildcard"):
        allowed_origins()

    # an explicit empty value (the env var is ignored when empty) must fail closed too
    from nfr.config import Settings

    with pytest.raises(ValueError, match="at least one origin"):
        allowed_origins(Settings(api_allowed_origins=""))


def test_frontend_contract_requests_are_satisfied(client):
    """R-1..R-8 from the SillySportsDash contract-requests document."""
    # R-1 embedded event/market summary; R-2 latest observation; R-3 best observed at;
    # R-4 lifecycle reason; R-7 display-ready selection label.
    row = client.get("/api/v1/opportunities", params={"environment": "all", "limit": 1}).json()[
        "items"
    ][0]
    assert row["event"]["display_name"]
    assert row["event"]["scheduled_start"].endswith("Z")
    assert row["market"]["market_type"]
    assert row["latest_observation"]["observed_at"].endswith("Z")
    assert row["latest_observation"]["market_implied_probability"] is not None
    assert row["best_observed_at"] is not None
    assert row["status_reason"]
    assert row["selection_label"] not in {"HOME", "AWAY", "OVER", "UNDER", ""}

    # R-5 health/freshness fields.
    health = client.get("/api/v1/health").json()
    assert health["schema_version"]
    assert health["data_environment"] in {"live", "synthetic", "mixed", "none"}
    assert isinstance(health["last_ingest_at"], dict)

    # R-6 summary window and explicit bucket boundaries.
    summary = client.get("/api/v1/performance/summary", params={"environment": "all"}).json()
    assert summary["since"] and summary["until"]
    point = client.get("/api/v1/performance/series", params={"environment": "all"}).json()[0]
    assert point["bucket_end"] > point["bucket_start"]
    assert point["incremental_net_pnl"] == point["realized_net_pnl"]

    # R-8 opportunity history must never contain census rows (opportunity_id is null).
    history = client.get(
        f"/api/v1/opportunities/{row['opportunity_id']}/observations", params={"limit": 50}
    ).json()
    assert history["total"] >= 1
    assert all(item["opportunity_id"] == row["opportunity_id"] for item in history["items"])


def test_comma_separated_status_filter_matches_the_frontend_client(client):
    """SillySportsDash sends ?status=expired,event_started,settled,invalidated."""
    single = client.get(
        "/api/v1/opportunities", params={"status": "active", "environment": "all"}
    ).json()
    many = client.get(
        "/api/v1/opportunities",
        params={"status": "active,expired", "environment": "all"},
    ).json()
    assert many["total"] >= single["total"]
    assert any(item["status"] == "active" for item in many["items"])


def test_default_environment_is_configurable_for_demo_servers(client, monkeypatch):
    """API_DEFAULT_ENVIRONMENT=all lets the seeded synthetic dataset serve without a param."""
    monkeypatch.setenv("API_DEFAULT_ENVIRONMENT", "all")
    without_param = client.get("/api/v1/opportunities").json()
    with_param = client.get("/api/v1/opportunities", params={"environment": "all"}).json()
    assert without_param["total"] == with_param["total"] > 0


@pytest.mark.parametrize(
    "query",
    [
        "/api/v1/opportunities?detected_before=2026-11-15T00:00:00",
        "/api/v1/observations?observed_after=2026-11-15T00:00:00",
        "/api/v1/trades?opened_after=2026-11-15T00:00:00",
        "/api/v1/performance/series?since=2026-11-15T00:00:00",
    ],
)
def test_a_naive_datetime_filter_is_a_422_not_a_500(client, query):
    # Bug hunt M12: offset-less filters reached the UTC column type and raised.
    assert client.get(query).status_code == 422
    assert client.get(query + "%2B00:00").status_code == 200


def test_spread_labels_carry_the_selected_sides_own_line(tmp_path, monkeypatch):
    # Bug hunt H10: strikes are home-anchored, so an AWAY spread row on strike +1.5 is the
    # away team at -1.5; the label used to show the raw strike.
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'spread.db'}")
    db.init_db()
    common = {
        "market_type": "SPREAD",
        "strike": "1.5",
        "home_team": "Detroit Lions",
        "away_team": "Kansas City Chiefs",
        "scheduled_start": "2099-10-01T23:05:00+00:00",
    }
    record.record_scan([scan_row(0, side="AWAY", **common), scan_row(0, side="HOME", **common)])
    with TestClient(create_app()) as test_client:
        items = test_client.get("/api/v1/opportunities").json()["items"]
    labels = {
        item["selection"]: (item["selection_label"], item["selection_line"]) for item in items
    }
    assert labels["AWAY"] == ("Kansas City Chiefs -1.5", -1.5)
    assert labels["HOME"] == ("Detroit Lions +1.5", 1.5)
