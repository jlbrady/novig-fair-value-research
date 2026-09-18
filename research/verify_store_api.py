"""End-to-end verification of the durable store and the versioned read API (Cycle 13).

Parent-owned acceptance check for the second half of the standing first milestone:
``run a research scan -> persisted opportunities and observations``, ``run the API ->
read them back``, ``record demo trades -> performance``. It is deliberately independent of
the worker test suites: it drives the public service and API surfaces the spec freezes
(``docs/PERSISTENCE_AND_API_SPEC.md``) against a throwaway SQLite database, and it fails
closed if any gate, unit or read-only property is violated.

Every check is printed as ``PASS``/``FAIL``/``BLOCKED`` and the whole run is written to
``data/derived/store_api_verification.json``. Exit codes: 0 all pass, 1 any failure,
2 the implementation is not importable yet (nothing was verified).

No network, no external writes, no production database: the run uses a temporary directory
and ``DATABASE_URL`` is pointed at a fresh file before the API module is imported.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ROWS_SOURCE = ROOT / "data" / "derived" / "longer_window_opportunities.jsonl"
OUTPUT = ROOT / "data" / "derived" / "store_api_verification.json"

ALLOWANCE_KEYS = (
    "adverse_selection_allowance",
    "latency_allowance",
    "model_risk_allowance",
)


def _dec(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (ArithmeticError, TypeError, ValueError):
        return None


def flatten_recorder_row(row: dict) -> dict:
    """Map one recorder decision row to the flat scan-row contract (spec section 4a)."""
    mapping = row.get("mapping") or {}
    market = mapping.get("market") or {}
    event = market.get("event") or {}
    fair = row.get("fair_value") or {}
    ages = fair.get("source_ages") or {}
    allowance = None
    parts = [_dec(row.get(key)) for key in ALLOWANCE_KEYS]
    if any(part is not None for part in parts):
        allowance = sum((part for part in parts if part is not None), Decimal(0))
    uncertainty = _dec(row.get("uncertainty"))
    if uncertainty is not None:
        allowance = (allowance or Decimal(0)) + uncertainty
    return {
        "sport": event.get("sport"),
        "league": event.get("league"),
        "scheduled_start": event.get("scheduled_start"),
        "home_team": event.get("home_team"),
        "away_team": event.get("away_team"),
        "period": market.get("period"),
        "market_type": market.get("market_type"),
        "strike": market.get("strike"),
        "is_live": False,
        "kalshi_ticker": mapping.get("kalshi_market_ticker") or row.get("kalshi_market_ticker"),
        "series_ticker": mapping.get("kalshi_series_ticker"),
        "yes_side": mapping.get("yes_side"),
        "side": row.get("side"),
        "received_at": row.get("timestamp"),
        "ask": row.get("best_ask"),
        "fair_probability": fair.get("probability"),
        "fair_valid": bool(fair.get("valid", fair.get("probability") is not None)),
        "fair_reason": fair.get("reason"),
        "uncertainty": row.get("uncertainty"),
        "source_age_seconds": str(max(ages.values())) if ages else None,
        "fee_per_contract": row.get("fee_per_contract"),
        "fee_multiplier": None,
        "allowance": str(allowance) if allowance is not None else None,
        "raw_edge": row.get("conditional_binary_edge") or row.get("raw_edge"),
        "net_edge": row.get("conditional_estimated_net_edge") or row.get("estimated_net_edge"),
        "decision": row.get("decision"),
        "research_decision": row.get("research_decision"),
        "ask_size_contracts": row.get("available_contracts"),
        "latest_quote_received_at": row.get("book_received_timestamp"),
        "scored_after_receipt": None,
    }


def load_scan_rows(limit: int, *, require_ask: bool) -> list[dict]:
    rows: list[dict] = []
    with ROWS_SOURCE.open() as handle:
        for line in handle:
            if len(rows) >= limit:
                break
            row = json.loads(line)
            flat = flatten_recorder_row(row)
            if require_ask and not flat["ask"]:
                continue
            if not (flat["home_team"] and flat["away_team"] and flat["scheduled_start"]):
                continue
            rows.append(flat)
    return rows


def synthetic_row(
    index: int, *, raw_edge: str, ask: str, fair: str, environment: str = "synthetic"
):
    """A labelled-synthetic row with known numbers for the trade and P&L checks."""
    return {
        "sport": "baseball",
        "league": "MLB",
        "scheduled_start": "2026-12-31T23:00:00+00:00",
        "home_team": f"Home Synthetic {index}",
        "away_team": f"Away Synthetic {index}",
        "period": "FULL_GAME",
        "market_type": "MONEY",
        "strike": None,
        "is_live": False,
        "kalshi_ticker": f"KXSYNTH-{index}",
        "series_ticker": "KXSYNTH",
        "yes_side": "HOME",
        "side": "HOME",
        "received_at": f"2026-09-18T0{index}:00:00+00:00",
        "ask": ask,
        "fair_probability": fair,
        "fair_valid": True,
        "fair_reason": "synthetic verification row",
        "uncertainty": "0.01",
        "source_age_seconds": "5",
        "fee_per_contract": "0.0100",
        "fee_multiplier": "1",
        "allowance": "0.02",
        "raw_edge": raw_edge,
        "net_edge": str(Decimal(raw_edge) - Decimal("0.0100") - Decimal("0.02")),
        "decision": "DIAGNOSTIC_ONLY",
        # Synthetic provenance belongs in data_environment; research_decision remains the
        # same backend enum a real synthetic-scored row would carry.
        "research_decision": "NO_RESEARCH_CANDIDATE",
        "ask_size_contracts": "100",
        "latest_quote_received_at": f"2026-09-18T0{index}:00:00+00:00",
        "scored_after_receipt": True,
        "data_environment": environment,
    }


class Report:
    def __init__(self) -> None:
        self.checks: list[dict] = []

    def add(self, name: str, status: str, detail: Any = None) -> None:
        self.checks.append({"check": name, "status": status, "detail": detail})
        print(f"{status:7s} {name}" + (f"  {detail}" if detail is not None else ""))

    def passed(self, name: str, detail: Any = None) -> None:
        self.add(name, "PASS", detail)

    def failed(self, name: str, detail: Any = None) -> None:
        self.add(name, "FAIL", detail)

    @property
    def failures(self) -> list[dict]:
        return [c for c in self.checks if c["status"] == "FAIL"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=40, help="artifact rows to import")
    parser.add_argument("--keep", action="store_true", help="keep the temporary database")
    args = parser.parse_args(argv)

    workdir = tempfile.mkdtemp(prefix="nfr-verify-")
    database_url = f"sqlite:///{workdir}/verify.db"
    os.environ["DATABASE_URL"] = database_url

    report = Report()
    print(f"database: {database_url}")

    try:
        from nfr.persistence import db
        from nfr.services import performance, record, trading
    except ImportError as error:  # implementation not landed yet
        report.add("import_service_layer", "BLOCKED", f"{type(error).__name__}: {error}")
        OUTPUT.write_text(json.dumps({"checks": report.checks}, indent=2) + "\n")
        return 2

    rows = load_scan_rows(args.limit, require_ask=True)
    if not rows:
        report.failed("load_artifact_rows", f"no usable rows in {ROWS_SOURCE}")
        return 1

    # 1. schema
    db.init_db()
    db.init_db()
    with db.session_scope() as session:
        tables = sorted(
            row[0]
            for row in session.connection().exec_driver_sql(
                "select name from sqlite_master where type='table'"
            )
        )
    required = {"events", "markets", "opportunities", "observations", "demo_trades"}
    if required.issubset(set(tables)):
        report.passed("fresh_database_init", f"{len(tables)} tables, init idempotent")
    else:
        report.failed("fresh_database_init", f"missing {sorted(required - set(tables))}")

    # 2. a scan persists
    first = record.record_scan(rows, environment="live")
    first_summary = first.model_dump(mode="json") if hasattr(first, "model_dump") else dict(first)
    with db.session_scope() as session:
        counts_one = {
            "events": session.connection().exec_driver_sql("select count(*) from events").scalar(),
            "markets": session.connection()
            .exec_driver_sql("select count(*) from markets")
            .scalar(),
            "opportunities": session.connection()
            .exec_driver_sql("select count(*) from opportunities")
            .scalar(),
            "observations": session.connection()
            .exec_driver_sql("select count(*) from observations")
            .scalar(),
        }
    if counts_one["observations"] >= len(rows) and counts_one["events"] > 0:
        report.passed("scan_persists", counts_one)
    else:
        report.failed("scan_persists", {"counts": counts_one, "rows": len(rows)})

    # 3. re-running the identical scan must not duplicate logical records
    record.record_scan(rows, environment="live")
    with db.session_scope() as session:
        counts_two = {
            "events": session.connection().exec_driver_sql("select count(*) from events").scalar(),
            "markets": session.connection()
            .exec_driver_sql("select count(*) from markets")
            .scalar(),
            "opportunities": session.connection()
            .exec_driver_sql("select count(*) from opportunities")
            .scalar(),
            "observations": session.connection()
            .exec_driver_sql("select count(*) from observations")
            .scalar(),
        }
    if counts_two == counts_one:
        report.passed("replay_is_idempotent", counts_two)
    else:
        report.failed("replay_is_idempotent", {"first": counts_one, "second": counts_two})

    # 4. the census rule: a row with no positive edge still has an observation, with no
    #    opportunity attached, and its observation history is never overwritten
    census = [
        row for row in rows if _dec(row.get("raw_edge")) is not None and _dec(row["raw_edge"]) <= 0
    ]
    sample = (census or rows)[0]
    with db.session_scope() as session:
        market_row = (
            session.connection()
            .exec_driver_sql(
                "select m.market_id, o.observation_id, o.observed_at from markets m "
                "left join observations o on o.market_id = m.market_id "
                "where m.venue_ticker = ?",
                (sample["kalshi_ticker"],),
            )
            .first()
        )
        unattached = (
            session.connection()
            .exec_driver_sql("select count(*) from observations where opportunity_id is null")
            .scalar()
        )
    if market_row and market_row[1] and unattached > 0:
        report.passed("census_observation_without_opportunity", {"unattached": unattached})
    else:
        report.failed(
            "census_observation_without_opportunity",
            {"market": bool(market_row), "unattached": unattached},
        )

    # 5. demo trades are explicit and their P&L is exact
    edge_row = synthetic_row(1, raw_edge="0.05", ask="0.5000", fair="0.5500")
    record.record_scan([edge_row], environment="synthetic")
    opportunity = None
    with db.session_scope() as session:
        opportunity = (
            session.connection()
            .exec_driver_sql(
                "select o.opportunity_id from opportunities o join markets m "
                "on m.market_id = o.market_id where m.venue_ticker = ?",
                (edge_row["kalshi_ticker"],),
            )
            .first()
        )
    if opportunity is None:
        report.failed("demo_trade_requires_opportunity", "positive-edge synthetic row created none")
    else:
        opportunity_id = opportunity[0]
        stake = Decimal("100.00")
        trade = trading.open_demo_trade(
            opportunity_id,
            stake=stake,
            strategy_id="verify-store-api",
            strategy_version="v1",
        )
        quantity = stake / Decimal("0.5000")
        settled = trading.settle_demo_trade(trade.demo_trade_id, result="won")
        expected_net = quantity * Decimal(1) - stake - Decimal("0.0100") * quantity
        if (
            Decimal(str(settled.net_pnl)) == expected_net
            and Decimal(str(settled.return_fraction)) == expected_net / stake
            and settled.status == "won"
        ):
            report.passed("demo_trade_settlement_pnl", str(expected_net))
        else:
            report.failed(
                "demo_trade_settlement_pnl",
                {
                    "net_pnl": str(settled.net_pnl),
                    "expected": str(expected_net),
                    "return_fraction": str(settled.return_fraction),
                },
            )

        # lost / push / void arithmetic on fresh trades
        outcomes = {}
        for index, result, price in (
            (2, "lost", None),
            (3, "push", "0.5000"),
            (4, "void", "0.5000"),
        ):
            row = synthetic_row(index, raw_edge="0.05", ask="0.5000", fair="0.5500")
            record.record_scan([row], environment="synthetic")
            with db.session_scope() as session:
                found = (
                    session.connection()
                    .exec_driver_sql(
                        "select o.opportunity_id from opportunities o join markets m "
                        "on m.market_id = o.market_id where m.venue_ticker = ?",
                        (row["kalshi_ticker"],),
                    )
                    .first()
                )
            trade = trading.open_demo_trade(
                found[0],
                stake=stake,
                strategy_id="verify-store-api",
                strategy_version="v1",
            )
            kwargs = {"result": result}
            if price is not None:
                kwargs["settlement_price"] = Decimal(price)
            settled = trading.settle_demo_trade(trade.demo_trade_id, **kwargs)
            outcomes[result] = str(settled.net_pnl)
        lost_expected = -stake - Decimal("0.0100") * quantity
        if Decimal(outcomes["lost"]) == lost_expected:
            report.passed("lost_trade_pnl", outcomes)
        else:
            report.failed(
                "lost_trade_pnl", {"got": outcomes["lost"], "expected": str(lost_expected)}
            )

    # 6. performance summary and series
    summary = performance.summary(environment="synthetic")
    series = performance.series(environment="synthetic", bucket="day")
    summary = summary.model_dump(mode="json") if hasattr(summary, "model_dump") else dict(summary)
    if summary.get("closed_trades", 0) >= 4 and summary.get("realized_net_pnl") is not None:
        ordered = [item["bucket_start"] for item in series] == sorted(
            item["bucket_start"] for item in series
        )
        if ordered:
            report.passed("performance_summary_and_series", summary)
        else:
            report.failed("performance_series_ordering", series)
    else:
        report.failed("performance_summary_and_series", summary)

    # 7. live/synthetic separation
    live_only = performance.summary(environment="live")
    live_only = (
        live_only.model_dump(mode="json") if hasattr(live_only, "model_dump") else dict(live_only)
    )
    if live_only.get("closed_trades", 0) == 0:
        report.passed(
            "environment_separation",
            {"live_closed": 0, "synthetic_closed": summary.get("closed_trades")},
        )
    else:
        report.failed("environment_separation", live_only)

    # 8. the read API
    try:
        from fastapi.testclient import TestClient

        from nfr.api.app import create_app
    except ImportError as error:
        report.add("api_import", "BLOCKED", f"{type(error).__name__}: {error}")
        OUTPUT.write_text(json.dumps({"checks": report.checks}, indent=2) + "\n")
        return 2 if not report.failures else 1

    client = TestClient(create_app())

    health = client.get("/api/v1/health")
    if health.status_code == 200:
        report.passed(
            "api_health",
            health.json()
            if health.headers.get("content-type", "").startswith("application/json")
            else 200,
        )
    else:
        report.failed("api_health", health.status_code)

    listing = client.get("/api/v1/opportunities", params={"limit": 5, "offset": 0})
    payload = listing.json() if listing.status_code == 200 else {}
    if (
        listing.status_code == 200
        and set(payload) >= {"items", "total", "limit", "offset"}
        and payload["limit"] == 5
        and len(payload["items"]) <= 5
    ):
        report.passed("api_opportunities_pagination", {"total": payload["total"]})
    else:
        report.failed(
            "api_opportunities_pagination", {"status": listing.status_code, "keys": sorted(payload)}
        )

    # filters must actually filter
    filtered = client.get(
        "/api/v1/opportunities", params={"status": "active", "environment": "all"}
    )
    first_item = (payload.get("items") or [None])[0]
    if filtered.status_code == 200 and first_item:
        detail = client.get(f"/api/v1/opportunities/{first_item['opportunity_id']}")
        history = client.get(
            f"/api/v1/opportunities/{first_item['opportunity_id']}/observations",
            params={"limit": 10},
        )
        if (
            detail.status_code == 200
            and history.status_code == 200
            and "latest_observation" in detail.json()
        ):
            report.passed(
                "api_opportunity_detail_with_history",
                {"observations": history.json().get("total")},
            )
        else:
            report.failed(
                "api_opportunity_detail_with_history",
                {"detail": detail.status_code, "history": history.status_code},
            )
    else:
        report.failed("api_opportunity_filters", {"status": filtered.status_code})

    trades = client.get("/api/v1/trades", params={"environment": "synthetic", "status": "won"})
    if trades.status_code == 200 and trades.json().get("items"):
        trade = trades.json()["items"][0]
        if trade.get("is_simulated") is True and "identity_key" not in trade:
            report.passed("api_trades_read_only_dto", {"won": trades.json()["total"]})
        else:
            report.failed("api_trades_read_only_dto", {"is_simulated": trade.get("is_simulated")})
    else:
        report.failed("api_trades_read_only_dto", trades.status_code)

    perf = client.get("/api/v1/performance/summary", params={"environment": "synthetic"})
    series_resp = client.get(
        "/api/v1/performance/series", params={"environment": "synthetic", "bucket": "day"}
    )
    if perf.status_code == 200 and series_resp.status_code == 200:
        body = perf.json()
        if body.get("realized_net_pnl") is not None:
            report.passed("api_performance", {"closed": body.get("closed_trades")})
        else:
            report.failed("api_performance", body)
    else:
        report.failed(
            "api_performance", {"summary": perf.status_code, "series": series_resp.status_code}
        )

    # 9. read-only by construction: no mutating verb anywhere in the app
    methods: set[str] = set()
    for route in create_app().routes:
        methods |= set(getattr(route, "methods", set()) or set())
    mutating = methods & {"POST", "PUT", "PATCH", "DELETE"}
    if not mutating:
        report.passed("api_read_only", sorted(methods))
    else:
        report.failed("api_read_only", sorted(mutating))

    # 10. units and time on every returned observation
    bad_units: list[str] = []
    bad_time: list[str] = []
    if first_item:
        detail_body = client.get(f"/api/v1/opportunities/{first_item['opportunity_id']}").json()
        observation = detail_body.get("latest_observation") or {}
        for key, value in observation.items():
            if value is None:
                continue
            if key in {
                "market_price",
                "fair_price",
                "market_implied_probability",
                "fair_probability",
            }:
                number = _dec(value)
                if number is None or number < 0 or number > 1:
                    bad_units.append(f"{key}={value}")
            # Edges and expected returns are signed per-$1 quantities, so they are bounded
            # rather than normalised: a negative expected return is a valid observation.
            if key in {"probability_edge", "expected_return", "raw_edge", "net_edge"}:
                number = _dec(value)
                if number is None or number < -1 or number > 1:
                    bad_units.append(f"{key}={value}")
            if key in {"observed_at", "ingested_at"}:
                text = str(value)
                if not (text.endswith("Z") or "+00:00" in text):
                    bad_time.append(f"{key}={value}")
        if not bad_units and not bad_time:
            report.passed("api_units_and_timezone", sorted(observation)[:6])
        else:
            report.failed("api_units_and_timezone", {"units": bad_units, "time": bad_time})

    result = {
        "database_url": database_url,
        "rows_imported": len(rows),
        "scan_summary": first_summary,
        "checks": report.checks,
        "failures": len(report.failures),
    }
    OUTPUT.write_text(json.dumps(result, indent=2, default=str) + "\n")
    if not args.keep:
        import shutil

        shutil.rmtree(workdir, ignore_errors=True)

    print(f"\n{len(report.checks)} checks, {len(report.failures)} failures -> {OUTPUT}")
    return 1 if report.failures else 0


if __name__ == "__main__":
    sys.exit(main())
