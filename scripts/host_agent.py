#!/usr/bin/env python3
"""Host health snapshot for the System page. Standard library only; runs on the droplet.

    python3 scripts/host_agent.py [--data-dir /opt/sillysportsdash/data]

Installed as a once-a-minute cron job (deploy/cron-sillysportsdash). The API container sees
only its own process tree, so everything about the machine itself is collected here and
written to ``<data>/ops/host.json`` (atomically) plus one line per run appended to
``<data>/ops/host_history.jsonl`` (trimmed to HISTORY_KEEP lines). The API reads both and
judges them (``nfr.api.system``); this script only measures.

Why it exists: 2026-11-19 -> 11-28 the disk was full and rsyslogd/journald burned 100% CPU
for nine days while every research health signal said only "runner stale". Each collector
below would have shown the cause: disk free, the busiest processes, and the log rate.

Every collector is independent: one that fails records its error in ``errors`` and the rest
still report. Nothing here writes outside ``<data>/ops`` or changes any service.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

AGENT_VERSION = "2"
ROOT = Path("/opt/sillysportsdash")
HISTORY_KEEP = 7 * 24 * 60  # one line a minute for 7 days (~2 MB)
TOP_PROCESSES = 8
DOCKER_DF_EVERY_SECONDS = 900
CLK_TCK = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
TLS_LIVE = Path("/etc/letsencrypt/live")
SERVICES = ("docker", "nginx", "cron", "rsyslog", "systemd-journald")


def iso(ts: float | None = None) -> str:
    moment = datetime.fromtimestamp(ts, UTC) if ts is not None else datetime.now(UTC)
    return moment.isoformat().replace("+00:00", "Z")


def run(command: list[str], timeout: float = 20) -> str:
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    if result.returncode != 0:
        raise RuntimeError(
            f"{command[0]} exited {result.returncode}: {result.stderr.strip()[:200]}"
        )
    return result.stdout


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(text)
    os.chmod(temporary, 0o644)
    os.replace(temporary, path)


# -- collectors ------------------------------------------------------------------------------


def cpu_times() -> dict[str, int]:
    fields = Path("/proc/stat").read_text().splitlines()[0].split()[1:]
    names = ("user", "nice", "system", "idle", "iowait", "irq", "softirq", "steal")
    return {name: int(value) for name, value in zip(names, fields, strict=False)}


def collect_cpu(state: dict, now_times: dict[str, int]) -> dict:
    load = os.getloadavg()
    result = {
        "count": os.cpu_count() or 1,
        "load_1": round(load[0], 2),
        "load_5": round(load[1], 2),
        "load_15": round(load[2], 2),
    }
    previous = state.get("cpu_times")
    if previous:
        delta = {key: now_times[key] - previous.get(key, 0) for key in now_times}
        total = sum(delta.values())
        if total > 0:
            idle = delta.get("idle", 0) + delta.get("iowait", 0)
            result["busy_percent"] = round(100 * (total - idle) / total, 1)
            result["iowait_percent"] = round(100 * delta.get("iowait", 0) / total, 1)
            result["steal_percent"] = round(100 * delta.get("steal", 0) / total, 1)
            result["interval_seconds"] = round(total / CLK_TCK / result["count"], 1)
    return result


def process_ticks() -> dict[str, dict]:
    found = {}
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        try:
            raw = Path(entry.path, "stat").read_text()
            # comm is parenthesised and may contain spaces: split after the last ')'.
            name = raw[raw.index("(") + 1 : raw.rindex(")")]
            rest = raw[raw.rindex(")") + 2 :].split()
            ticks = int(rest[11]) + int(rest[12])  # utime + stime
            rss_pages = int(rest[21])
            start = int(rest[19])
        except (OSError, ValueError, IndexError):
            continue
        found[f"{entry.name}:{start}"] = {
            "pid": int(entry.name),
            "name": name,
            "ticks": ticks,
            "rss_bytes": rss_pages * os.sysconf("SC_PAGE_SIZE"),
        }
    return found


def container_id(pid: int) -> str | None:
    """The Docker container a process runs in (``.../docker-<id>.scope``), else None."""

    try:
        text = Path(f"/proc/{pid}/cgroup").read_text()
    except OSError:
        return None
    marker = text.find("docker-")
    if marker < 0 or ".scope" not in text[marker:]:
        return None
    return text[marker + len("docker-") : text.index(".scope", marker)][:12]


def collect_top_processes(
    state: dict, now: dict[str, dict], interval: float | None, names: dict[str, str]
) -> list:
    previous = state.get("process_ticks") or {}
    if not previous or not interval:
        return []
    cpus = os.cpu_count() or 1
    rows = []
    for key, proc in now.items():
        before = previous.get(key)
        if before is None:
            continue
        delta = proc["ticks"] - before
        if delta <= 0:
            continue
        rows.append(
            {
                "pid": proc["pid"],
                "name": proc["name"],
                # Share of the whole machine over the interval (100 = every CPU busy).
                "cpu_percent": round(100 * delta / CLK_TCK / interval / cpus, 1),
                "rss_bytes": proc["rss_bytes"],
            }
        )
    rows.sort(key=lambda row: row["cpu_percent"], reverse=True)
    top = rows[:TOP_PROCESSES]
    for row in top:
        found = container_id(row["pid"])
        row["container"] = names.get(found, found) if found else None
    return top


def collect_memory() -> dict:
    values = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, _, rest = line.partition(":")
        values[key] = int(rest.split()[0]) * 1024
    return {
        "total_bytes": values.get("MemTotal"),
        "available_bytes": values.get("MemAvailable"),
        "swap_total_bytes": values.get("SwapTotal"),
        "swap_free_bytes": values.get("SwapFree"),
    }


def collect_disk(path: Path) -> dict:
    usage = shutil.disk_usage(path)
    stats = os.statvfs(path)
    return {
        "path": "/",
        "total_bytes": usage.total,
        "used_bytes": usage.used,
        "free_bytes": usage.free,
        "inodes_free_percent": round(100 * stats.f_favail / stats.f_files, 1)
        if stats.f_files
        else None,
    }


def collect_services() -> dict:
    result = {}
    for name in SERVICES:
        try:
            state = subprocess.run(
                ["systemctl", "is-active", name],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            ).stdout.strip()
        except (OSError, subprocess.TimeoutExpired) as error:
            state = f"unknown ({type(error).__name__})"
        result[name] = state or "unknown"
    return result


CREDENTIAL_VARIABLES = (
    "KALSHI_API_KEY_ID",
    "KALSHI_PRIVATE_KEY_PATH",
    "KALSHI_TRADE_KEY_ID",
    "NOVIG_KEY_ID",
    "PROPHETX_API_KEY",
    "ODDS_API_KEY",
)


def credential_presence(env: list[str]) -> dict[str, bool]:
    """Whether each spend-capable credential variable is non-empty; values are discarded."""

    present = {}
    for entry in env:
        name, _, value = str(entry).partition("=")
        if name in CREDENTIAL_VARIABLES:
            present[name] = bool(value.strip())
    return {name: present.get(name, False) for name in CREDENTIAL_VARIABLES}


def collect_containers() -> list:
    ids = run(["docker", "ps", "-aq"]).split()
    if not ids:
        return []
    rows = []
    for item in json.loads(run(["docker", "inspect", *ids])):
        state = item.get("State") or {}
        labels = (item.get("Config") or {}).get("Labels") or {}
        rows.append(
            {
                "id": (item.get("Id") or "")[:12],
                "name": (item.get("Name") or "").lstrip("/"),
                "service": labels.get("com.docker.compose.service"),
                "state": state.get("Status"),
                "running": bool(state.get("Running")),
                "restart_count": item.get("RestartCount", 0),
                "started_at": state.get("StartedAt"),
                "finished_at": state.get("FinishedAt"),
                "exit_code": state.get("ExitCode"),
                "oom_killed": bool(state.get("OOMKilled")),
                "health": (state.get("Health") or {}).get("Status"),
                # Spend-capable credentials this container can use: presence only, never values.
                "credentials": credential_presence((item.get("Config") or {}).get("Env") or []),
                "secrets_mounted": any(
                    "/secrets" in str(mount.get("Source", "")).rstrip("/")
                    for mount in item.get("Mounts") or []
                ),
            }
        )
    return sorted(rows, key=lambda row: row["name"])


# Kernel out-of-memory kills (2026-12-08). Docker's per-container OOMKilled flag stays set for
# the container's lifetime once any process in it was killed (even a short ``docker exec`` job),
# so it cannot say when or how often. These are the kernel's own records: one event each.
MEMORY_KILLS_FILE = "memory_kills.jsonl"
MEMORY_KILLS_KEEP = 500
_KILLED = re.compile(r"^(\S+) .*Out of memory: Killed process (\d+) \(([^)]*)\).*?anon-rss:(\d+)kB")
_MEMCG = re.compile(r"oom-kill:.*task_memcg=([^,]*),task=[^,]*,pid=(\d+)")


def parse_memory_kills(text: str, names: dict[str, str]) -> list[dict]:
    """``journalctl -k -o short-iso-precise`` lines -> one event per killed process."""

    cgroup_of: dict[str, str] = {}
    events = []
    for line in text.splitlines():
        memcg = _MEMCG.search(line)
        if memcg:
            cgroup_of[memcg.group(2)] = memcg.group(1)
            continue
        killed = _KILLED.search(line)
        if not killed:
            continue
        at, pid, process, rss_kb = killed.groups()
        cgroup = cgroup_of.get(pid, "")
        marker = cgroup.find("docker-")
        container = cgroup[marker + len("docker-") :][:12] if marker >= 0 else None
        events.append(
            {
                "at": at,
                "pid": int(pid),
                "process": process,
                "rss_mb": round(int(rss_kb) / 1024),
                "container": names.get(container, f"container {container}")
                if container
                else "host",
            }
        )
    return events


def collect_memory_kills(ops: Path, names: dict[str, str]) -> dict:
    """New kernel memory kills appended to ``ops/memory_kills.jsonl`` (kept past the journal's
    retention); returns the recorded events, newest last."""

    result = subprocess.run(
        [
            "journalctl", "-k", "--since", "-8 days", "--no-pager", "-o", "short-iso-precise",
            "--grep", "oom-kill:|Out of memory: Killed process",
        ],
        capture_output=True, text=True, timeout=20, check=False,
    )  # fmt: skip
    if result.returncode not in (0, 1):  # 1: no matching lines
        raise RuntimeError(f"journalctl exited {result.returncode}: {result.stderr.strip()[:200]}")
    path = ops / MEMORY_KILLS_FILE
    known = []
    if path.exists():
        for line in path.read_text().splitlines():
            try:
                known.append(json.loads(line))
            except ValueError:
                continue
    seen = {(event.get("at"), event.get("pid")) for event in known}
    fresh = [
        event
        for event in parse_memory_kills(result.stdout, names)
        if (event["at"], event["pid"]) not in seen
    ]
    if fresh:
        known = (known + fresh)[-MEMORY_KILLS_KEEP:]
        write_atomic(path, "".join(json.dumps(event) + "\n" for event in known))
    return {"events": known[-50:], "recorded": len(known)}


def collect_docker_disk(state: dict, now: float) -> dict | None:
    cached = state.get("docker_disk")
    if cached and now - cached.get("at", 0) < DOCKER_DF_EVERY_SECONDS:
        return cached["value"]
    rows = [
        json.loads(line)
        for line in run(["docker", "system", "df", "--format", "{{json .}}"], 60).splitlines()
        if line
    ]
    value = {
        row.get("Type"): {"size": row.get("Size"), "reclaimable": row.get("Reclaimable")}
        for row in rows
    }
    state["docker_disk"] = {"at": now, "value": value}
    return value


def collect_logs() -> dict:
    """Lines the system journal took in the last 5 minutes: a flood is a fault by itself."""

    process = subprocess.Popen(
        ["journalctl", "--since", "-5min", "-q", "-o", "cat", "--no-pager"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        errors="replace",
    )
    lines = errors = 0
    deadline = time.monotonic() + 20
    sample = None
    assert process.stdout is not None
    for line in process.stdout:
        lines += 1
        lowered = line.lower()
        if "no space left" in lowered or " error" in lowered or "failed" in lowered:
            errors += 1
            sample = line.strip()[:200]
        if time.monotonic() > deadline:
            process.kill()
            break
    process.wait(timeout=10)
    return {"window_seconds": 300, "lines": lines, "error_lines": errors, "last_error": sample}


def collect_tls() -> list:
    rows = []
    if not TLS_LIVE.is_dir():
        return rows
    for domain in sorted(path for path in TLS_LIVE.iterdir() if path.is_dir()):
        cert = domain / "cert.pem"
        if not cert.exists():
            continue
        end = run(["openssl", "x509", "-enddate", "-noout", "-in", str(cert)]).strip()
        expires = datetime.strptime(end.split("=", 1)[1], "%b %d %H:%M:%S %Y %Z").replace(
            tzinfo=UTC
        )
        rows.append({"domain": domain.name, "expires_at": iso(expires.timestamp())})
    return rows


def collect_time_sync() -> bool | None:
    out = run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"]).strip()
    return {"yes": True, "no": False}.get(out)


def tree_bytes(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for base, _, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(base, name)).st_size
            except OSError:
                continue
    return total


def file_bytes(path: Path) -> int | None:
    try:
        return path.stat().st_size
    except OSError:
        return None


def collect_storage(root: Path, data: Path) -> dict:
    backups_dir = root / "backups"
    kinds: dict[str, dict] = {}
    if backups_dir.is_dir():
        for entry in backups_dir.iterdir():
            if not entry.is_file():
                continue
            kind = next(
                (
                    k
                    for k in ("research-pre", "runner-state-pre", "source-pre")
                    if entry.name.startswith(k)
                ),
                "other",
            )
            stat = entry.stat()
            row = kinds.setdefault(
                kind, {"kind": kind, "count": 0, "bytes": 0, "newest": None, "newest_at": None}
            )
            row["count"] += 1
            row["bytes"] += stat.st_size
            if row["newest_at"] is None or stat.st_mtime > row["_mtime"]:
                row["_mtime"] = stat.st_mtime
                row["newest"] = entry.name
                row["newest_at"] = iso(stat.st_mtime)
    for row in kinds.values():
        row.pop("_mtime", None)
    return {
        "research_db_bytes": file_bytes(data / "research.db"),
        "research_db_wal_bytes": file_bytes(data / "research.db-wal"),
        "raw_bytes": tree_bytes(data / "raw"),
        "normalized_bytes": tree_bytes(data / "normalized"),
        "derived_bytes": tree_bytes(data / "derived"),
        "backups_bytes": sum(row["bytes"] for row in kinds.values()),
        "backups": sorted(kinds.values(), key=lambda row: row["kind"]),
    }


def read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


# -- main ------------------------------------------------------------------------------------


def snapshot(data: Path, root: Path) -> dict:
    ops = data / "ops"
    state_path = ops / ".host_agent_state.json"
    state = read_json(state_path) or {}
    now = time.time()
    errors: list[str] = []

    def attempt(name, function, *args):
        try:
            return function(*args)
        except Exception as error:  # noqa: BLE001 - a broken collector is data, not a crash
            errors.append(f"{name}: {type(error).__name__}: {error}"[:300])
            return None

    times = cpu_times()
    cpu = attempt("cpu", collect_cpu, state, times) or {}
    ticks = attempt("processes", process_ticks) or {}
    containers = attempt("containers", collect_containers)
    names = {row["id"]: row["name"] for row in containers or []}
    top = (
        attempt(
            "top_processes", collect_top_processes, state, ticks, cpu.get("interval_seconds"), names
        )
        or []
    )

    result = {
        "schema": 1,
        "agent_version": AGENT_VERSION,
        "collected_at": iso(now),
        "host": {
            "hostname": socket.gethostname(),
            "uptime_seconds": round(float(Path("/proc/uptime").read_text().split()[0])),
            "kernel": os.uname().release,
        },
        "cpu": cpu,
        "top_processes": top,
        "memory": attempt("memory", collect_memory),
        "disk": attempt("disk", collect_disk, data),
        "services": attempt("services", collect_services),
        "containers": containers,
        "memory_kills": attempt("memory_kills", collect_memory_kills, ops, names),
        "docker_disk": attempt("docker_disk", collect_docker_disk, state, now),
        "logs": attempt("logs", collect_logs),
        "tls": attempt("tls", collect_tls),
        "time_synchronized": attempt("time_sync", collect_time_sync),
        "reboot_required": Path("/var/run/reboot-required").exists(),
        "storage": attempt("storage", collect_storage, root, data),
        "jobs": {
            "rotation": read_json(ops / "rotation.json"),
            "disk_guard": read_json(ops / "disk_guard.json"),
        },
        "errors": errors,
    }

    state["cpu_times"] = times
    state["process_ticks"] = {key: proc["ticks"] for key, proc in ticks.items()}
    write_atomic(state_path, json.dumps(state))
    return result


def append_history(path: Path, snap: dict) -> None:
    disk = snap.get("disk") or {}
    memory = snap.get("memory") or {}
    cpu = snap.get("cpu") or {}
    storage = snap.get("storage") or {}
    logs = snap.get("logs") or {}
    point = {
        "at": snap["collected_at"],
        "cpu": cpu.get("busy_percent"),
        "iowait": cpu.get("iowait_percent"),
        "load_1": cpu.get("load_1"),
        "mem_available": memory.get("available_bytes"),
        "mem_total": memory.get("total_bytes"),
        "disk_free": disk.get("free_bytes"),
        "disk_total": disk.get("total_bytes"),
        "db": storage.get("research_db_bytes"),
        "log_lines": logs.get("lines"),
    }
    with path.open("a") as handle:
        handle.write(json.dumps(point, separators=(",", ":")) + "\n")
    lines = path.read_text().splitlines()
    if len(lines) > HISTORY_KEEP * 1.1:
        write_atomic(path, "\n".join(lines[-HISTORY_KEEP:]) + "\n")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    snap = snapshot(args.data_dir, args.root)
    ops = args.data_dir / "ops"
    write_atomic(ops / "host.json", json.dumps(snap, indent=1) + "\n")
    append_history(ops / "host_history.jsonl", snap)
    if snap["errors"]:
        print(f"{snap['collected_at']} collector errors: {snap['errors']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
