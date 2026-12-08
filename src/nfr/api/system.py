"""End-to-end system health: the server, its storage, the data pipeline, the request budget
and the API itself, judged into one list of checks.

Additive to the v1 contract (``GET /api/v1/system/health``). It reads only small files —
the host agent's snapshot (``scripts/host_agent.py``, every minute from cron, because the API
container cannot see the machine), runner state, the last census report — plus the cached
health aggregates, so polling it never scans the research store.

Why: on 2026-11-19 the disk filled and rsyslogd/journald spent nine days at 100% CPU while
every research signal said only "runner stale". Each threshold below names the failure it
would have caught. A check is ``ok``, ``warn``, ``critical`` or ``unknown`` (no data: never
shown as healthy); the overall status is the worst of them.
"""

from __future__ import annotations

import json
import os
import statistics
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

CheckStatus = Literal["ok", "warn", "critical", "unknown"]
RANK = {"ok": 0, "unknown": 1, "warn": 2, "critical": 3}

# -- thresholds (each names what it would have caught) ---------------------------------------
HOST_SNAPSHOT_WARN_SECONDS = 180  # cron runs every minute
HOST_SNAPSHOT_CRITICAL_SECONDS = 600
CPU_WARN_PERCENT = 75  # 15-minute average; the app's steady state is ~15%
CPU_CRITICAL_PERCENT = 90  # 2026-11-19 -> 11-28: 100% for nine days
FOREIGN_PROCESS_WARN_PERCENT = 25  # a non-app process this busy (rsyslogd was ~50%)
MEMORY_WARN_PERCENT = 15  # available
MEMORY_CRITICAL_PERCENT = 5
DISK_WARN_BYTES = 8 * 10**9
DISK_CRITICAL_BYTES = 4 * 10**9  # disk_guard.sh pauses the runner at 3 GB
DISK_DAYS_WARN = 7  # owner 2026-12-03: warn at an estimated 7 days or less (was 14)
DISK_DAYS_CRITICAL = 5
LOG_LINES_WARN = 3_000  # per 5 minutes; normal is ~150
LOG_LINES_CRITICAL = 30_000  # the ENOSPC loop logged ~300,000
TLS_DAYS_WARN = 21  # certbot renews at 30 days left
TLS_DAYS_CRITICAL = 7
ROTATION_WARN_SECONDS = 2 * 3600  # hourly cron
GUARD_WARN_SECONDS = 15 * 60  # every 5 minutes
INGEST_CRITICAL_SECONDS = 600  # same as /health
PROVIDER_RAW_WARN_SECONDS = 300
CYCLE_WARN_SECONDS = 45  # the runner polls every 60 s
# Owls feed by league (research.board_census.OWLS_FEED). A reply whose provider timestamp
# is this far behind our receipt means Owls' Pinnacle feed for that league has frozen; a
# current timestamp with no events is just "no games". No timestamp at all, or one frozen
# longer than OWLS_DORMANT_SECONDS, is an off-season or unlisted league, shown but not judged.
OWLS_FEED_FROZEN_SECONDS = 300
OWLS_DORMANT_SECONDS = 72 * 3600
# A league not read for this long is skipped (the planner reads leagues with games first).
OWLS_FEED_CHECKED_SECONDS = 3 * 3600
WAL_WARN_BYTES = 2 * 10**9
OWLS_MONTHLY_RESERVE = 9_000  # research/board_census.py throttles Owls below this
HISTORY_HOURS = 24
FORECAST_MIN_HOURS = 12
SERIES_BUCKET_MINUTES = 10

HOST_FILE = "ops/host.json"
HISTORY_FILE = "ops/host_history.jsonl"
# Written by scripts/deploy.sh: the deploy in progress (or the last one) and a log of past ones.
DEPLOY_FILE = "ops/deploy.json"
DEPLOY_LOG_FILE = "ops/deploys.jsonl"
# A full deploy takes ~10 min (DB backup + gzip + rebuild). A "running" marker older than this
# means deploy.sh died without recording its end (e.g. the laptop lost the SSH session).
DEPLOY_MAX_SECONDS = 45 * 60
# After a deploy the API rebuilds reports and the runner needs a cycle or two to report fresh.
DEPLOY_SETTLE_SECONDS = 3 * 60
DEPLOY_FAILED_WARN_SECONDS = 24 * 3600
# What a deploy does on purpose: stops the runner and executor, gzips a full database copy
# (CPU and a temporary dip in free disk) and rebuilds images. While one runs, these checks
# report "paused for deploy" instead of a fault (2026-12-03: a routine deploy read as exited
# containers, a busy gzip and "disk full in ~1 day").
DEPLOY_EXPECTED_CHECKS = (
    "containers",
    "system_processes",
    "cpu",
    "runner",
    "cycle_time",
    "ingest",
    "owls_feed",
    "provider_errors",
)
DEPLOY_EXPECTED_PREFIXES = ("ingest_", "provider_")
APP_CONTAINERS = ("api", "runner", "executor")
# The one container allowed to hold the venue trade key and the secrets/live mount.
TRADE_KEY_CONTAINER = "executor"


class Check(BaseModel):
    id: str
    group: str
    label: str
    status: CheckStatus
    summary: str
    detail: str | None = None


class SeriesPoint(BaseModel):
    at: str
    cpu_percent: float | None = None
    iowait_percent: float | None = None
    memory_available_percent: float | None = None
    disk_free_bytes: int | None = None
    database_bytes: int | None = None
    log_lines: int | None = None


class SystemHealthDTO(BaseModel):
    status: CheckStatus
    generated_at: str
    counts: dict[str, int]
    checks: list[Check]
    host: dict[str, Any] | None = None
    host_snapshot_age_seconds: float | None = None
    series: list[SeriesPoint] = Field(default_factory=list)
    disk_forecast: dict[str, Any] = Field(default_factory=dict)
    pipeline: dict[str, Any] = Field(default_factory=dict)
    request_budget: dict[str, Any] = Field(default_factory=dict)
    api: dict[str, Any] = Field(default_factory=dict)
    deploy: dict[str, Any] = Field(default_factory=dict)


# -- small readers --------------------------------------------------------------------------


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _parse(moment: Any) -> datetime | None:
    if not isinstance(moment, str) or not moment:
        return None
    try:
        parsed = datetime.fromisoformat(moment)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _age(moment: Any, now: datetime) -> float | None:
    parsed = _parse(moment)
    return None if parsed is None else max(0.0, (now - parsed).total_seconds())


def _gb(value: float | None) -> str:
    return "—" if value is None else f"{value / 10**9:.1f} GB"


def _duration(seconds: float | None) -> str:
    if seconds is None:
        return "never"
    seconds = int(seconds)
    if seconds < 90:
        return f"{seconds} s"
    if seconds < 5400:
        return f"{seconds // 60} min"
    if seconds < 2 * 86400:
        return f"{seconds // 3600} h {seconds % 3600 // 60} min"
    return f"{seconds // 86400} days"


