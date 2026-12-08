"""scripts/host_agent.py: the pure parts (deltas, history trimming, storage summary)."""

from __future__ import annotations

import json

from scripts import host_agent


def test_cpu_and_process_shares_come_from_deltas_between_runs():
    state = {"cpu_times": {"user": 100, "nice": 0, "system": 0, "idle": 100, "iowait": 0}}
    now = {"user": 180, "nice": 0, "system": 20, "idle": 100, "iowait": 0}
    cpu = host_agent.collect_cpu(state, now)
    assert cpu["busy_percent"] == 100.0  # 100 busy ticks, no idle

    state = {"process_ticks": {"1:5": 100, "2:9": 10}}
    procs = {
        "1:5": {
            "pid": 1,
            "name": "rsyslogd",
            "ticks": 100 + 50 * host_agent.CLK_TCK // 10,
            "rss_bytes": 1,
        },
        "2:9": {"pid": 2, "name": "python", "ticks": 10, "rss_bytes": 1},  # idle: omitted
        "3:1": {"pid": 3, "name": "new", "ticks": 999, "rss_bytes": 1},  # no baseline: omitted
    }
    top = host_agent.collect_top_processes(state, procs, interval=10.0, names={})
    assert [row["name"] for row in top] == ["rsyslogd"]
    assert top[0]["cpu_percent"] > 0


def test_history_is_trimmed(tmp_path, monkeypatch):
    monkeypatch.setattr(host_agent, "HISTORY_KEEP", 10)
    path = tmp_path / "host_history.jsonl"
    snap = {
        "collected_at": "2026-12-01T00:00:00Z",
        "disk": {"free_bytes": 5},
        "cpu": {"busy_percent": 1},
    }
    for _ in range(25):
        host_agent.append_history(path, snap)
    lines = path.read_text().splitlines()
    assert 10 <= len(lines) <= 11
    assert json.loads(lines[-1])["disk_free"] == 5


def test_storage_groups_backups_by_kind(tmp_path):
    data = tmp_path / "data"
    (data / "raw").mkdir(parents=True)
    (data / "raw" / "a.jsonl").write_bytes(b"x" * 10)
    (data / "research.db").write_bytes(b"x" * 7)
    backups = tmp_path / "backups"
    backups.mkdir()
    (backups / "research-pre-aaa-1.db.gz").write_bytes(b"x" * 3)
    (backups / "research-pre-bbb-2.db.gz").write_bytes(b"x" * 4)
    (backups / "source-pre-aaa-1.tar.gz").write_bytes(b"x")
    storage = host_agent.collect_storage(tmp_path, data)
    assert storage["raw_bytes"] == 10 and storage["research_db_bytes"] == 7
    kinds = {row["kind"]: row for row in storage["backups"]}
    assert kinds["research-pre"]["count"] == 2 and kinds["research-pre"]["bytes"] == 7
    assert storage["backups_bytes"] == 8


KERNEL = """\
2026-12-08T06:50:45.318000+00:00 droplet kernel: oom-kill:constraint=CONSTRAINT_NONE,nodemask=(null),cpuset=init.scope,mems_allowed=0,global_oom,task_memcg=/system.slice/docker-2b7ca0b0f0ae267def3cd241309eba26b2.scope,task=python,pid=580423,uid=0
2026-12-08T06:50:45.318521+00:00 droplet kernel: Out of memory: Killed process 580423 (python) total-vm:816912kB, anon-rss:783360kB, file-rss:128kB, shmem-rss:0kB, UID:0 pgtables:1644kB oom_score_adj:0
2026-12-02T16:04:38.266603+00:00 droplet kernel: Out of memory: Killed process 137518 (python3) total-vm:1054248kB, anon-rss:1031552kB, file-rss:2304kB
"""


def test_memory_kills_are_parsed_per_process_with_their_container():
    events = host_agent.parse_memory_kills(KERNEL, {"2b7ca0b0f0ae": "sillysportsdash-runner-1"})
    assert events == [
        {
            "at": "2026-12-08T06:50:45.318521+00:00",
            "pid": 580423,
            "process": "python",
            "rss_mb": 765,
            "container": "sillysportsdash-runner-1",
        },
        {
            "at": "2026-12-02T16:04:38.266603+00:00",
            "pid": 137518,
            "process": "python3",
            "rss_mb": 1007,
            "container": "host",
        },
    ]


def test_memory_kills_are_recorded_once_and_kept_past_the_journal(tmp_path, monkeypatch):
    class Done:
        returncode, stdout, stderr = 0, KERNEL, ""

    monkeypatch.setattr(host_agent.subprocess, "run", lambda *a, **k: Done())
    first = host_agent.collect_memory_kills(tmp_path, {})
    again = host_agent.collect_memory_kills(tmp_path, {})
    assert first["recorded"] == again["recorded"] == 2
    Done.stdout, Done.returncode = "", 1  # journal rotated: no lines, exit 1
    assert host_agent.collect_memory_kills(tmp_path, {})["recorded"] == 2
