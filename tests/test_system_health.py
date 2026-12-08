"""System health judges the whole machine, not just the research tables.

The 2026-11-19 incident is the reference case: disk full, rsyslogd and journald at 100% CPU
logging each other's errors, and every research signal only saying "runner stale".
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nfr.api import system
from nfr.api.app import create_app
from nfr.persistence import db

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
GB = 10**9


def iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


def host_snapshot(**overrides) -> dict:
    snap = {
        "schema": 1,
        "collected_at": iso(NOW - timedelta(seconds=30)),
        "cpu": {"count": 1, "busy_percent": 14.0, "load_1": 0.3},
        "top_processes": [
            {
                "pid": 10,
                "name": "python",
                "cpu_percent": 9.0,
                "container": "sillysportsdash-runner-1",
            }
        ],
        "memory": {"total_bytes": 2 * GB, "available_bytes": 1 * GB},
        "disk": {"total_bytes": 48 * GB, "free_bytes": 30 * GB, "used_bytes": 18 * GB},
        "services": {"docker": "active", "nginx": "active", "cron": "active"},
        "containers": [
            {"service": "api", "name": "api-1", "running": True, "restart_count": 0},
            {"service": "runner", "name": "runner-1", "running": True, "restart_count": 0},
            {
                "service": "executor",
                "name": "executor-1",
                "running": True,
                "restart_count": 0,
                # Expected: the executor is the trade key's only holder (docs/LIVE_TRADING.md).
                "credentials": {"KALSHI_TRADE_KEY_ID": True, "KALSHI_API_KEY_ID": False},
                "secrets_mounted": True,
            },
        ],
        "logs": {"lines": 150, "error_lines": 0},
        "tls": [{"domain": "example", "expires_at": iso(NOW + timedelta(days=60))}],
        "time_synchronized": True,
        "storage": {
            "research_db_bytes": 7 * GB,
            "research_db_wal_bytes": 50_000_000,
            "backups_bytes": 3 * GB,
            "backups": [{"kind": "research-pre", "count": 3, "newest": "research-pre-x.db.gz"}],
        },
        "jobs": {
            "rotation": {"finished_at": iso(NOW - timedelta(minutes=40)), "exit_code": 0},
            "disk_guard": {"checked_at": iso(NOW - timedelta(minutes=3)), "paused_by_guard": False},
        },
        "errors": [],
    }
    snap.update(overrides)
    return snap


def write_host(data: Path, snap: dict, history: list[dict] | None = None) -> None:
    (data / "ops").mkdir(parents=True, exist_ok=True)
    (data / "ops" / "host.json").write_text(json.dumps(snap))
    if history is not None:
        (data / "ops" / "host_history.jsonl").write_text(
            "".join(json.dumps(point) + "\n" for point in history)
        )


def history(hours: int, cpu: float, free_start: int, free_end: int) -> list[dict]:
    points = []
    steps = hours * 60
    for i in range(steps + 1):
        points.append(
            {
                "at": iso(NOW - timedelta(minutes=steps - i)),
                "cpu": cpu,
                "mem_available": GB,
                "mem_total": 2 * GB,
                "disk_free": round(free_start + (free_end - free_start) * i / steps),
                "db": 7 * GB,
                "log_lines": 150,
            }
        )
    return points


RUNNER = {
    "status": "waiting_interval",
    "stale": False,
    "heartbeat_age_seconds": 5,
    "consecutive_failures": 0,
    "cycles_completed": 100,
    "cycles_failed": 0,
    "budget": {
        "limits": {"owls": 2160, "kalshi_rest": 7200},
        "spent": {"owls": 500, "kalshi_rest": 700},
    },
}
HEALTH = {"database": "ok", "last_ingest_at": {"owls_insight": iso(NOW - timedelta(seconds=40))}}


def build(data: Path, health=HEALTH, runner=RUNNER):
    return system.system_health(data, health, runner, {"reports": []}, now=NOW)


def by_id(result) -> dict:
    return {check.id: check for check in result.checks}


def test_a_healthy_server_reports_ok_infrastructure(tmp_path):
    write_host(tmp_path, host_snapshot(), history(24, 14.0, 31 * GB, 30 * GB))
    checks = by_id(build(tmp_path))

    for check_id in (
        "host_agent",
        "cpu",
        "system_processes",
        "memory",
        "system_log",
        "services",
        "containers",
        "tls",
        "clock",
        "disk",
        "rotation",
        "disk_guard",
        "backups",
    ):
        assert checks[check_id].status == "ok", (check_id, checks[check_id])
    assert "full in ~30 days" in checks["disk"].summary


def test_the_november_incident_is_critical_and_names_the_cause(tmp_path):
    snap = host_snapshot(
        cpu={"count": 1, "busy_percent": 100.0},
        top_processes=[
            {"pid": 1, "name": "rsyslogd", "cpu_percent": 52.0, "container": None},
            {"pid": 2, "name": "systemd-journal", "cpu_percent": 44.0, "container": None},
        ],
        disk={"total_bytes": 48 * GB, "free_bytes": 200_000_000},
        logs={"lines": 300_000, "error_lines": 299_000, "last_error": "No space left on device"},
    )
    write_host(tmp_path, snap, history(24, 100.0, 3 * GB, 200_000_000))
    result = build(tmp_path)
    checks = by_id(result)

    assert result.status == "critical"
    assert checks["cpu"].status == "critical" and "rsyslogd" in checks["cpu"].detail
    assert checks["system_processes"].status == "warn"
    assert "rsyslogd at 52.0%" in checks["system_processes"].summary
    assert checks["disk"].status == "critical"
    assert checks["system_log"].status == "critical"
    assert system.infra_degraded_reasons(tmp_path) == ["server disk nearly full (0.2 GB free)"]


def test_without_a_host_snapshot_the_server_is_unknown_never_ok(tmp_path):
    result = build(tmp_path)
    checks = by_id(result)

    assert checks["host_agent"].status == "unknown"
    assert checks["disk"].status == "unknown"
    assert result.status != "ok"
    assert system.infra_degraded_reasons(tmp_path) == []


def test_a_stale_snapshot_and_stopped_jobs_are_flagged(tmp_path):
    snap = host_snapshot(
        collected_at=iso(NOW - timedelta(minutes=20)),
        containers=[{"service": "api", "running": True, "restart_count": 0}],
        services={"docker": "active", "nginx": "failed"},
        jobs={
            "rotation": {"finished_at": iso(NOW - timedelta(hours=5)), "exit_code": 1},
            "disk_guard": {"checked_at": iso(NOW - timedelta(minutes=2)), "paused_by_guard": True},
        },
    )
    write_host(tmp_path, snap)
    checks = by_id(build(tmp_path))

    assert checks["host_agent"].status == "critical"
    assert (
        checks["containers"].status == "critical"
        and "runner: missing" in checks["containers"].summary
    )
    assert checks["services"].status == "critical" and "nginx" in checks["services"].summary
    assert checks["rotation"].status == "warn"
    assert checks["disk_guard"].status == "critical"
    assert "paused by the disk guard" in " ".join(system.infra_degraded_reasons(tmp_path))


def test_pipeline_and_budget_checks(tmp_path):
    write_host(tmp_path, host_snapshot())
    (tmp_path / "derived").mkdir()
    (tmp_path / "derived" / "board_census.json").write_text(
        json.dumps(
            {
                "provider_rate_limits": {"NFL": {"x-ratelimit-remaining-month": "8000"}},
                "owls_quota_guard": {"throttled": True},
                "errors": ["owls NFL: 500"],
            }
        )
    )
    runner = RUNNER | {"stale": True, "status": "running"}
    health = {"database": "ok", "last_ingest_at": {"owls_insight": iso(NOW - timedelta(hours=2))}}
    checks = by_id(build(tmp_path, health=health, runner=runner))

    assert checks["runner"].status == "critical"
    assert checks["ingest_owls_insight"].status == "critical"
    assert (
        checks["owls_monthly"].status == "critical"
        and "throttled" in checks["owls_monthly"].summary
    )
    assert checks["provider_errors"].status == "warn"
    assert checks["budget_owls"].status == "ok"
    assert checks["prophetx_reader"].status == "unknown"  # no snapshot written yet


def test_prophetx_reader_check_and_live_parity(tmp_path):
    write_host(tmp_path, host_snapshot())
    derived = tmp_path / "derived"
    derived.mkdir()
    snap = {
        "fetched_at": iso(NOW - timedelta(seconds=40)),
        "errors": [],
        "requests": 1234,
        "leagues": {"NBA": [{}, {}], "NHL": [{}]},
    }
    (derived / "prophetx_snapshot.json").write_text(json.dumps(snap))
    audit = {
        "generated_at": iso(NOW - timedelta(hours=1)),
        "problems": {},
        "settled_trades": {"settled": 4, "problems": []},
        "live": {"checked": 9, "problems": {"MISSING": {"count": 1, "examples": []}}},
    }
    (derived / "mapping_audit.json").write_text(json.dumps(audit))
    checks = by_id(build(tmp_path))
    px = checks["prophetx_reader"]
    assert px.status == "ok" and "3 events" in px.summary and "1,234 requests" in px.summary
    assert checks["mapping_audit"].status == "ok"
    assert (
        checks["live_parity"].status == "warn"
        and "1 signals never" in checks["live_parity"].summary
    )

    snap["fetched_at"] = iso(NOW - timedelta(hours=1))
    (derived / "prophetx_snapshot.json").write_text(json.dumps(snap))
    audit["live"]["problems"] = {"RESULT": {"count": 1, "examples": []}}
    (derived / "mapping_audit.json").write_text(json.dumps(audit))
    checks = by_id(build(tmp_path))
    assert checks["prophetx_reader"].status == "warn"
    assert checks["live_parity"].status == "critical"


def test_disk_forecast_and_series():
    points = history(12, 20.0, 20 * GB, 19 * GB)
    forecast = system.disk_forecast(points, 19 * GB)
    assert forecast["bytes_per_day"] == pytest.approx(2 * GB, rel=0.01)
    assert forecast["days_until_full"] == pytest.approx(9.5, abs=0.1)
    series = system.downsample(points)
    assert len(series) in (72, 73)
    # A short window (a burst of deploy backups) reports neither a rate nor a days-to-full.
    burst = system.disk_forecast(history(2, 20.0, 33 * GB, 31 * GB), 31 * GB)
    assert burst["bytes_per_day"] is None and burst["days_until_full"] is None
    assert series[-1].cpu_percent == 20.0 and series[-1].memory_available_percent == 50.0
    assert system.disk_forecast(points[:10], None)["days_until_full"] is None


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'api.db'}")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    db.init_db()
    with TestClient(create_app()) as test_client:
        yield test_client


def test_endpoint_answers_and_health_reports_infra_faults(client, tmp_path):
    body = client.get("/api/v1/system/health").json()
    assert body["status"] in ("unknown", "warn", "critical")
    assert {check["group"] for check in body["checks"]} >= {
        "Server",
        "Storage",
        "Data pipeline",
        "Request budget",
        "API",
    }

    snap = host_snapshot(disk={"total_bytes": 48 * GB, "free_bytes": GB})
    write_host(tmp_path / "data", snap)
    health = client.get("/api/v1/health").json()
    assert health["status"] == "degraded"
    assert "server disk nearly full (1.0 GB free)" in health["degraded_reasons"]


def test_mapping_audit_mismatches_are_critical_and_staleness_warns(tmp_path):
    write_host(tmp_path, host_snapshot())
    (tmp_path / "derived").mkdir(exist_ok=True)
    audit = tmp_path / "derived" / "mapping_audit.json"
    audit.write_text(
        json.dumps(
            {
                "generated_at": iso(NOW - timedelta(hours=2)),
                "contract_sides": 646,
                "problems": {},
                "settled_trades": {"settled": 142, "problems": []},
            }
        )
    )
    assert by_id(build(tmp_path))["mapping_audit"].status == "ok"
    audit.write_text(
        json.dumps(
            {
                "generated_at": iso(NOW - timedelta(hours=2)),
                "problems": {"PROP": {"count": 1, "examples": []}},
                "settled_trades": {"settled": 1, "problems": []},
            }
        )
    )
    assert by_id(build(tmp_path))["mapping_audit"].status == "critical"
    audit.write_text(json.dumps({"generated_at": iso(NOW - timedelta(hours=48)), "problems": {}}))
    assert by_id(build(tmp_path))["mapping_audit"].status == "warn"
    safety = by_id(build(tmp_path))
    assert safety["execution_mode"].status == "ok"
    assert safety["venue_credentials"].status == "ok"


# -- Owls feed by league (2026-12-01: Pinnacle realtime froze for every sport while every
# request still returned 200, so no existing check named the problem) ----------------------


def owls_entry(checked: datetime, provider: datetime | None, usable: bool, events: int = 0):
    return {
        "checked_at": iso(checked),
        "usable": usable,
        "available": usable,
        "events": events,
        "provider_timestamp": iso(provider) if provider else None,
        "feed_state": "live" if usable else "unknown",
        "stale": not usable,
        "error": None,
    }


def write_owls_feed(tmp_path: Path, leagues: dict) -> None:
    (tmp_path / "derived").mkdir(exist_ok=True)
    (tmp_path / "derived" / "owls_feed.json").write_text(
        json.dumps({"schema": 1, "leagues": leagues})
    )


def test_owls_feed_all_frozen_is_critical_and_names_leagues():
    frozen = NOW - timedelta(minutes=25)
    state = {
        "leagues": {
            "NBA": owls_entry(NOW - timedelta(minutes=1), frozen, False),
            "NHL": owls_entry(NOW - timedelta(minutes=1), frozen, False),
            "EPL": owls_entry(NOW - timedelta(minutes=2), NOW - timedelta(hours=11), False),
            # Current timestamp, no events: no games, not an outage.
            "NCAAB": owls_entry(NOW - timedelta(minutes=1), NOW - timedelta(minutes=1), False),
            # Never any data: off-season.
            "MLB": owls_entry(NOW - timedelta(minutes=3), None, False),
        }
    }
    result = system.owls_feed_status(state, NOW)

    assert result["status"] == "critical"
    assert "NBA, NHL since 11:35 UTC" in result["summary"]
    assert "EPL since 01:00 UTC" in result["summary"]
    assert "NCAAB" not in result["summary"] and "MLB" not in result["summary"]
    assert "No games: NCAAB" in result["detail"]
    assert "Off-season or unlisted: MLB" in result["detail"]
    assert result["leagues"]["NBA"]["state"] == "down"


def test_owls_feed_partial_outage_warns_even_when_other_leagues_flow():
    state = {
        "leagues": {
            "NBA": owls_entry(NOW, NOW - timedelta(seconds=4), True, events=8),
            "EPL": owls_entry(NOW, NOW - timedelta(hours=11), False),
        }
    }
    result = system.owls_feed_status(state, NOW)
    assert result["status"] == "warn"
    assert result["summary"].startswith("Pinnacle feed unavailable: EPL")
    assert "Live: NBA" in result["detail"]


def test_owls_feed_healthy_dormant_unchecked_and_missing():
    state = {
        "leagues": {
            "NBA": owls_entry(NOW, NOW - timedelta(seconds=4), True, events=8),
            "MLB": owls_entry(NOW, NOW - timedelta(days=20), False),
            "UCL": owls_entry(NOW - timedelta(hours=5), NOW - timedelta(hours=6), False),
        }
    }
    result = system.owls_feed_status(state, NOW)
    assert result["status"] == "ok" and result["summary"] == "Live for 1 league"
    assert result["leagues"]["MLB"]["state"] == "dormant"
    assert result["leagues"]["UCL"]["state"] == "not_checked"
    assert system.owls_feed_status(None, NOW)["status"] == "unknown"
    errored = {"leagues": {"NFL": {**owls_entry(NOW, None, False), "error": "Owls request failed"}}}
    assert system.owls_feed_status(errored, NOW)["status"] == "critical"


def test_kalshi_quiet_while_waiting_on_owls_is_not_a_warning(tmp_path):
    import os
    import time

    write_host(tmp_path, host_snapshot())
    raw = tmp_path / "raw"
    raw.mkdir()
    for name in ("kalshi_rest", "owls_insight"):
        (raw / f"{name}.jsonl").write_text("{}\n")
    old = time.time() - 1800
    os.utime(raw / "kalshi_rest.jsonl", (old, old))
    (tmp_path / "derived").mkdir()
    census = tmp_path / "derived" / "board_census.json"
    census.write_text(json.dumps({"adaptive_series": [{"series": []}]}))
    write_owls_feed(tmp_path, {"NBA": owls_entry(NOW, NOW - timedelta(minutes=20), False)})
    checks = by_id(build(tmp_path))
    assert checks["provider_kalshi_rest"].status == "ok"
    assert checks["provider_kalshi_rest"].summary.startswith("Waiting: no Owls games")
    assert checks["provider_owls_insight"].label == "Owls reachable"
    assert "owls_feed" in checks

    census.write_text(json.dumps({"adaptive_series": [{"series": ["KXNBAGAME"]}]}))
    checks = by_id(build(tmp_path))
    assert checks["provider_kalshi_rest"].status == "warn"


@pytest.mark.parametrize(
    ("service", "credentials", "mounted", "expected"),
    [
        ("executor", {"KALSHI_TRADE_KEY_ID": True}, True, None),
        ("executor", {"KALSHI_API_KEY_ID": True}, True, "executor:KALSHI_API_KEY_ID"),
        ("executor", {"ODDS_API_KEY": True}, False, "executor:ODDS_API_KEY"),
        ("runner", {"KALSHI_TRADE_KEY_ID": True}, False, "runner:KALSHI_TRADE_KEY_ID"),
        ("api", {"KALSHI_TRADE_KEY_ID": True}, False, "api:KALSHI_TRADE_KEY_ID"),
        ("api", {}, True, "api:secrets mounted"),
        ("runner", {}, True, "runner:secrets mounted"),
    ],
)
def test_the_trade_key_is_allowed_only_in_the_executor(
    tmp_path, service, credentials, mounted, expected
):
    host = host_snapshot()
    host["containers"] = [
        {"service": name, "name": f"{name}-1", "running": True, "restart_count": 0}
        for name in ("api", "runner", "executor")
    ]
    row = next(r for r in host["containers"] if r["service"] == service)
    row["credentials"], row["secrets_mounted"] = credentials, mounted
    write_host(tmp_path, host)
    check = by_id(build(tmp_path))["venue_credentials"]
    if expected is None:
        assert check.status == "ok", check
    else:
        assert check.status == "critical" and expected in check.summary, check


# -- deploys ----------------------------------------------------------------------------------


def write_deploy(data: Path, current: dict | None, log: list[dict] | None = None) -> None:
    (data / "ops").mkdir(parents=True, exist_ok=True)
    if current is not None:
        (data / "ops" / "deploy.json").write_text(json.dumps(current))
    if log is not None:
        (data / "ops" / "deploys.jsonl").write_text("".join(json.dumps(r) + "\n" for r in log))


def deploying_host() -> dict:
    """2026-12-03 04:52Z: deploy.sh stopped runner+executor and is gzipping the DB copy."""

    containers = host_snapshot()["containers"]
    for row in containers:
        if row["service"] in ("runner", "executor"):
            row.update(running=False, state="exited", exit_code=137)
    return host_snapshot(
        containers=containers,
        top_processes=[{"pid": 1, "name": "gzip", "cpu_percent": 56.8, "container": None}],
        disk={"total_bytes": 51 * GB, "free_bytes": 17 * GB, "used_bytes": 34 * GB},
    )


def deploy_history() -> list[dict]:
    """24 h at 2.4 GB/day, then the plain 9.4 GB backup copy for the last 5 minutes."""

    points = history(24, 15.0, 29 * GB, int(26.6 * GB))
    for point in points[-5:]:
        point["disk_free"] -= int(9.4 * GB)
    return points


STOPPED_RUNNER = {
    **RUNNER,
    "status": "waiting_interval",
    "stale": True,
    "heartbeat_age_seconds": 700,
}
STALE_INGEST = {
    "database": "ok",
    "last_ingest_at": {"owls_insight": iso(NOW - timedelta(minutes=12))},
}


def test_without_a_deploy_marker_the_same_symptoms_are_faults(tmp_path):
    data = tmp_path / "data"
    write_host(data, deploying_host(), deploy_history())
    checks = by_id(build(data, health=STALE_INGEST, runner=STOPPED_RUNNER))
    assert checks["containers"].status == "critical"
    assert checks["system_processes"].status == "warn"
    assert checks["runner"].status == "critical"
    assert checks["disk"].status == "critical"  # the dip read as "full in ~1 day"


def test_a_running_deploy_pauses_the_checks_it_affects_on_purpose(tmp_path):
    data = tmp_path / "data"
    write_host(data, deploying_host(), deploy_history())
    started = NOW - timedelta(minutes=5)
    write_deploy(
        data,
        {
            "state": "running",
            "commit": "c006e89",
            "services": "api runner executor",
            "started_at": iso(started),
            "finished_at": None,
        },
    )
    result = build(data, health=STALE_INGEST, runner=STOPPED_RUNNER)
    checks = by_id(result)
    assert checks["deploy"].status == "ok"
    assert checks["deploy"].summary == "Deploying c006e89 · started 5 min ago"
    for check_id in ("containers", "system_processes", "runner", "ingest_owls_insight"):
        assert checks[check_id].status == "ok", check_id
        assert checks[check_id].summary.startswith("Paused for deploy · ")
    # The forecast ignores the backup's dip and counts days from the free space before it.
    assert result.disk_forecast["bytes_per_day"] == pytest.approx(2.4 * GB, rel=0.05)
    assert result.disk_forecast["days_until_full"] == pytest.approx(26.6 / 2.4, abs=0.3)
    # ~11 days left: not a warning (owner: warn at 7 days or less), and never "~1 day"
    assert checks["disk"].status == "ok"
    assert result.deploy["active"] is True


def test_finished_deploys_leave_the_forecast_and_unpause_after_settling(tmp_path):
    data = tmp_path / "data"
    points = history(24, 15.0, 29 * GB, int(26.6 * GB))
    # A deploy 6 h ago: 5 minutes of plain-copy dip, then back to the trend.
    for point in points[-365:-360]:
        point["disk_free"] -= int(9.4 * GB)
    write_host(data, host_snapshot(), points)
    finished = NOW - timedelta(hours=6)
    row = {
        "state": "finished",
        "commit": "abc1234",
        "services": "api runner executor",
        "started_at": iso(finished - timedelta(minutes=8)),
        "finished_at": iso(finished),
    }
    write_deploy(data, row, [row])
    result = build(data)
    checks = by_id(result)
    assert checks["deploy"].status == "ok"
    assert checks["deploy"].summary == "Last deploy abc1234 finished 6 h 0 min ago"
    assert result.disk_forecast["bytes_per_day"] == pytest.approx(2.4 * GB, rel=0.05)

    # Within the settle window a just-finished deploy still pauses a stale runner.
    just = {**row, "finished_at": iso(NOW - timedelta(minutes=1))}
    write_deploy(data, just)
    assert by_id(build(data, runner=STOPPED_RUNNER))["runner"].status == "ok"
    later = {**row, "finished_at": iso(NOW - timedelta(minutes=10))}
    write_deploy(data, later)
    assert by_id(build(data, runner=STOPPED_RUNNER))["runner"].status == "critical"


def test_stale_and_failed_deploys_warn_and_pause_nothing(tmp_path):
    data = tmp_path / "data"
    write_host(data, deploying_host())
    write_deploy(
        data,
        {
            "state": "running",
            "commit": "dead123",
            "services": "api runner executor",
            "started_at": iso(NOW - timedelta(hours=2)),
            "finished_at": None,
        },
    )
    checks = by_id(build(data, runner=STOPPED_RUNNER))
    assert checks["deploy"].status == "warn"
    assert "never finished" in checks["deploy"].summary
    assert checks["containers"].status == "critical"

    write_deploy(
        data,
        {
            "state": "failed",
            "commit": "bad4567",
            "services": "api runner executor",
            "started_at": iso(NOW - timedelta(minutes=30)),
            "finished_at": iso(NOW - timedelta(minutes=20)),
        },
    )
    checks = by_id(build(data, runner=STOPPED_RUNNER))
    assert checks["deploy"].status == "warn"
    assert checks["deploy"].summary == "Last deploy (bad4567) failed at 11:40 UTC"
    assert checks["containers"].status == "critical"


def test_no_deploy_record_is_ok():
    assert system.deploy_state(Path("/nonexistent"), NOW)["active"] is False


@pytest.mark.parametrize(
    ("days", "status"),
    [
        (30.0, "ok"),
        (11.0, "ok"),
        (7.6, "ok"),
        (7.4, "warn"),
        (7.0, "warn"),
        (5.5, "warn"),
        (4.9, "critical"),
    ],
)
def test_disk_warns_at_seven_days_or_less(tmp_path, days, status):
    c = system._Checks()
    host = {"disk": {"free_bytes": 60 * GB, "total_bytes": 80 * GB}}
    forecast = {"days_until_full": days, "bytes_per_day": 2 * GB, "window_hours": 24}
    system._storage_checks(c, host, forecast, tmp_path, NOW)
    disk = next(item for item in c.items if item.id == "disk")
    assert disk.status == status


def test_owls_allowance_is_judged_by_pace_not_percentage():
    """2026-12-07: 98% with 7 min left was a warning every window though it was on schedule."""
    window = 6 * 3600

    def status(used, minutes_left, limit=2220):
        reset = iso(NOW + timedelta(minutes=minutes_left))
        return system._budget_pace(used, limit, reset, window, NOW)

    assert status(2176, 7) == ("ok", "On pace to last the window")  # 98%, on schedule
    # Too early to judge pace: 96 reads 15 min in (just after a restart) is not a warning.
    assert status(96, 345) == ("ok", None)
    assert status(1500, 180)[0] == "warn"  # 68% at half time: dry ~1 h early
    assert "about 90 min before" in status(1480, 180)[1]  # 740 left at 8.2 a min: 90 min
    assert status(2220, 1)[0] == "warn"  # ran dry in the last minute: a short pause
    assert status(2220, 120) == (
        "critical",
        "Used up 120 min before the reset: scanning waits for it",
    )
    # Without the window's timing, the old thresholds.
    assert system._budget_pace(2000, 2160, None, window, NOW) == ("warn", None)
    assert system._budget_pace(2160, 2160, None, None, NOW) == ("critical", None)


def test_runner_owls_ceiling_leaves_room_for_extra_cycles():
    from nfr.runner import AUTHORIZED_LIMITS

    per_cycle, cycles = 6, 6 * 60  # --owls-limit 6, one-minute cycles in a 6 h window
    assert AUTHORIZED_LIMITS["owls"] >= per_cycle * (cycles + 10)
    # Never more than the 300k monthly plan over a 31-day month of four windows a day.
    assert AUTHORIZED_LIMITS["owls"] * 4 * 31 < 300_000


def test_a_memory_kill_is_tracked_for_a_day_without_marking_the_container_broken(tmp_path):
    """2026-12-08: a daily job run inside the runner container was killed for memory; Docker's
    sticky OOMKilled flag then showed "runner: killed for memory" while the runner was fine."""

    def snap(hours_ago):
        at = iso(NOW - timedelta(hours=hours_ago))
        return host_snapshot(
            containers=[
                {"service": "api", "name": "api-1", "running": True, "restart_count": 0},
                {
                    "service": "runner",
                    "name": "runner-1",
                    "running": True,
                    "restart_count": 0,
                    "oom_killed": True,
                },
                {"service": "executor", "name": "executor-1", "running": True, "restart_count": 0},
            ],
            memory_kills={
                "events": [
                    {
                        "at": at,
                        "pid": 7,
                        "process": "python",
                        "rss_mb": 765,
                        "container": "runner-1",
                    }
                ],
                "recorded": 1,
            },
        )

    write_host(tmp_path, snap(2))
    checks = by_id(build(tmp_path))
    assert checks["containers"].status != "critical"
    kills = checks["memory_kills"]
    assert kills.status == "warn" and "python (765 MB) in runner-1" in kills.summary
    assert "1 in the last 30 days" in kills.detail

    write_host(tmp_path, snap(30))
    kills = by_id(build(tmp_path))["memory_kills"]
    assert kills.status == "ok" and kills.summary.startswith("None in the last 24 h · 1 in the")


def test_an_older_agent_still_reports_dockers_flag(tmp_path):
    snap = host_snapshot()
    snap["containers"][1]["oom_killed"] = True
    write_host(tmp_path, snap)
    checks = by_id(build(tmp_path))
    assert "killed for memory" in checks["containers"].summary
    assert "memory_kills" not in checks


def test_a_mapping_audit_stopped_by_its_memory_cap_warns(tmp_path):
    write_host(tmp_path, host_snapshot())
    derived = tmp_path / "derived"
    derived.mkdir(exist_ok=True)
    report = {"generated_at": iso(NOW - timedelta(hours=20)), "contract_sides": 5, "problems": {}}
    (derived / "mapping_audit.json").write_text(json.dumps(report))
    failure = derived / "mapping_audit_failure.json"
    failure.write_text(
        json.dumps(
            {"at": iso(NOW - timedelta(hours=1)), "error": "stopped at its 600 MB memory cap"}
        )
    )
    check = by_id(build(tmp_path))["mapping_audit"]
    assert check.status == "warn" and "600 MB memory cap" in check.detail
    failure.write_text(json.dumps({"at": iso(NOW - timedelta(hours=30)), "error": "x"}))
    assert by_id(build(tmp_path))["mapping_audit"].status == "ok"  # an older failure: superseded