_history_lock = threading.Lock()
_history_cache: dict[str, tuple[float, list[dict]]] = {}


def load_history(data_dir: Path, now: datetime, hours: int = HISTORY_HOURS) -> list[dict]:
    """Host history points of the last ``hours``; re-parsed only when the file changes."""

    path = data_dir / HISTORY_FILE
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return []
    key = str(path)
    with _history_lock:
        cached = _history_cache.get(key)
        if cached is None or cached[0] != mtime:
            points = []
            try:
                with path.open() as handle:
                    for line in handle:
                        try:
                            points.append(json.loads(line))
                        except ValueError:
                            continue
            except OSError:
                points = []
            _history_cache[key] = (mtime, points)
            cached = _history_cache[key]
    since = now - timedelta(hours=hours)
    return [p for p in cached[1] if (_parse(p.get("at")) or since) > since]


def downsample(points: list[dict], minutes: int = SERIES_BUCKET_MINUTES) -> list[SeriesPoint]:
    buckets: dict[int, list[dict]] = {}
    for point in points:
        at = _parse(point.get("at"))
        if at is None:
            continue
        buckets.setdefault(int(at.timestamp()) // (minutes * 60), []).append(point)

    def mean(rows, key):
        values = [row[key] for row in rows if isinstance(row.get(key), (int, float))]
        return round(statistics.fmean(values), 1) if values else None

    def last(rows, key):
        values = [row[key] for row in rows if isinstance(row.get(key), (int, float))]
        return values[-1] if values else None

    series = []
    for bucket in sorted(buckets):
        rows = buckets[bucket]
        available = [
            100 * row["mem_available"] / row["mem_total"]
            for row in rows
            if row.get("mem_available") and row.get("mem_total")
        ]
        log_lines = last(rows, "log_lines")
        series.append(
            SeriesPoint(
                at=datetime.fromtimestamp(bucket * minutes * 60, UTC)
                .isoformat()
                .replace("+00:00", "Z"),
                cpu_percent=mean(rows, "cpu"),
                iowait_percent=mean(rows, "iowait"),
                memory_available_percent=round(statistics.fmean(available), 1)
                if available
                else None,
                disk_free_bytes=last(rows, "disk_free"),
                database_bytes=last(rows, "db"),
                log_lines=int(log_lines) if log_lines is not None else None,
            )
        )
    return series


def deploy_state(data_dir: Path, now: datetime) -> dict[str, Any]:
    """The deploy in progress, the last one, and the windows deploys occupied (scripts/deploy.sh)."""

    current = _read_json(data_dir / DEPLOY_FILE)
    current = current if isinstance(current, dict) else None
    windows: list[tuple[datetime, datetime]] = []
    try:
        lines = (data_dir / DEPLOY_LOG_FILE).read_text().splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        started, finished = _parse(row.get("started_at")), _parse(row.get("finished_at"))
        if started and finished:
            windows.append((started, finished + timedelta(seconds=DEPLOY_SETTLE_SECONDS)))

    active = stale = False
    started = _parse((current or {}).get("started_at"))
    if current and current.get("state") == "running" and started:
        if (now - started).total_seconds() <= DEPLOY_MAX_SECONDS:
            active = True
            windows.append((started, now))
        else:
            stale = True
            windows.append((started, started + timedelta(seconds=DEPLOY_MAX_SECONDS)))
    finished = _parse((current or {}).get("finished_at"))
    settling = bool(
        current
        and current.get("state") == "finished"
        and finished
        and (now - finished).total_seconds() <= DEPLOY_SETTLE_SECONDS
    )
    return {
        "active": active,
        "settling": settling,
        "stale": stale,
        "current": current,
        "windows": windows,
    }


def _in_windows(moment: datetime, windows: list[tuple[datetime, datetime]]) -> bool:
    return any(start <= moment <= end for start, end in windows)


def disk_forecast(
    points: list[dict],
    free_now: int | None,
    deploy_windows: list[tuple[datetime, datetime]] | None = None,
    deploying: bool = False,
) -> dict[str, Any]:
    """Net disk consumption over the history window (rotation's hourly sawtooth averages out).

    Samples taken during a deploy are skipped: its plain database copy holds the database's
    size (9.4 GB on 2026-12-03) until gzip finishes, and one such sample as the window's end
    read as 12.5 GB/day, "full in ~1 day". While a deploy runs, days-until-full is measured
    from the last free space before it started.
    """

    windows = deploy_windows or []
    rows = [
        (at, p["disk_free"], p.get("db"))
        for p in points
        if (at := _parse(p.get("at"))) is not None
        and isinstance(p.get("disk_free"), int)
        and not _in_windows(at, windows)
    ]
    if len(rows) < 2:
        return {"window_hours": 0.0, "bytes_per_day": None, "days_until_full": None}
    (first_at, first_free, first_db), (last_at, last_free, last_db) = rows[0], rows[-1]
    hours = (last_at - first_at).total_seconds() / 3600
    # Deploys write ~1.4 GB backups in bursts; a short window extrapolates one burst into a false
    # "full tomorrow" (seen 2026-12-01: three deploys in 2 h read as 26-30 GB/day). Neither the
    # rate nor the days-until-full is reported from less than FORECAST_MIN_HOURS.
    if hours < FORECAST_MIN_HOURS:
        return {"window_hours": round(hours, 2), "bytes_per_day": None, "days_until_full": None}
    per_day = (first_free - last_free) / hours * 24
    db_per_day = (
        (last_db - first_db) / hours * 24
        if isinstance(first_db, int) and isinstance(last_db, int)
        else None
    )
    free = last_free if deploying or free_now is None else free_now
    return {
        "window_hours": round(hours, 1),
        "bytes_per_day": round(per_day),
        "database_bytes_per_day": round(db_per_day) if db_per_day is not None else None,
        "days_until_full": round(free / per_day, 1) if per_day > 0 else None,
    }


# -- check builders -------------------------------------------------------------------------


class _Checks:
    def __init__(self) -> None:
        self.items: list[Check] = []

    def add(self, id, group, label, status, summary, detail=None) -> None:
        self.items.append(
            Check(id=id, group=group, label=label, status=status, summary=summary, detail=detail)
        )


def _server_checks(c: _Checks, host: dict | None, age: float | None, points: list[dict]) -> None:
    group = "Server"
    if host is None:
        c.add(
            "host_agent",
            group,
            "Host monitor",
            "unknown",
            "No host snapshot",
            "scripts/host_agent.py has not written data/ops/host.json; CPU, memory, disk and "
            "service health are unknown.",
        )
        return
    status = (
        "ok"
        if age is not None and age <= HOST_SNAPSHOT_WARN_SECONDS
        else "warn"
        if age is not None and age <= HOST_SNAPSHOT_CRITICAL_SECONDS
        else "critical"
    )
    errors = host.get("errors") or []
    c.add(
        "host_agent",
        group,
        "Host monitor",
        "warn" if status == "ok" and errors else status,
        f"Reported {_duration(age)} ago",
        "; ".join(errors) if errors else "Runs every minute from cron.",
    )

    cpu = host.get("cpu") or {}
    recent = [p["cpu"] for p in points[-15:] if isinstance(p.get("cpu"), (int, float))]
    average = statistics.fmean(recent) if recent else cpu.get("busy_percent")
    top = host.get("top_processes") or []
    leader = top[0] if top else None
    leader_text = (
        f"Busiest: {leader['name']} {leader['cpu_percent']}%"
        + (f" ({leader['container']})" if leader.get("container") else "")
        if leader
        else None
    )
    if average is None:
        c.add("cpu", group, "CPU", "unknown", "No CPU sample yet")
    else:
        c.add(
            "cpu",
            group,
            "CPU",
            "critical"
            if average >= CPU_CRITICAL_PERCENT
            else "warn"
            if average >= CPU_WARN_PERCENT
            else "ok",
            f"{average:.0f}% busy (15-min average) on {cpu.get('count', '?')} vCPU",
            leader_text,
        )
    foreign = [
        p
        for p in top
        if not p.get("container") and p.get("cpu_percent", 0) >= FOREIGN_PROCESS_WARN_PERCENT
    ]
    c.add(
        "system_processes",
        group,
        "System processes",
        "warn" if foreign else "ok",
        ", ".join(f"{p['name']} at {p['cpu_percent']}%" for p in foreign)
        if foreign
        else "No system process is busy",
        "A system process (not the API or runner) using this much CPU usually means a fault, "
        "e.g. a logging loop."
        if foreign
        else None,
    )

    memory = host.get("memory") or {}
    if memory.get("total_bytes") and memory.get("available_bytes") is not None:
        pct = 100 * memory["available_bytes"] / memory["total_bytes"]
        c.add(
            "memory",
            group,
            "Memory",
            "critical"
            if pct < MEMORY_CRITICAL_PERCENT
            else "warn"
            if pct < MEMORY_WARN_PERCENT
            else "ok",
            f"{_gb(memory['available_bytes'])} available of {_gb(memory['total_bytes'])} "
            f"({pct:.0f}%)",
        )
    else:
        c.add("memory", group, "Memory", "unknown", "Not reported")

    logs = host.get("logs") or {}
    lines = logs.get("lines")
    if lines is None:
        c.add("system_log", group, "System log rate", "unknown", "Not reported")
    else:
        c.add(
            "system_log",
            group,
            "System log rate",
            "critical"
            if lines >= LOG_LINES_CRITICAL
            else "warn"
            if lines >= LOG_LINES_WARN or (logs.get("error_lines") or 0) >= 100
            else "ok",
            f"{lines:,} lines in 5 min, {logs.get('error_lines', 0):,} errors",
            logs.get("last_error"),
        )

    services = host.get("services") or {}
    down = [name for name, state in services.items() if state != "active"]
    c.add(
        "services",
        group,
        "System services",
        "unknown" if not services else "critical" if down else "ok",
        f"Not active: {', '.join(down)}"
        if down
        else f"{len(services)} active ({', '.join(services)})"
        if services
        else "Not reported",
    )

    containers = host.get("containers")
    if containers is None:
        c.add("containers", group, "Containers", "unknown", "Not reported")
    else:
        by_service = {row.get("service"): row for row in containers}
        problems = []
        for service in APP_CONTAINERS:
            row = by_service.get(service)
            if row is None:
                problems.append(f"{service}: missing")
            elif not row.get("running"):
                problems.append(f"{service}: {row.get('state')} (exit {row.get('exit_code')})")
            elif row.get("oom_killed") and host.get("memory_kills") is None:
                # Agents before v2 report only Docker's sticky flag. v2 records each kernel
                # kill with its time and process: judged by "Memory kills" below.
                problems.append(f"{service}: killed for memory")
        restarts = sum(int(row.get("restart_count") or 0) for row in containers)
        c.add(
            "containers",
            group,
            "Containers",
            "critical" if problems else "warn" if restarts else "ok",
            "; ".join(problems)
            if problems
            else f"{', '.join(APP_CONTAINERS)} running · {restarts} automatic restarts",
        )

    _memory_kills_check(c, group, host)

    tls = host.get("tls") or []
    now = datetime.now(UTC)
    if not tls:
        c.add("tls", group, "HTTPS certificate", "unknown", "Not reported")
    else:
        soonest = min(tls, key=lambda row: row.get("expires_at") or "")
        expires = _parse(soonest.get("expires_at"))
        days = (expires - now).total_seconds() / 86400 if expires else None
        c.add(
            "tls",
            group,
            "HTTPS certificate",
            "unknown"
            if days is None
            else "critical"
            if days < TLS_DAYS_CRITICAL
            else "warn"
            if days < TLS_DAYS_WARN
            else "ok",
            f"Expires in {days:.0f} days" if days is not None else "Expiry unreadable",
            soonest.get("domain"),
        )

    synced = host.get("time_synchronized")
    c.add(
        "clock",
        group,
        "Clock sync",
        "unknown" if synced is None else "ok" if synced else "warn",
        "NTP synchronized" if synced else "Not synchronized: data ages may be wrong",
        "A reboot is pending for system updates." if host.get("reboot_required") else None,
    )


def _storage_checks(
    c: _Checks, host: dict | None, forecast: dict, data_dir: Path, now: datetime
) -> None:
    group = "Storage"
    disk = (host or {}).get("disk") or {}
    free = disk.get("free_bytes")
    if free is None:
        c.add("disk", group, "Disk space", "unknown", "Not reported")
    else:
        days = forecast.get("days_until_full")
        status = (
            "critical"
            if free < DISK_CRITICAL_BYTES or (days is not None and days < DISK_DAYS_CRITICAL)
            else "warn"
            if free < DISK_WARN_BYTES or (days is not None and round(days) <= DISK_DAYS_WARN)
            else "ok"
        )
        rate = forecast.get("bytes_per_day")
        c.add(
            "disk",
            group,
            "Disk space",
            status,
            f"{_gb(free)} free of {_gb(disk.get('total_bytes'))}"
            + (f" · full in ~{days:.0f} days" if days is not None else ""),
            (
                f"Net use {_gb(rate)}/day over the last {forecast.get('window_hours')} h."
                if rate is not None
                else f"Growth rate needs {FORECAST_MIN_HOURS} h of history."
            )
            + f" The runner is paused below {_gb(3 * 10**9)} free.",
        )

    storage = (host or {}).get("storage") or {}
    wal = storage.get("research_db_wal_bytes")
    if storage:
        c.add(
            "database_files",
            group,
            "Database files",
            "warn" if (wal or 0) > WAL_WARN_BYTES else "ok",
            f"research.db {_gb(storage.get('research_db_bytes'))}, WAL {_gb(wal)}",
            (
                f"Growing {_gb(forecast['database_bytes_per_day'])}/day."
                if forecast.get("database_bytes_per_day") is not None
                else None
            ),
        )

    jobs = (host or {}).get("jobs") or {}
    rotation = jobs.get("rotation") or _read_json(data_dir / "ops" / "rotation.json")
    if not rotation:
        c.add(
            "rotation",
            group,
            "Log rotation",
            "unknown",
            "No run recorded",
            "scripts/rotate_raw.sh runs hourly at :17 and records each run.",
        )
    else:
        age = _age(rotation.get("finished_at"), now)
        failed = rotation.get("exit_code") not in (0, None)
        c.add(
            "rotation",
            group,
            "Log rotation",
            "warn" if failed or age is None or age > ROTATION_WARN_SECONDS else "ok",
            f"Last run {_duration(age)} ago" + (" · failed" if failed else ""),
            rotation.get("last_message") or None,
        )

    guard = jobs.get("disk_guard") or _read_json(data_dir / "ops" / "disk_guard.json")
    if not guard:
        c.add("disk_guard", group, "Disk guard", "unknown", "No check recorded")
    else:
        age = _age(guard.get("checked_at"), now)
        paused = bool(guard.get("paused_by_guard"))
        c.add(
            "disk_guard",
            group,
            "Disk guard",
            "critical" if paused else "warn" if age is None or age > GUARD_WARN_SECONDS else "ok",
            "Data collection PAUSED: disk low"
            if paused
            else f"Checked {_duration(age)} ago · runner allowed",
            "Pauses the runner below 3 GB free and resumes it above 6 GB.",
        )

    backups = {row.get("kind"): row for row in storage.get("backups") or []}
    database = backups.get("research-pre")
    if storage:
        c.add(
            "backups",
            group,
            "Deploy backups",
            "ok" if database else "warn",
            f"{database['count']} database backups, {_gb(storage.get('backups_bytes'))} total"
            if database
            else "No database backup on the server",
            f"Newest: {database['newest']}" if database else None,
        )


def _deploy_check(c: _Checks, deploy: dict, now: datetime) -> None:
    current = deploy.get("current") or {}
    commit = current.get("commit") or "unknown commit"
    started = _parse(current.get("started_at"))
    finished = _parse(current.get("finished_at"))
    since = _duration((now - started).total_seconds()) if started else "?"
    if deploy.get("active"):
        c.add(
            "deploy",
            "Server",
            "Deploy",
            "ok",
            f"Deploying {commit} · started {since} ago",
            "scripts/deploy.sh stops the runner and executor, backs up and gzips the database, "
            'then rebuilds. Checks it affects read "Paused for deploy" until it finishes.',
        )
    elif deploy.get("stale"):
        c.add(
            "deploy",
            "Server",
            "Deploy",
            "warn",
            f"Deploy of {commit} started {since} ago and never finished",
            "deploy.sh stopped without recording its end (e.g. the SSH session dropped). Check "
            "the containers, then run VERIFY_ONLY=1 scripts/deploy.sh "
            "(docs/SERVER_OPERATIONS.md §6).",
        )
    elif current.get("state") == "failed" and finished:
        recent = (now - finished).total_seconds() <= DEPLOY_FAILED_WARN_SECONDS
        c.add(
            "deploy",
            "Server",
            "Deploy",
            "warn" if recent else "ok",
            f"Last deploy ({commit}) failed at {_clock(finished)}",
            "deploy.sh restarted the runner and executor on the images they had. Real money "
            "stays off until the owner re-arms it.",
        )
    elif current.get("state") == "finished" and finished:
        c.add(
            "deploy",
            "Server",
            "Deploy",
            "ok",
            f"Last deploy {commit} finished {_duration((now - finished).total_seconds())} ago",
            f"Services: {current.get('services')}" if current.get("services") else None,
        )
    else:
        c.add("deploy", "Server", "Deploy", "ok", "No deploy recorded on this server yet")


def _pause_for_deploy(c: _Checks, deploy: dict) -> None:
    """Report a deploy's intended side effects as paused rather than as faults."""

    if not (deploy.get("active") or deploy.get("settling")):
        return
    commit = (deploy.get("current") or {}).get("commit") or "a new commit"
    phase = "is running" if deploy.get("active") else "just finished"
    for check in c.items:
        expected = check.id in DEPLOY_EXPECTED_CHECKS or check.id.startswith(
            DEPLOY_EXPECTED_PREFIXES
        )
        if expected and check.status in ("warn", "critical"):
            check.status = "ok"
            check.detail = (
                f"Expected while the deploy of {commit} {phase}; judged normally again "
                f"{_duration(DEPLOY_SETTLE_SECONDS)} after it ends."
                + (f" {check.detail}" if check.detail else "")
            )
            check.summary = f"Paused for deploy · {check.summary}"


MEMORY_KILL_WARN_SECONDS = 24 * 3600
MEMORY_KILL_HISTORY_DAYS = 30


def _memory_kills_check(c: _Checks, group: str, host: dict) -> None:
    """Kernel out-of-memory kills, one event each (scripts/host_agent.py, 2026-12-08). A kill
    is an outage worth seeing for a day; Docker restarts a killed service by itself and the
    runner's next cycle replaces a killed scan, so older kills are history, not a fault."""

    kills = host.get("memory_kills")
    if not isinstance(kills, dict):
        return
    at = _parse(host.get("collected_at")) or datetime.now(UTC)
    events = [
        (moment, event)
        for event in kills.get("events") or []
        if (moment := _parse(event.get("at"))) is not None
    ]
    recent = [(m, e) for m, e in events if (at - m).total_seconds() <= MEMORY_KILL_WARN_SECONDS]
    month = [m for m, _ in events if (at - m).days < MEMORY_KILL_HISTORY_DAYS]
    history = f"{len(month)} in the last {MEMORY_KILL_HISTORY_DAYS} days"
    if events:
        history += f" (last {events[-1][0].astimezone(UTC):%b %d %H:%M} UTC)"
    if recent:
        moment, last = recent[-1]
        summary = (
            f"{len(recent)} in the last 24 h: {last.get('process')} "
            f"({last.get('rss_mb')} MB) in {last.get('container')} at {_clock(moment)}"
        )
        c.add(
            "memory_kills",
            group,
            "Memory kills",
            "warn",
            summary,
            f"{history}. The kernel stopped a process to free memory; Docker restarts a "
            "killed service and the runner's next cycle replaces a killed scan.",
        )
    else:
        c.add("memory_kills", group, "Memory kills", "ok", f"None in the last 24 h · {history}")


def _clock(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%H:%M UTC")


def owls_feed_status(state: Any, now: datetime) -> dict:
    """Judge each league's last Owls reply; see OWLS_FEED_FROZEN_SECONDS for the rules."""
    leagues = (state or {}).get("leagues") if isinstance(state, dict) else None
    if not leagues:
        return {
            "status": "unknown",
            "summary": "No per-league feed state recorded yet",
            "detail": None,
            "leagues": {},
        }
    verdicts: dict[str, dict] = {}
    for league, entry in sorted(leagues.items()):
        if not isinstance(entry, dict):
            continue
        checked = _parse(entry.get("checked_at"))
        if checked is None or (now - checked).total_seconds() > OWLS_FEED_CHECKED_SECONDS:
            verdicts[league] = {"state": "not_checked", "checked_at": entry.get("checked_at")}
            continue
        provider = _parse(entry.get("provider_timestamp"))
        lag = None if provider is None else (checked - provider).total_seconds()
        if entry.get("error"):
            state_ = "error"
        elif entry.get("usable"):
            state_ = "ok"
        elif provider is None or lag > OWLS_DORMANT_SECONDS:
            state_ = "dormant"
        elif lag > OWLS_FEED_FROZEN_SECONDS:
            state_ = "down"
        else:
            state_ = "no_events"
        verdicts[league] = {
            "state": state_,
            "since": entry.get("provider_timestamp") if state_ == "down" else None,
            "checked_at": entry.get("checked_at"),
            "events": entry.get("events"),
            "error": entry.get("error"),
        }

    down = {k: v for k, v in verdicts.items() if v["state"] in ("down", "error")}
    live = [k for k, v in verdicts.items() if v["state"] == "ok"]
    quiet = [k for k, v in verdicts.items() if v["state"] == "no_events"]
    dormant = [k for k, v in verdicts.items() if v["state"] == "dormant"]
    if down:
        by_since: dict[str, list[str]] = {}
        for league, v in down.items():
            since = _parse(v["since"])
            key = f"since {_clock(since)}" if since else "request failed"
            if since and (now - since).total_seconds() > 86400:
                key = f"since {since.astimezone(UTC):%b %d %H:%M} UTC"
            by_since.setdefault(key, []).append(league)
        parts = [f"{', '.join(names)} {key}" for key, names in by_since.items()]
        summary = "Pinnacle feed unavailable: " + "; ".join(parts)
        status = "critical" if not live else "warn"
    elif live:
        summary = f"Live for {len(live)} league{'s' if len(live) != 1 else ''}"
        status = "ok"
    else:
        summary = "Feed current; no games listed"
        status = "ok"
    detail = " · ".join(
        part
        for part in (
            f"Live: {', '.join(live)}" if live else "",
            f"No games: {', '.join(quiet)}" if quiet else "",
            f"Off-season or unlisted: {', '.join(dormant)}" if dormant else "",
        )
        if part
    )
    return {"status": status, "summary": summary, "detail": detail or None, "leagues": verdicts}


def _pipeline_checks(c: _Checks, data_dir: Path, health: dict, runner: dict, now: datetime) -> dict:
    group = "Data pipeline"
    stale = bool(runner.get("stale"))
    failures = int(runner.get("consecutive_failures") or 0)
    status = runner.get("status") or "unknown"
    c.add(
        "runner",
        group,
        "Runner",
        "critical"
        if stale or failures >= 3 or status in ("stopped", "never_started", "budget_exhausted")
        else "warn"
        if failures or status == "waiting_budget"
        else "ok",
        f"{status.replace('_', ' ')} · heartbeat {_duration(runner.get('heartbeat_age_seconds'))} "
        f"ago",
        runner.get("last_failure")
        if failures
        else f"{runner.get('cycles_completed', 0):,} cycles completed, "
        f"{runner.get('cycles_failed', 0):,} failed since it started",
    )

    state = _read_json(data_dir / "runner" / "live" / "state.json") or {}
    cycles = state.get("cycles") or []
    durations = []
    for cycle in cycles:
        started, finished = _parse(cycle.get("started_at")), _parse(cycle.get("finished_at"))
        if started and finished and cycle.get("ok"):
            durations.append((finished - started).total_seconds())
    failed_recent = sum(1 for cycle in cycles if not cycle.get("ok"))
    if durations:
        median = statistics.median(durations)
        c.add(
            "cycle_time",
            group,
            "Cycle time",
            "warn" if median > CYCLE_WARN_SECONDS else "ok",
            f"median {median:.0f} s, max {max(durations):.0f} s over the last {len(cycles)} cycles",
            f"{failed_recent} of the last {len(cycles)} cycles failed" if failed_recent else None,
        )
    else:
        c.add("cycle_time", group, "Cycle time", "unknown", "No completed cycle recorded")

    ingest = {}
    for source, moment in (health.get("last_ingest_at") or {}).items():
        age = _age(moment, now)
        ingest[source] = {"at": moment, "age_seconds": age}
        c.add(
            f"ingest_{source}",
            group,
            f"Stored observations ({source})",
            "critical" if age is None or age > INGEST_CRITICAL_SECONDS else "ok",
            f"Newest {_duration(age)} ago",
            "Observations the runner wrote to the database.",
        )
    if not ingest:
        c.add("ingest", group, "Stored observations", "critical", "No observation recorded")

    census = _read_json(data_dir / "derived" / "board_census.json") or {}
    feed = owls_feed_status(_read_json(data_dir / "derived" / "owls_feed.json"), now)
    c.add(
        "owls_feed", group, "Owls feed by league", feed["status"], feed["summary"], feed["detail"]
    )
    # The runner asks Kalshi for markets only when Owls quotes games, so a quiet Kalshi
    # archive with no series requested is waiting on Owls, not a Kalshi problem.
    kalshi_idle = bool(census) and not any(
        plan.get("series") for plan in census.get("adaptive_series") or []
    )

    providers = {}
    for provider, label in (
        ("kalshi_rest", "Kalshi responses"),
        ("owls_insight", "Owls reachable"),
    ):
        path = data_dir / "raw" / f"{provider}.jsonl"
        try:
            age = max(0.0, time.time() - path.stat().st_mtime)
        except OSError:
            age = None
        providers[provider] = {"label": label, "last_response_age_seconds": age}
        status = "unknown" if age is None else "warn" if age > PROVIDER_RAW_WARN_SECONDS else "ok"
        summary = (
            f"Last stored response {_duration(age)} ago"
            if age is not None
            else "No live archive (rotated just now, or never written)"
        )
        detail = None
        if provider == "kalshi_rest" and status == "warn" and kalshi_idle:
            status = "ok"
            summary = f"Waiting: no Owls games to match · last response {_duration(age)} ago"
        if provider == "owls_insight":
            detail = (
                "Owls answers our requests. Whether the replies carry odds is the Owls feed check."
            )
        c.add(f"provider_{provider}", group, label, status, summary, detail)

    errors = [*(census.get("errors") or []), *(census.get("step_errors") or [])]
    retries = census.get("retries") or []
    if census:
        c.add(
            "provider_errors",
            group,
            "Provider errors (last cycle)",
            "warn" if errors else "ok",
            f"{len(errors)} errors, {len(retries)} retries" if errors or retries else "None",
            "; ".join(str(e)[:160] for e in errors[:3]) or None,
        )
    return {
        "runner": {
            "status": status,
            "stale": stale,
            "heartbeat_age_seconds": runner.get("heartbeat_age_seconds"),
            "last_success_at": runner.get("last_success_at"),
            "consecutive_failures": failures,
            "cycles_completed": runner.get("cycles_completed"),
            "cycles_failed": runner.get("cycles_failed"),
            "cycle_seconds_median": round(statistics.median(durations), 1) if durations else None,
            "interval_seconds": runner.get("interval_seconds"),
        },
        "ingest": ingest,
        "providers": providers,
        "owls_feed": feed["leagues"],
        "last_cycle": {
            "retrieved_at": census.get("retrieved_at"),
            "ok": census.get("cycle_ok"),
            "requests_used": census.get("requests_used"),
            "request_limits": census.get("request_limits"),
            "errors": len(errors),
            "retries": len(retries),
        },
    }


# A window may run dry this close to its reset without alarm: the runner then waits under
# this long for the next one.
BUDGET_SLACK_SECONDS = 5 * 60
# Pace is only judged once this much of the window has passed: early on, one extra cycle
# (a restart, the in-flight reservation) swings the projection by tens of minutes
# (2026-12-07 07:06: 96 reads 15 min in projected "24 min early" at a true 6.0 a minute).
BUDGET_PACE_MIN_ELAPSED_SECONDS = 3600


def _budget_pace(
    used: int, limit: int, next_window_at: Any, window_seconds: Any, now: datetime
) -> tuple[str, str | None]:
    """Judge an allowance by pace, not by percentage (owner, 2026-12-07).

    The runner is meant to use most of each window, so a high percentage near the reset is
    normal. ok: on pace to last the window (pace is judged from the first hour on). warn: on
    course to run dry more than
    BUDGET_SLACK_SECONDS before the reset, or ran dry within it (a short pause). critical: ran
    dry with more than BUDGET_SLACK_SECONDS to go (scanning is paused). Without the window's
    timing, the old thresholds apply (warn from 90%, critical at 100%).
    """

    reset = _parse(next_window_at)
    if reset is None or not isinstance(window_seconds, int) or window_seconds <= 0:
        pct = 100 * used / limit
        return ("critical" if pct >= 100 else "warn" if pct >= 90 else "ok"), None
    left = max(0.0, (reset - now).total_seconds())
    if used >= limit:
        if left > BUDGET_SLACK_SECONDS:
            return (
                "critical",
                f"Used up {left / 60:.0f} min before the reset: scanning waits for it",
            )
        return "warn", "Used up just before the reset: scanning paused briefly"
    elapsed = window_seconds - left
    if elapsed < BUDGET_PACE_MIN_ELAPSED_SECONDS or used <= 0:
        return "ok", None
    runs_dry_in = (limit - used) / (used / elapsed)
    if runs_dry_in < left - BUDGET_SLACK_SECONDS:
        return (
            "warn",
            f"On pace to run out about {(left - runs_dry_in) / 60:.0f} min before the reset",
        )
    return "ok", "On pace to last the window"


def _budget_checks(c: _Checks, data_dir: Path, runner: dict, now: datetime) -> dict:
    group = "Request budget"
    budget = runner.get("budget") or {}
    limits, spent = budget.get("limits") or {}, budget.get("spent") or {}
    windows = {}
    seconds = budget.get("window_seconds")
    window_label = (
        f"{seconds // 3600} h window"
        if isinstance(seconds, int) and seconds >= 3600
        else f"{seconds} s window"
        if seconds
        else "per window"
    )
    for provider, limit in limits.items():
        if not limit or provider == "websocket":
            continue
        used = spent.get(provider, 0)
        pct = 100 * used / limit
        windows[provider] = {"spent": used, "limit": limit, "used_percent": round(pct, 1)}
        status, pace = _budget_pace(used, limit, budget.get("next_window_at"), seconds, now)
        c.add(
            f"budget_{provider}",
            group,
            f"{provider} allowance ({window_label})",
            status,
            f"{used:,} of {limit:,} used ({pct:.0f}%)",
            f"Window resets {budget.get('next_window_at') or 'unknown'}"
            + (f". {pace}" if pace else ""),
        )

    census = _read_json(data_dir / "derived" / "board_census.json") or {}
    headers = census.get("provider_rate_limits") or {}

    def minimum(key):
        values = []
        for row in headers.values():
            try:
                values.append(int((row or {}).get(key)))
            except (TypeError, ValueError):
                continue
        return min(values) if values else None

    monthly = minimum("x-ratelimit-remaining-month")
    if monthly is None:
        quota = _read_json(data_dir / "derived" / "owls_quota.json") or {}
        monthly = quota.get("remaining")
    per_minute = minimum("x-ratelimit-remaining-minute")
    guard = census.get("owls_quota_guard") or {}
    if monthly is None:
        c.add("owls_monthly", group, "Owls monthly quota", "unknown", "Not reported")
    else:
        c.add(
            "owls_monthly",
            group,
            "Owls monthly quota",
            "critical"
            if monthly < OWLS_MONTHLY_RESERVE or guard.get("throttled")
            else "warn"
            if monthly < 3 * OWLS_MONTHLY_RESERVE
            else "ok",
            f"{monthly:,} requests left this month"
            + (" · throttled to 1 league per cycle" if guard.get("throttled") else ""),
            f"The runner throttles Owls below {OWLS_MONTHLY_RESERVE:,} left. "
            f"Per-minute headroom: {per_minute if per_minute is not None else 'unknown'}.",
        )
    _prophetx_check(c, data_dir, now)
    _novig_board_check(c, data_dir, now)
    return {
        "windows": windows,
        "window_seconds": seconds,
        "window_resets_at": budget.get("next_window_at"),
        "owls_monthly_remaining": monthly,
        "owls_monthly_reserve": OWLS_MONTHLY_RESERVE,
        "owls_minute_remaining": per_minute,
        "owls_throttled": bool(guard.get("throttled")),
    }


PROPHETX_FRESH_SECONDS = 60  # the executor's reader refreshes every few seconds (2026-12-03)
PROPHETX_STALE_SECONDS = 900
# The board is read on the runner's request (once a cycle) and at least every 30 s, so between
# cycles it is up to ~30 s old by design; older than this means the reader stopped.
NOVIG_BOARD_FRESH_SECONDS = 45


def _prophetx_check(c: _Checks, data_dir: Path, now: datetime) -> None:
    """ProphetX has no request quota to spend (no monthly or windowed allowance): its limit
    is a rate, 1 request/s per endpoint, which the executor's reader stays under by pacing
    itself 1.1 s apart. So the useful check is the reader's health: fresh, no errors."""

    snap = _read_json(data_dir / "derived" / "prophetx_snapshot.json")
    if not isinstance(snap, dict):
        c.add(
            "prophetx_reader",
            "Request budget",
            "ProphetX reader (rate-paced)",
            "unknown",
            "No ProphetX snapshot yet",
        )
        return
    age = _age(snap.get("fetched_at"), now)
    errors = snap.get("errors") or []
    events = sum(len(v or []) for v in (snap.get("leagues") or {}).values())
    status = (
        "warn"
        if age is None or age > PROPHETX_STALE_SECONDS
        else "warn"
        if errors or age > PROPHETX_FRESH_SECONDS
        else "ok"
    )
    c.add(
        "prophetx_reader",
        "Request budget",
        "ProphetX reader (rate-paced)",
        status,
        f"Snapshot {_duration(age)} old · {events} events · "
        f"{len(errors)} errors · {int(snap.get('requests') or 0):,} requests since start",
        "No quota: ProphetX allows 1 request/s per endpoint and the reader paces 1.1 s apart. "
        "Stale means the reader stopped (PROPHETX_PAPER_PRICES=0, login or 429 back-off).",
    )


def _novig_board_check(c: _Checks, data_dir: Path, now: datetime) -> None:
    """The executor's signed Novig board read (``nfr.venues.novig.board_loop``: on the
    runner's request and at least every 30 s). Judged by the file's age (it is up to ~5 MB;
    not parsed here)."""

    path = data_dir / "derived" / "novig_snapshot.json"
    try:
        age = max(0.0, now.timestamp() - path.stat().st_mtime)
    except OSError:
        c.add(
            "novig_board",
            "Request budget",
            "Novig board reader (signed)",
            "unknown",
            "No Novig board snapshot yet: the runner reads the public catalog",
        )
        return
    c.add(
        "novig_board",
        "Request budget",
        "Novig board reader (signed)",
        "ok" if age <= NOVIG_BOARD_FRESH_SECONDS else "warn",
        f"Board {_duration(age)} old",
        "One signed read of every Novig market when the runner asks (once a cycle, just "
        "after its Kalshi scan) and at least every 30 s (the key's own allowance: 64, refill "
        "16/s). If the board the runner asked for is not there within 3 s and the last one is "
        "older than 15 s, the runner falls back to the slower public reads.",
    )


MAPPING_AUDIT_WARN_SECONDS = 36 * 3600  # it runs daily at 06:30 UTC


def _mapping_check(c: _Checks, data_dir: Path, now: datetime) -> None:
    """The daily independent audit of Pinnacle -> Kalshi mappings (research/mapping_audit.py)."""

    report = _read_json(data_dir / "derived" / "mapping_audit.json")
    if not isinstance(report, dict):
        c.add("mapping_audit", "Trading safety", "Mapping audit", "unknown", "No audit report yet")
        return
    problems = report.get("problems") or {}
    semantic = {k: v.get("count", 0) for k, v in problems.items() if k != "PRICE"}
    settled = len((report.get("settled_trades") or {}).get("problems") or [])
    price = (problems.get("PRICE") or {}).get("count", 0)
    age = _age(report.get("generated_at"), now)
    # A run stopped by its own memory cap (research/mapping_audit.py) leaves this record and
    # the previous report in place.
    failure = _read_json(data_dir / "derived" / "mapping_audit_failure.json")
    failed_at = _parse(failure.get("at")) if isinstance(failure, dict) else None
    reported_at = _parse(report.get("generated_at"))
    stopped = failed_at is not None and (reported_at is None or failed_at > reported_at)
    status = (
        "critical"
        if any(semantic.values()) or settled
        else "warn"
        if price or stopped or age is None or age > MAPPING_AUDIT_WARN_SECONDS
        else "ok"
    )
    summary = (
        f"{sum(semantic.values())} mapping and {settled} settlement mismatches"
        if status == "critical"
        else f"{report.get('contract_sides', 0):,} contract sides and "
        f"{(report.get('settled_trades') or {}).get('settled', 0):,} settled trades consistent"
    )
    c.add(
        "mapping_audit",
        "Trading safety",
        "Mapping audit",
        status,
        summary + f" · {_duration(age)} ago",
        "; ".join(
            text
            for text in (
                f"{price} sides priced >20c from Kalshi's mid (possible mis-map)" if price else "",
                f"Last run {failure.get('error')} at {_clock(failed_at)}; showing the previous "
                "report"
                if stopped
                else "",
            )
            if text
        )
        or None,
    )
    live = report.get("live")
    if isinstance(live, dict):
        found = {k: (v or {}).get("count", 0) for k, v in (live.get("problems") or {}).items()}
        result, missing, lag = (found.get(k, 0) for k in ("RESULT", "MISSING", "LAG"))
        c.add(
            "live_parity",
            "Trading safety",
            "Paper ↔ real-money audit",
            "critical" if result else "warn" if missing or lag else "ok",
            f"{result} opposite results, {missing} signals never picked up, "
            f"{lag} live positions settling late"
            if result or missing or lag
            else f"{live.get('checked', 0):,} paper signals (7 days) consistent with real money",
            "Daily: every paper signal while real money was on has a live order or a recorded "
            "skip reason, and each settled live bet agrees with its paper twin.",
        )


def _safety_checks(c: _Checks, host: dict | None, live: dict | None = None) -> None:
    """Execution guarantees (nfr.safety, docs/LIVE_TRADING.md), visible on the dashboard."""

    from nfr.safety import EXECUTION_MODE, credential_exposure

    group = "Trading safety"
    live = live or {}
    armed = bool((live.get("control") or {}).get("armed"))
    if EXECUTION_MODE == "paper":
        mode_status, mode_summary = "ok", "Paper only: no order path"
    elif EXECUTION_MODE == "gated-live":
        mode_status = "ok"
        mode_summary = (
            f"Real money ON since {(live.get('control') or {}).get('armed_at')} · "
            f"limits ${(live.get('limits') or {}).get('stake_per_order')}/order, "
            f"${(live.get('limits') or {}).get('max_daily_loss')}/day, "
            f"{(live.get('limits') or {}).get('max_open_positions')} open"
            if armed
            else "Real money OFF · paper trading only (owner arms from the website)"
        )
    else:
        mode_status, mode_summary = "critical", f"Unknown execution mode {EXECUTION_MODE}"
    c.add(
        "execution_mode",
        group,
        "Execution mode",
        mode_status,
        mode_summary,
        "Orders need: the executor's trade key, LIVE_EXECUTION_ENABLED=1, the owner's arm "
        "switch, and the hard limits. Only the create-order route can be signed.",
    )
    executor = live.get("executor") or {}
    if armed:
        c.add(
            "live_executor",
            group,
            "Live executor",
            "ok"
            if executor.get("online") and not executor.get("last_error")
            else "warn"
            if executor.get("online")
            else "critical",
            f"{executor.get('status')} · {executor.get('open_positions')} open · "
            f"today ${executor.get('realized_pnl_today')}"
            if executor.get("online")
            else "Real money is ON but the executor is not reporting",
            executor.get("last_error"),
        )
    exposed = [name for name, present in credential_exposure().items() if present]
    containers = (host or {}).get("containers")
    if containers is not None:
        for row in containers:
            service = row.get("service") or row.get("name")
            for name, present in (row.get("credentials") or {}).items():
                if not present:
                    continue
                if service == TRADE_KEY_CONTAINER and name in {
                    "KALSHI_TRADE_KEY_ID",
                    "NOVIG_KEY_ID",
                }:
                    continue  # expected: the executor is the only holder of venue keys
                exposed.append(f"{service}:{name}")
            if row.get("secrets_mounted") and service != TRADE_KEY_CONTAINER:
                exposed.append(f"{service}:secrets mounted")
    c.add(
        "venue_credentials",
        group,
        "Spend-capable credentials",
        "critical" if exposed else "ok" if containers is not None else "unknown",
        f"Reachable outside the executor: {', '.join(sorted(set(exposed)))}"
        if exposed
        else "Trade key only in the executor; none in the API or runner"
        if containers is not None
        else "Container credentials not reported",
        "Only the executor gets KALSHI_TRADE_KEY_ID and secrets/live/. The legacy Kalshi key "
        "and the Odds API key are blanked everywhere; the runner keeps only its Owls read key.",
    )
    token = bool(os.environ.get("API_ACCESS_TOKEN", "").strip())
    c.add(
        "api_access",
        group,
        "Research API access",
        "ok" if token else "warn",
        "Requires the website's access token" if token else "Public: anyone can read the API",
        None
        if token
        else "Set API_ACCESS_TOKEN on the server and RESEARCH_API_TOKEN on Vercel (docs/SAFETY.md).",
    )


def _api_checks(c: _Checks, health: dict, api_state: dict) -> None:
    group = "API"
    c.add(
        "database",
        group,
        "Database",
        "ok" if health.get("database") == "ok" else "critical",
        f"{health.get('database', 'unknown')} · schema {health.get('schema_version', '?')}",
        f"{health.get('observations', 0):,} observations, {health.get('trades', 0):,} trades",
    )
    reports = api_state.get("reports") or []
    failing = [r for r in reports if r.get("error")]
    cold = [r for r in reports if r.get("state") == "building"]
    if failing:
        summary = "; ".join(f"{r['name']}: {r['error'][:120]}" for r in failing)
    elif cold:
        summary = f"{len(cold)} building (the first build after a restart takes ~10 min)"
    else:
        summary = f"{len(reports)} ready" if reports else "None requested since the API started"
    c.add(
        "reports",
        group,
        "Evaluation reports",
        "warn" if failing or cold else "ok",
        summary,
        "Closing-line reports are cached in memory and rebuilt in the background.",
    )
    uptime = api_state.get("uptime_seconds")
    c.add(
        "api_process",
        group,
        "API process",
        "ok",
        f"Up {_duration(uptime)} · pid {api_state.get('pid')}",
        f"Version {api_state.get('version')}",
    )


# -- entry points ---------------------------------------------------------------------------


def infra_degraded_reasons(data_dir: Path, now: datetime | None = None) -> list[str]:
    """Server faults severe enough for ``/health`` itself to report ``degraded``.

    Read from the host snapshot only; empty when there is none (local runs and tests).
    """

    host = _read_json(data_dir / HOST_FILE)
    if not isinstance(host, dict):
        return []
    reasons = []
    free = (host.get("disk") or {}).get("free_bytes")
    if isinstance(free, int) and free < DISK_CRITICAL_BYTES:
        reasons.append(f"server disk nearly full ({free / 10**9:.1f} GB free)")
    guard = (host.get("jobs") or {}).get("disk_guard") or {}
    if guard.get("paused_by_guard"):
        reasons.append("data collection paused by the disk guard")
    return reasons


def system_health(
    data_dir: Path,
    health: dict,
    runner: dict,
    api_state: dict,
    now: datetime | None = None,
    live: dict | None = None,
) -> SystemHealthDTO:
    now = now or datetime.now(UTC)
    host = _read_json(data_dir / HOST_FILE)
    host = host if isinstance(host, dict) else None
    age = _age(host.get("collected_at"), now) if host else None
    points = load_history(data_dir, now)
    deploy = deploy_state(data_dir, now)
    forecast = disk_forecast(
        points,
        ((host or {}).get("disk") or {}).get("free_bytes"),
        deploy["windows"],
        deploying=deploy["active"],
    )

    checks = _Checks()
    _server_checks(checks, host, age, points)
    _storage_checks(checks, host, forecast, data_dir, now)
    pipeline = _pipeline_checks(checks, data_dir, health, runner, now)
    budget = _budget_checks(checks, data_dir, runner, now)
    _api_checks(checks, health, api_state)
    _safety_checks(checks, host, live)
    _mapping_check(checks, data_dir, now)
    _deploy_check(checks, deploy, now)
    _pause_for_deploy(checks, deploy)

    counts = {status: 0 for status in RANK}
    for check in checks.items:
        counts[check.status] += 1
    worst = max((check.status for check in checks.items), key=RANK.__getitem__, default="unknown")
    return SystemHealthDTO(
        status=worst,
        generated_at=now.isoformat().replace("+00:00", "Z"),
        counts=counts,
        checks=checks.items,
        host=host,
        host_snapshot_age_seconds=round(age, 1) if age is not None else None,
        series=downsample(points),
        disk_forecast=forecast,
        pipeline=pipeline,
        request_budget=budget,
        api=api_state,
        deploy={
            "active": deploy["active"],
            "stale": deploy["stale"],
            "current": deploy["current"],
        },
    )


PROCESS_STARTED = time.time()


def process_state(version: str) -> dict[str, Any]:
    return {
        "pid": os.getpid(),
        "version": version,
        "started_at": datetime.fromtimestamp(PROCESS_STARTED, UTC)
        .isoformat()
        .replace("+00:00", "Z"),
        "uptime_seconds": round(time.time() - PROCESS_STARTED),
    }
