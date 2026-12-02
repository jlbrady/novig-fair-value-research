"""Default API responses are unchanged by venue rows and the best-venue strategy.

Everything below is captured with Kalshi data only, then Novig rows and ``ssd-paper-ev-best``
trades are added, and every default response must be identical. The new data appears only
behind an explicit ``venue`` or ``strategy_id``.
"""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from nfr.paper_best import BEST_STRATEGY_ID
from nfr.paper_demo import process_scan_rows
from nfr.persistence import db
from nfr.services import closing_line
from tests.venues.test_best_venue import NOW, kalshi, run_scan, venue

DEFAULT_GETS = [
    "/api/v1/opportunities?environment=all&limit=200",
    "/api/v1/observations?environment=all&limit=200",
    "/api/v1/trades?environment=all&limit=200",
    "/api/v1/performance/summary?environment=all",
    "/api/v1/performance/series?environment=all",
]
LATER = datetime(2026, 10, 3, tzinfo=UTC)


@pytest.fixture
def api(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'defaults.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("API_ACCESS_TOKEN", raising=False)
    db.init_db(url)
    from nfr.api.app import create_app

    with TestClient(create_app()) as client:
        client.url = url
        yield client


def capture(api):
    out = {path: api.get(path).json() for path in DEFAULT_GETS}
    with db.session_scope(api.url, read_only=True) as session:
        out["trade_clv"] = closing_line.trade_report(environment="all", now=LATER, session=session)
        out["candidate_clv"] = closing_line.report(environment="all", now=LATER, session=session)
    for report in ("trade_clv", "candidate_clv"):
        out[report].pop("generated_at", None)
    return out


def test_default_responses_ignore_venue_rows_and_the_best_strategy(api):
    kalshi_rows = [
        kalshi("0.5000", index=i, ingested_at="2026-09-18T12:00:01+00:00") for i in range(3)
    ]
    process_scan_rows([dict(r) for r in kalshi_rows], now=NOW, database_url=api.url)
    before = capture(api)
    assert before[DEFAULT_GETS[2]]["total"] == 3  # 2.5.0 trades exist: a real comparison

    # The same Kalshi rows (idempotent in the store) plus Novig rows for the same games and one
    # Novig-only game: only venue rows and best-venue trades are new.
    run_scan(
        [dict(r) for r in kalshi_rows]
        + [venue("novig", "0.5200", index=i, event=f"e{i}", market=f"m{i}") for i in range(4)],
        api.url,
    )
    after = capture(api)
    for key in before:
        assert after[key] == before[key], key

    best = api.get(f"/api/v1/trades?environment=all&strategy_id={BEST_STRATEGY_ID}").json()
    assert best["total"] == 4
    # Each best-venue trade names its book and carries the other books' candidates at entry.
    assert {item["venue"] for item in best["items"]} == {"kalshi", "novig"}
    novig_trade = next(item for item in best["items"] if item["venue"] == "novig")
    assert novig_trade["fee_basis"] == "charged_at_fill"
    assert novig_trade["venue_ref"]["ticker"].startswith("novig-")
    assert isinstance(novig_trade["entry_alternatives"], list)
    kalshi_only = api.get("/api/v1/trades?environment=all&limit=200").json()["items"]
    assert all(item["venue"] is None for item in kalshi_only)  # 2.5.0 trades: no venue fields
    novig_opps = api.get("/api/v1/opportunities?environment=all&venue=novig").json()
    assert novig_opps["total"] == 4
    assert (
        api.get("/api/v1/observations?environment=all&venue=all").json()["total"]
        > (before[DEFAULT_GETS[1]]["total"])
    )
    summary = api.get("/api/v1/paper/best/summary?environment=all").json()
    assert summary["entries"] == 4 and set(summary["by_venue"]) == {"kalshi", "novig"}
    perf = api.get(
        f"/api/v1/performance/summary?environment=all&strategy_id={BEST_STRATEGY_ID}&venue=novig"
    ).json()
    assert perf != before[DEFAULT_GETS[3]]

    # The cheap observations count (no event join) stays exact with venue rows present.
    novig_obs = api.get("/api/v1/observations?environment=all&venue=novig&limit=200").json()
    assert novig_obs["total"] == len(novig_obs["items"]) == 4
    every = api.get("/api/v1/observations?environment=all&venue=all&limit=200").json()
    assert every["total"] == before[DEFAULT_GETS[1]]["total"] + 4
    # A venue only the best-venue strategy trades is not hidden by the default strategy scope.
    explicit = api.get(
        f"/api/v1/trades?environment=all&venue=novig&strategy_id={BEST_STRATEGY_ID}"
    ).json()
    assert explicit["total"] == summary["by_venue"]["novig"]["entries"] >= 1
    assert api.get("/api/v1/trades?environment=all&venue=novig").json() == explicit
    novig_perf = api.get("/api/v1/performance/summary?environment=all&venue=novig").json()
    assert {**novig_perf, "strategy_id": BEST_STRATEGY_ID} == perf


def test_venue_parameters_are_validated(api):
    assert api.get("/api/v1/trades?venue=bogus").status_code == 422
    assert api.get("/api/v1/opportunities?venue=all").status_code == 200


def test_venue_all_includes_the_best_venue_strategy(api):
    rows = [kalshi("0.5000", index=i, ingested_at="2026-09-18T12:00:01+00:00") for i in range(2)]
    process_scan_rows([dict(r) for r in rows], now=NOW, database_url=api.url)
    run_scan(
        [dict(r) for r in rows] + [venue("novig", "0.5200", index=5, event="e5", market="m5")],
        api.url,
    )
    default = api.get("/api/v1/trades?environment=all&limit=200").json()["total"]
    best = api.get(f"/api/v1/trades?environment=all&strategy_id={BEST_STRATEGY_ID}").json()["total"]
    everything = api.get("/api/v1/trades?environment=all&venue=all&limit=200").json()["total"]
    assert best > 0 and everything == default + best
    summary = api.get("/api/v1/performance/summary?environment=all&venue=all").json()
    assert summary["total_trades"] == everything
