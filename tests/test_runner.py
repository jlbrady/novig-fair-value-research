"""Runner mechanics: persistence across restart, budgeting, backoff and controls."""

import json
import os
import sys
from datetime import UTC, datetime

import pytest

from nfr.budget import BudgetExceeded
from nfr.runner import PersistentBudget, Runner, load_limits


class FakeClock:
    def __init__(self, start: float = 1_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def make_runner(tmp_path, clock, cycle, **overrides) -> Runner:
    options = {
        "limits": {"owls": 10, "kalshi_rest": 10, "websocket": 1},
        "interval_seconds": 30,
        "window_seconds": 10**9,
        "max_cycles": 3,
        "clock": clock,
        "sleeper": clock.sleep,
        "dry_run": True,
        "cycle": cycle,
    }
    options.update(overrides)
    return Runner(tmp_path, **options)


def test_budget_survives_restart_and_reserves_before_use(tmp_path):
    clock = FakeClock()
    path = tmp_path / "budget.json"
    budget = PersistentBudget(path, {"owls": 2}, 3600, clock=clock)
    assert budget.reserve("owls") == 1

    # A crash immediately after the attempt must be visible to the next process.
    restarted = PersistentBudget(path, {"owls": 2}, 3600, clock=clock)
    assert restarted.spent["owls"] == 1
    restarted.reserve("owls")
    with pytest.raises(BudgetExceeded, match="owls"):
        restarted.reserve("owls")
    assert PersistentBudget(path, {"owls": 2}, 3600, clock=clock).exhausted()


def test_budget_window_rolls_over_and_keeps_lifetime_total(tmp_path):
    clock = FakeClock()
    budget = PersistentBudget(tmp_path / "b.json", {"owls": 1}, 60, clock=clock)
    budget.reserve("owls")
    with pytest.raises(BudgetExceeded):
        budget.reserve("owls")
    clock.sleep(61)
    assert budget.reserve("owls") == 1
    assert budget.rollovers == 1
    assert budget.snapshot()["total_reserved"]["owls"] == 2


def test_budget_ledger_refuses_a_different_limit_set(tmp_path):
    clock = FakeClock()
    PersistentBudget(tmp_path / "b.json", {"owls": 2}, 3600, clock=clock)
    with pytest.raises(ValueError, match="refusing to reinterpret"):
        PersistentBudget(tmp_path / "b.json", {"owls": 3}, 3600, clock=clock)


def test_deliberate_limit_migration_preserves_window_spend_and_totals(tmp_path):
    clock = FakeClock()
    path = tmp_path / "b.json"
    budget = PersistentBudget(path, {"owls": 30, "kalshi_rest": 40}, 3600, clock=clock)
    budget.reserve_amount("owls", 7)
    budget.reserve_amount("kalshi_rest", 3)
    original_window = budget.window_started_at

    migrated = PersistentBudget(
        path,
        {"owls": 2_160, "kalshi_rest": 7_200},
        3600,
        clock=clock,
        migrate_limits=True,
    )

    assert migrated.window_started_at == original_window
    assert migrated.spent == {"owls": 7, "kalshi_rest": 3}
    assert migrated.snapshot()["total_reserved"] == {"owls": 7, "kalshi_rest": 3}
    assert migrated.snapshot()["migrated_from_limits"] == {"owls": 30, "kalshi_rest": 40}
    assert migrated.remaining() == {"owls": 2_153, "kalshi_rest": 7_197}

    reloaded = PersistentBudget(
        path,
        {"owls": 2_160, "kalshi_rest": 7_200},
        3600,
        clock=clock,
        migrate_limits=True,
    )
    assert reloaded.snapshot()["migrated_from_limits"] == {
        "owls": 30,
        "kalshi_rest": 40,
    }


def test_budget_can_reserve_a_worker_block_and_refund_the_unused_part(tmp_path):
    clock = FakeClock()
    budget = PersistentBudget(tmp_path / "b.json", {"owls": 5, "kalshi_rest": 5}, 3600, clock=clock)

    budget.reserve_amount("owls", 4)
    budget.reserve_amount("kalshi_rest", 3)
    budget.refund("owls", 2)
    budget.refund("kalshi_rest", 1)

    assert budget.spent == {"owls": 2, "kalshi_rest": 2}
    assert budget.remaining() == {"owls": 3, "kalshi_rest": 3}
    assert budget.snapshot()["total_reserved"] == {"owls": 4, "kalshi_rest": 3}


def test_authorized_limits_may_be_lowered_but_not_raised(tmp_path):
    config = tmp_path / "runner.yaml"
    config.write_text("limits:\n  owls: 2221\n")  # one above the authorized 2,220
    with pytest.raises(ValueError, match="exceeds the authorized"):
        load_limits(config)
    config.write_text("limits:\n  owls: 5\n  unknown_line: 1\n")
    with pytest.raises(ValueError, match="unknown budget line"):
        load_limits(config)
    config.write_text("limits:\n  owls: 5\n")
    assert load_limits(config)["owls"] == 5


def test_runner_runs_planned_cycles_and_writes_a_heartbeat(tmp_path):
    clock = FakeClock()
    seen = []

    def cycle(key, residual):
        seen.append((key, residual))
        return {"rows": 1}

    status = make_runner(tmp_path, clock, cycle).run()
    assert status["status"] == "completed"
    assert status["cycles_completed"] == 3
    assert len(seen) == 3
    heartbeat = json.loads((tmp_path / "runner" / "dryrun" / "heartbeat.json").read_text())
    assert heartbeat["cycles_completed"] == 3
    assert heartbeat["budget_remaining"]["owls"] == 10
    assert status["stop_requested"] is False


def test_cycles_are_paced_from_the_previous_cycle_start(tmp_path):
    clock = FakeClock()
    starts = []

    def cycle(_key, _residual):
        starts.append(clock.now)
        clock.sleep(20)
        return {"rows": 1}

    status = make_runner(tmp_path, clock, cycle, interval_seconds=60, max_cycles=2).run()

    assert status["status"] == "completed"
    assert starts == [1_000.0, 1_060.0]


def test_stop_request_halts_the_loop(tmp_path):
    clock = FakeClock()
    holder = {}

    def cycle(key, residual):
        holder["runner"].request_stop("test")
        return {}

    holder["runner"] = make_runner(tmp_path, clock, cycle, max_cycles=5)
    status = holder["runner"].run()
    assert status["status"] == "stopped"
    assert status["cycles_completed"] == 1


def test_budget_exhaustion_stops_the_run(tmp_path):
    clock = FakeClock()
    runner = Runner(
        tmp_path,
        limits={"owls": 2, "kalshi_rest": 0, "websocket": 0},
        interval_seconds=10,
        window_seconds=10**9,
        max_cycles=None,
        clock=clock,
        sleeper=clock.sleep,
        dry_run=True,
    )
    runner.cycle = runner.offline_cycle
    status = runner.run()
    assert status["status"] == "budget_exhausted"
    assert status["cycles_completed"] == 2
    assert status["budget"]["spent"]["owls"] == 2


def test_supervised_runner_waits_for_the_next_budget_window(tmp_path):
    clock = FakeClock()
    runner = Runner(
        tmp_path,
        limits={"owls": 1, "kalshi_rest": 0, "websocket": 0},
        interval_seconds=10,
        window_seconds=60,
        max_cycles=3,
        supervise=True,
        clock=clock,
        sleeper=clock.sleep,
        dry_run=True,
    )
    runner.cycle = runner.offline_cycle

    status = runner.run()

    assert status["status"] == "completed"
    assert status["cycles_completed"] == 3
    assert status["budget"]["rollovers"] == 2
    assert status["budget"]["spent"]["owls"] == 1


def test_waiting_status_exposes_provider_remaining_and_next_scan(tmp_path):
    clock = FakeClock()
    runner = make_runner(tmp_path, clock, lambda _key, _residual: {"ok": True})
    runner._set_wait("interval", clock.now + 60)
    runner._write_state()
    status = runner.status()
    heartbeat = json.loads((tmp_path / "runner" / "dryrun" / "heartbeat.json").read_text())

    assert status["next_eligible_scan_at"] is not None
    assert heartbeat["waiting"]["reason"] == "interval"
    assert heartbeat["next_eligible_scan_at"] is not None
    assert heartbeat["remaining_allowance"]["owls"] == 10


def test_supervised_runner_waits_when_the_next_worker_block_does_not_fit(tmp_path):
    clock = FakeClock()
    calls = 0

    def cycle(_key, _residual):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise BudgetExceeded("kalshi_rest has 18 remaining but the worker requested 36")
        return {"ok": True}

    runner = make_runner(
        tmp_path,
        clock,
        cycle,
        max_cycles=1,
        supervise=True,
        window_seconds=60,
    )

    status = runner.run()

    assert status["status"] == "completed"
    assert status["cycles_completed"] == 1
    assert status["cycles_failed"] == 0
    assert status["budget"]["rollovers"] == 1


def test_restart_does_not_forget_spent_budget(tmp_path):
    clock = FakeClock()
    options = {
        "limits": {"owls": 3, "kalshi_rest": 0, "websocket": 0},
        "interval_seconds": 10,
        "window_seconds": 10**9,
        "max_cycles": None,
        "clock": clock,
        "sleeper": clock.sleep,
        "dry_run": True,
    }
    first = Runner(tmp_path, **options)
    first.cycle = first.offline_cycle
    assert first.run()["cycles_completed"] == 3

    restarted = Runner(tmp_path, **options)
    restarted.cycle = restarted.offline_cycle
    status = restarted.run()
    assert status["status"] == "budget_exhausted"
    assert status["cycles_completed"] == 3
    assert status["budget"]["spent"]["owls"] == 3


def test_consecutive_failures_back_off_and_stay_bounded(tmp_path):
    clock = FakeClock()

    def cycle(key, residual):
        raise RuntimeError("provider down")

    runner = make_runner(
        tmp_path,
        clock,
        cycle,
        max_cycles=3,
        interval_seconds=0,
        backoff_base_seconds=5,
        backoff_max_seconds=100,
    )
    started = clock.now
    status = runner.run()
    assert status["cycles_failed"] == 3
    assert status["cycles_completed"] == 0
    assert clock.now - started == 15  # 5s then 10s, no sleep after the final attempt
    assert status["recent_cycles"][-1]["error"].startswith("RuntimeError: provider down")


def test_worker_cycle_reconciles_reported_attempts_into_the_persistent_budget(tmp_path):
    clock = FakeClock()
    runner = make_runner(
        tmp_path,
        clock,
        None,
        limits={"owls": 5, "kalshi_rest": 5, "websocket": 1},
        max_cycles=1,
    )
    runner.cycle = runner.worker_cycle(
        [
            sys.executable,
            "-c",
            ("import json; print(json.dumps({'request_attempts': {'owls': 2, 'kalshi_rest': 1}}))"),
        ]
    )

    status = runner.run()

    assert status["cycles_completed"] == 1
    assert status["budget"]["spent"] == {"owls": 2, "kalshi_rest": 1, "websocket": 0}


def test_a_worker_reporting_a_failed_step_is_a_failed_cycle_with_its_usage_refunded(tmp_path):
    # Bug hunt H2: a cycle whose store or settlement step failed used to count as a success.
    clock = FakeClock()
    runner = make_runner(
        tmp_path,
        clock,
        None,
        limits={"owls": 5, "kalshi_rest": 5, "websocket": 1},
        max_cycles=1,
    )
    report = {
        "requests_used": {"owls": 2, "kalshi_rest": 1},
        "cycle_ok": False,
        "step_errors": [{"step": "persist", "error": "OperationalError: database is locked"}],
    }
    runner.cycle = runner.worker_cycle(
        [sys.executable, "-c", f"import json; print(json.dumps({report!r}))"]
    )

    status = runner.run()

    assert status["cycles_failed"] == 1 and status["cycles_completed"] == 0
    assert "failed steps: persist" in status["recent_cycles"][-1]["error"]
    assert status["budget"]["spent"] == {"owls": 2, "kalshi_rest": 1, "websocket": 0}


def test_worker_failure_keeps_the_reservation_instead_of_undercounting(tmp_path):
    clock = FakeClock()
    runner = make_runner(
        tmp_path,
        clock,
        None,
        limits={"owls": 5, "kalshi_rest": 5, "websocket": 1},
        max_cycles=1,
    )
    runner.cycle = runner.worker_cycle([sys.executable, "-c", "raise SystemExit(3)"])

    status = runner.run()

    assert status["cycles_failed"] == 1
    assert status["budget"]["spent"] == {"owls": 5, "kalshi_rest": 5, "websocket": 0}


def test_worker_heartbeat_advances_during_a_long_child(tmp_path, monkeypatch):
    runner = Runner(
        tmp_path,
        limits={"owls": 1, "kalshi_rest": 0, "websocket": 0},
        heartbeat_interval_seconds=0.05,
        dry_run=True,
    )
    runner.start()
    calls = 0
    original = runner._write_heartbeat

    def counted():
        nonlocal calls
        calls += 1
        original()

    monkeypatch.setattr(runner, "_write_heartbeat", counted)
    returncode, _stdout, _stderr = runner._run_worker_process(
        [sys.executable, "-c", "import time; time.sleep(0.2)"],
        None,
        None,
    )

    assert returncode == 0
    assert calls >= 1


def test_second_runner_is_refused_while_another_process_is_active(tmp_path):
    clock = FakeClock()
    runner = make_runner(tmp_path, clock, lambda key, residual: {})
    runner.start()
    state_path = tmp_path / "runner" / "dryrun" / "state.json"
    state = json.loads(state_path.read_text())
    state["status"] = "running"
    state["pid"] = 1  # a live process we are not allowed to signal
    state_path.write_text(json.dumps(state))

    other = make_runner(tmp_path, clock, lambda key, residual: {})
    with pytest.raises(RuntimeError, match="another runner"):
        other.start()


def test_second_runner_is_refused_while_the_first_waits_between_cycles(tmp_path):
    # Bug hunt H8: the status check passed whenever the live runner was "waiting_interval"
    # (most of every minute); the kernel lock refuses the second runner regardless.
    clock = FakeClock()
    first = make_runner(tmp_path, clock, lambda key, residual: {})
    first.start()
    first.state["status"] = "waiting_interval"
    first._write_state()

    with pytest.raises(RuntimeError, match="runner lock"):
        make_runner(tmp_path, clock, lambda key, residual: {}).start()
    first.release_lock()
    assert make_runner(tmp_path, clock, lambda key, residual: {}).start()["status"] == "running"


def test_recreated_container_instance_recovers_a_stale_pid_one(tmp_path):
    clock = FakeClock()
    runner = make_runner(tmp_path, clock, lambda key, residual: {})
    runner.start()
    state_path = tmp_path / "runner" / "dryrun" / "state.json"
    state = json.loads(state_path.read_text())
    state["status"] = "running"
    state["pid"] = 1
    state["instance_id"] = "old-container-instance"
    state_path.write_text(json.dumps(state))
    runner.release_lock()  # the old container's process is gone, and its lock with it

    replacement = make_runner(tmp_path, clock, lambda key, residual: {})
    started = replacement.start()

    assert started["instance_id"] == replacement.instance_id


def test_stale_running_state_is_recovered(tmp_path):
    clock = FakeClock()
    runner = make_runner(tmp_path, clock, lambda key, residual: {})
    runner.state["status"] = "running"
    runner.state["pid"] = 999_999
    runner._write_state()

    status = make_runner(tmp_path, clock, lambda key, residual: {}).start()
    assert status["status"] == "running"
    assert status["pid"] == os.getpid()


def test_last_success_is_recorded_and_a_quiet_live_run_reads_as_stale(tmp_path):
    clock = FakeClock()
    runner = make_runner(
        tmp_path, clock, lambda key, residual: {}, max_cycles=1, stale_after_seconds=60
    )
    status = runner.run()
    assert status["last_success_at"] is not None
    assert status["heartbeat_age_seconds"] == 0
    assert status["stale"] is False  # a finished run is not stale

    def stamp(seconds_ago: float) -> str:
        moment = datetime.fromtimestamp(clock.now - seconds_ago, tz=UTC)
        return moment.isoformat().replace("+00:00", "Z")

    runner.state["status"] = "running"
    runner.state["last_heartbeat_at"] = stamp(0)
    assert runner.stale() is False

    runner.state["last_heartbeat_at"] = stamp(120)
    assert runner.stale() is True
    assert runner.status()["stale"] is True

    runner.state["last_heartbeat_at"] = None
    assert runner.stale() is True  # a live run with no heartbeat is not trustworthy


def test_a_runner_that_dies_while_waiting_reads_as_stale(tmp_path):
    # Bug hunt H11: only "running" could go stale, so a container killed between cycles
    # (waiting_interval) or during a budget wait looked healthy forever.
    from nfr.runner import read_status

    clock = FakeClock()
    runner = make_runner(tmp_path, clock, lambda key, residual: {}, stale_after_seconds=60)
    runner.start()
    runner.state["status"] = "waiting_interval"
    runner._write_state()
    root = tmp_path / "runner" / "dryrun"
    updated = json.loads((root / "heartbeat.json").read_text())["updated_at"]
    moment = datetime.fromisoformat(updated).timestamp()

    assert runner.stale() is False
    # read_status reads data/runner/live; point it at the dry-run files for the check
    live = tmp_path / "live-root" / "runner" / "live"
    live.mkdir(parents=True)
    for name in ("heartbeat.json", "state.json"):
        (live / name).write_text((root / name).read_text())
    assert read_status(tmp_path / "live-root", now=moment + 30)["stale"] is False
    assert read_status(tmp_path / "live-root", now=moment + 3600)["stale"] is True
    runner.release_lock()


def test_waits_keep_the_heartbeat_fresh(tmp_path):
    clock = FakeClock()
    runner = make_runner(tmp_path, clock, lambda key, residual: {}, stale_after_seconds=60)
    runner.heartbeat_interval_seconds = 5
    writes = []
    runner._write_heartbeat = lambda: writes.append(clock.now)
    runner.sleeper = lambda seconds: setattr(clock, "now", clock.now + seconds)

    assert runner._sleep(20)
    assert len(writes) == 3  # at 5, 10 and 15 s; the caller writes state after the wait


# -- pre-started workers (reaction-time work, 2026-12-05) -----------------------------------

GO_WORKER = r"""
import json, os, sys, time
log = sys.argv[1]
def note(event):
    with open(log, "a") as f:
        f.write(f"{os.getpid()} {event} {time.time()}\n")
note("started")
if os.environ.get("NFR_WORKER_WAIT_FOR_GO") == "1":
    if sys.stdin.readline().strip() != "go":
        note("no-go")
        sys.exit(0)
note("requests")  # stands in for the cycle's provider requests
print(json.dumps({"request_attempts": {"owls": 1, "kalshi_rest": 1}}))
"""


def _events(log):
    rows = [line.split() for line in log.read_text().splitlines()]
    by_pid: dict[str, list[str]] = {}
    for pid, event, _at in rows:
        by_pid.setdefault(pid, []).append(event)
    return by_pid


def test_a_prewarmed_worker_runs_only_after_go_and_the_spare_one_is_killed(tmp_path):
    clock = FakeClock()
    runner = make_runner(
        tmp_path,
        clock,
        None,
        limits={"owls": 5, "kalshi_rest": 5, "websocket": 1},
        max_cycles=2,
    )
    log = tmp_path / "worker.log"
    runner.cycle = runner.worker_cycle([sys.executable, "-c", GO_WORKER, str(log)], prewarm=True)

    status = runner.run()

    assert status["cycles_completed"] == 2
    assert status["budget"]["spent"] == {"owls": 2, "kalshi_rest": 2, "websocket": 0}
    events = list(_events(log).values())
    # Cycle 1 started fresh, cycle 2 used the worker pre-started after cycle 1, and the one
    # pre-started after cycle 2 was never sent "go": it made no request and was ended.
    assert events[0] == ["started", "requests"]
    assert events[1] == ["started", "requests"]
    # (It may be killed before it even logs that it started.)
    assert all("requests" not in later for later in events[2:]) and len(events) <= 3
    assert runner._prewarmed is None


def test_a_prewarmed_worker_that_died_is_replaced_by_a_fresh_one(tmp_path):
    runner = Runner(
        tmp_path,
        limits={"owls": 1, "kalshi_rest": 0, "websocket": 0},
        dry_run=True,
    )
    dead = runner._spawn_worker([sys.executable, "-c", "pass"], None, go=True)
    dead.wait()
    runner._prewarmed = dead
    assert runner._take_prewarmed() is None
    log = tmp_path / "worker.log"
    returncode, stdout, _ = runner._run_worker_process(
        [sys.executable, "-c", GO_WORKER, str(log)], None, None, go=True
    )
    assert returncode == 0 and "request_attempts" in stdout
    assert list(_events(log).values()) == [["started", "requests"]]


def test_without_prewarm_no_worker_is_started_ahead(tmp_path):
    clock = FakeClock()
    runner = make_runner(
        tmp_path,
        clock,
        None,
        limits={"owls": 5, "kalshi_rest": 5, "websocket": 1},
        max_cycles=1,
    )
    log = tmp_path / "worker.log"
    runner.cycle = runner.worker_cycle([sys.executable, "-c", GO_WORKER, str(log)])
    assert runner.run()["cycles_completed"] == 1
    assert list(_events(log).values()) == [["started", "requests"]]


def test_the_kalshi_ceiling_covers_a_full_window_of_cycles_at_the_per_cycle_cap():
    # 2026-12-05: 7,200 ran out ~4 h into a window and the runner stopped scanning.
    from nfr.runner import (
        AUTHORIZED_LIMITS,
        DEFAULT_INTERVAL_SECONDS,
        DEFAULT_KALSHI_REST_PER_CYCLE,
        DEFAULT_OWLS_PER_CYCLE,
        DEFAULT_WINDOW_SECONDS,
    )

    cycles = DEFAULT_WINDOW_SECONDS // DEFAULT_INTERVAL_SECONDS
    assert AUTHORIZED_LIMITS["kalshi_rest"] >= DEFAULT_KALSHI_REST_PER_CYCLE * cycles
    assert AUTHORIZED_LIMITS["owls"] >= DEFAULT_OWLS_PER_CYCLE * cycles
