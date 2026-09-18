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
    config.write_text("limits:\n  owls: 99\n")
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
    with pytest.raises(RuntimeError, match="another runner is active"):
        other.start()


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
