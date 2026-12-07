"""Restartable, budget-controlled research cycles ("in perpetuity").

This is the scheduling and governance layer for continuous research, not the research
itself. A *cycle* is bounded work — one slate window of discovery, exact matching, fair
value, execution-cost assessment, candidate/rejection recording, paper execution and
settlement — supplied by the caller. The runner:

* runs a bounded or unlimited number of cycles on an interval, as an ordinary restartable
  application rather than a resident agent;
* reserves every external attempt in a *persistent* ledger **before** the attempt happens,
  so a crash can over-count but never under-count, and a restart resumes the same budget;
* rate-limits cycles, backs off exponentially on failure, prevents duplicate windows,
  writes a heartbeat, and honours an explicit stop flag;
* records what it did so ``runner-status`` can explain the current state.

The provider plan allows 300,000 Owls REST requests per month (400/minute) and Kalshi
public REST reads at no more than 12 requests/second aggregate (exception, owner 2026-12-05:
the census worker's ~17 series listings run in parallel, paced against Kalshi's read token
bucket; research.board_census). The scheduler checks every
minute and each cycle is capped at six rotated Owls league reads, which stays below the
monthly average even if every minute runs. ``config/runner.yaml`` may lower the six-hour
ceiling; a higher number is refused. There is no live order path here — paper only.
"""

from __future__ import annotations

import fcntl
import json
import os
import socket
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from nfr.budget import BudgetExceeded

# Kalshi REST: 40 reads per cycle (--rest-limit) x 360 cycles per six-hour window. It was 7,200
# (20/cycle), but a cycle now reads ~17 listings plus ~12 settlement markets (27-33 in all):
# 7,200 ran out ~4 h into a window and the runner stopped scanning until the window renewed
# (2026-12-05 06:00-06:50 UTC). Owner-requested fix 2026-12-05. Kalshi's own read limit is far
# higher (a 600-token bucket refilling at 200 tokens/s; research.board_census paces listings
# against it), so this ceiling only bounds our own usage.
# Owls: each cycle reserves 6 reads (--owls-limit 6). 2,160 (6 x 360 one-minute cycles) left no
# slack: the window ran dry in its last minute and the runner paused all scanning until it
# renewed (2026-12-07 06:51:10, reset 06:51:48 UTC; every window). 2,220 = 370 cycles' worth
# (owner, 2026-12-07): about 275k a month at most of the 300k plan, and the monthly guard
# (below 9,000 left, one read per cycle) still protects the month.
AUTHORIZED_LIMITS: dict[str, int] = {"owls": 2_220, "kalshi_rest": 14_400, "websocket": 1}
# Paper-only venues (docs/VENUE_VERIFICATION_NOVIG_PROPHETX.md): a budget line exists only when
# the runner is started with ``--venues``, so a runner without it keeps exactly the lines above.
# Novig public reads: 7,200 per 6 h window = 20 per minute (about one read every 3 s; Novig
# publishes no number for its public edge limit). Workers declare --novig-limit (e.g. 20).
VENUE_LIMITS: dict[str, int] = {"novig_rest": 7_200}
DEFAULT_INTERVAL_SECONDS = 60
# Pre-started workers (``worker_cycle(prewarm=True)``): with this set, a worker that supports it
# finishes its imports, then blocks until it reads "go" on stdin before doing anything else.
WORKER_GO_ENV = "NFR_WORKER_WAIT_FOR_GO"
DEFAULT_WINDOW_SECONDS = 6 * 3600
OWLS_MONTHLY_ALLOWANCE = 300_000
OWLS_PER_MINUTE_ALLOWANCE = 400
KALSHI_REST_PER_SECOND_ALLOWANCE = 12
DEFAULT_OWLS_PER_CYCLE = 6
DEFAULT_KALSHI_REST_PER_CYCLE = 40
DEFAULT_STALE_AFTER_SECONDS = 600.0
DEFAULT_HEARTBEAT_INTERVAL_SECONDS = 30.0
# Statuses in which no process is expected to be alive; every other status claims a live
# runner and goes stale when its heartbeat stops (bug hunt H11).
TERMINAL_STATUSES = frozenset({"stopped", "completed", "budget_exhausted", "never_started"})
BACKOFF_BASE_SECONDS = 5
BACKOFF_MAX_SECONDS = 900
MAX_RECORDED_CYCLES = 20

__all__ = [
    "AUTHORIZED_LIMITS",
    "DEFAULT_INTERVAL_SECONDS",
    "DEFAULT_KALSHI_REST_PER_CYCLE",
    "DEFAULT_OWLS_PER_CYCLE",
    "KALSHI_REST_PER_SECOND_ALLOWANCE",
    "OWLS_MONTHLY_ALLOWANCE",
    "OWLS_PER_MINUTE_ALLOWANCE",
    "BudgetExceeded",
    "PersistentBudget",
    "Runner",
    "load_limits",
]


def _iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, tz=UTC).isoformat().replace("+00:00", "Z")


def _pid_alive(pid: int) -> bool:
    """True when the process exists and we are allowed to signal it."""

    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def load_limits(config_path: Path, venues: Sequence[str] = ()) -> dict[str, int]:
    """Return the authorized attempt limits, optionally lowered by configuration.

    ``venues`` adds each paper-only venue's own line (``<venue>_rest``) from ``VENUE_LIMITS``.
    """

    limits = dict(AUTHORIZED_LIMITS)
    for venue in venues:
        key = f"{venue}_rest"
        if key not in VENUE_LIMITS:
            raise ValueError(f"unknown venue {venue!r}")
        limits[key] = VENUE_LIMITS[key]
    if not Path(config_path).exists():
        return limits
    import yaml

    raw = yaml.safe_load(Path(config_path).read_text()) or {}
    for key, value in (raw.get("limits") or {}).items():
        if key not in limits:
            raise ValueError(f"unknown budget line {key!r}")
        ceiling = {**AUTHORIZED_LIMITS, **VENUE_LIMITS}[key]
        if int(value) > ceiling:
            raise ValueError(f"{key} limit {value} exceeds the authorized {ceiling}")
        limits[key] = max(0, int(value))
    return limits


class PersistentBudget:
    """Attempt budget whose consumption survives a restart.

    ``reserve`` writes the ledger before returning, so the money is accounted for even if
    the process dies immediately afterwards. The window rolls on a fixed period; rolling
    resets consumption only, never the ledger's history of what was spent.
    """

    def __init__(
        self,
        path: Path,
        limits: Mapping[str, int],
        window_seconds: int = DEFAULT_WINDOW_SECONDS,
        clock: Callable[[], float] = time.time,
        migrate_limits: bool = False,
    ) -> None:
        if window_seconds <= 0:
            raise ValueError("window must be positive")
        if any(int(limit) < 0 for limit in limits.values()):
            raise ValueError("limits must not be negative")
        self.path = Path(path)
        self.limits = {key: int(value) for key, value in limits.items()}
        self.window_seconds = int(window_seconds)
        self.clock = clock
        self.window_started_at = self.clock()
        self.spent: dict[str, int] = dict.fromkeys(self.limits, 0)
        self.rollovers = 0
        self._total_reserved: dict[str, int] = dict.fromkeys(self.limits, 0)
        self.migrate_limits = migrate_limits
        self.migrated_from: dict[str, int] | None = None
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            self._persist()
            return
        payload = json.loads(self.path.read_text())
        self.window_started_at = float(payload.get("window_started_at", self.clock()))
        self.rollovers = int(payload.get("rollovers", 0))
        recorded = payload.get("limits") or {}
        if recorded and {k: int(v) for k, v in recorded.items()} != self.limits:
            if not self.migrate_limits:
                raise ValueError(
                    "budget ledger was written with different limits; refusing to reinterpret it"
                )
            # A deliberate configuration change is a new ceiling, not new spend. The
            # exact window, current spend and lifetime totals are retained below.
            self.migrated_from = {key: int(value) for key, value in recorded.items()}
        elif isinstance(payload.get("migrated_from_limits"), dict):
            self.migrated_from = {
                key: int(value) for key, value in payload["migrated_from_limits"].items()
            }
        spent = payload.get("spent") or {}
        self.spent = {key: int(spent.get(key, 0)) for key in self.limits}
        totals = payload.get("total_reserved") or {}
        self._total_reserved = {key: int(totals.get(key, self.spent[key])) for key in self.limits}
        if self.migrated_from is not None:
            self._persist()

    def _persist(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "window_started_at": self.window_started_at,
            "window_seconds": self.window_seconds,
            "rollovers": self.rollovers,
            "limits": self.limits,
            "spent": self.spent,
            "total_reserved": self._total_reserved,
            "updated_at": _iso(self.clock()),
        }
        if self.migrated_from is not None:
            payload["migrated_from_limits"] = self.migrated_from
        _write_atomic(self.path, json.dumps(payload, indent=2, sort_keys=True) + "\n")

    def roll(self) -> bool:
        """Start a new window when the period has elapsed; returns True if it rolled."""

        if self.clock() - self.window_started_at < self.window_seconds:
            return False
        self.window_started_at = self.clock()
        self.spent = dict.fromkeys(self.limits, 0)
        self.rollovers += 1
        self._persist()
        return True

    def reserve(self, provider: str) -> int:
        """Consume one attempt. Raises before returning if the budget is exhausted."""

        self.reserve_amount(provider, 1)
        return self.spent[provider]

    def reserve_amount(self, provider: str, amount: int) -> int:
        """Reserve a bounded block of attempts before a worker starts.

        A crash leaves the whole block consumed. The runner refunds the unused portion only
        after the worker reports what it actually attempted, so the ledger can over-count
        but never under-count.
        """

        if provider not in self.limits:
            raise KeyError(f"unknown budget line {provider!r}")
        amount = int(amount)
        if amount < 0:
            raise ValueError("reservation must not be negative")
        self.roll()
        if self.spent[provider] + amount > self.limits[provider]:
            raise BudgetExceeded(f"{provider} attempt budget exhausted for this window")
        self.spent[provider] += amount
        self._total_reserved[provider] += amount
        self._persist()
        return self.spent[provider]

    def refund(self, provider: str, amount: int) -> None:
        """Return a reservation that the worker provably did not use."""

        if provider not in self.limits:
            raise KeyError(f"unknown budget line {provider!r}")
        amount = int(amount)
        if amount < 0 or amount > self.spent[provider]:
            raise ValueError("refund must be between zero and the current spend")
        if amount:
            self.spent[provider] -= amount
            self._persist()

    def remaining(self) -> dict[str, int]:
        return {key: self.limits[key] - self.spent[key] for key in self.limits}

    def seconds_until_roll(self) -> float:
        """Seconds until the next budget window; zero means it is already due."""

        return max(0.0, self.window_started_at + self.window_seconds - self.clock())

    def exhausted(self) -> bool:
        return all(value <= 0 for value in self.remaining().values())

    def snapshot(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "window_started_at": _iso(self.window_started_at),
            "window_seconds": self.window_seconds,
            "rollovers": self.rollovers,
            "limits": dict(self.limits),
            "spent": dict(self.spent),
            "remaining": self.remaining(),
            "total_reserved": dict(self._total_reserved),
            "migrated_from_limits": self.migrated_from,
        }


@dataclass
class CycleOutcome:
    window_key: str
    ok: bool
    detail: dict[str, Any]
    error: str | None = None
    started_at: float = 0.0
    finished_at: float = 0.0
    skipped: str | None = None

    def as_record(self) -> dict[str, Any]:
        record: dict[str, Any] = {
            "window_key": self.window_key,
            "ok": self.ok,
            "detail": self.detail,
            "started_at": _iso(self.started_at),
            "finished_at": _iso(self.finished_at),
        }
        if self.error:
            record["error"] = self.error
        if self.skipped:
            record["skipped"] = self.skipped
        return record


class Runner:
    """Scheduled, restartable cycles with persistent budget and a heartbeat."""

    def __init__(
        self,
        data_dir: Path | str = Path("data"),
        *,
        cycle: Callable[[str, dict[str, int]], dict[str, Any]] | None = None,
        limits: Mapping[str, int] | None = None,
        interval_seconds: int = DEFAULT_INTERVAL_SECONDS,
        window_seconds: int = DEFAULT_WINDOW_SECONDS,
        max_cycles: int | None = None,
        backoff_base_seconds: float = BACKOFF_BASE_SECONDS,
        backoff_max_seconds: float = BACKOFF_MAX_SECONDS,
        stale_after_seconds: float | None = None,
        heartbeat_interval_seconds: float = DEFAULT_HEARTBEAT_INTERVAL_SECONDS,
        supervise: bool = False,
        dry_run: bool = False,
        clock: Callable[[], float] = time.time,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.root = self.data_dir / "runner" / ("dryrun" if dry_run else "live")
        self.dry_run = dry_run
        self.cycle = cycle
        self.interval_seconds = max(0, int(interval_seconds))
        self.stale_after_seconds = (
            float(stale_after_seconds)
            if stale_after_seconds is not None
            else max(60.0, 2.0 * self.interval_seconds)
        )
        self.max_cycles = max_cycles
        self.supervise = supervise
        self.heartbeat_interval_seconds = max(0.05, float(heartbeat_interval_seconds))
        self.backoff_base_seconds = max(0.0, float(backoff_base_seconds))
        self.backoff_max_seconds = max(0.0, float(backoff_max_seconds))
        self.clock = clock
        self.sleeper = sleeper
        self.instance_id = socket.gethostname()
        self.budget = PersistentBudget(
            self.root / "budget.json",
            limits if limits is not None else AUTHORIZED_LIMITS,
            window_seconds,
            clock=clock,
            migrate_limits=True,
        )
        self.state_path = self.root / "state.json"
        self.stop_path = self.root / "stop"
        self.heartbeat_path = self.root / "heartbeat.json"
        self.state = self._load_state()

    # -- state -----------------------------------------------------------------

    def _load_state(self) -> dict[str, Any]:
        if self.state_path.exists():
            return json.loads(self.state_path.read_text())
        return {
            "status": "idle",
            "started_at": None,
            "updated_at": None,
            "pid": None,
            "cycles_completed": 0,
            "cycles_failed": 0,
            "consecutive_failures": 0,
            "last_heartbeat_at": None,
            "last_success_at": None,
            "processed_windows": [],
            "cycles": [],
            "stop_requested": False,
            "dry_run": self.dry_run,
        }

    def _write_state(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.state["updated_at"] = _iso(self.clock())
        self.state["last_heartbeat_at"] = self.state["updated_at"]
        self.state["stop_requested"] = self.stop_requested()
        _write_atomic(self.state_path, json.dumps(self.state, indent=2, sort_keys=True) + "\n")
        self._write_heartbeat()

    def _write_heartbeat(self) -> None:
        self.state["updated_at"] = _iso(self.clock())
        self.state["last_heartbeat_at"] = self.state["updated_at"]
        waiting = self.state.get("waiting") or {}
        heartbeat = {
            "status": self.state["status"],
            "interval_seconds": self.state.get("interval_seconds", self.interval_seconds),
            "updated_at": self.state["updated_at"],
            "last_success_at": self.state.get("last_success_at"),
            "stale_after_seconds": self.stale_after_seconds,
            "cycles_completed": self.state["cycles_completed"],
            "cycles_failed": self.state["cycles_failed"],
            "consecutive_failures": self.state["consecutive_failures"],
            "dry_run": self.dry_run,
            "budget_remaining": self.budget.remaining(),
            "waiting": waiting,
            "blocking_provider": waiting.get("blocking_provider"),
            "remaining_allowance": waiting.get("remaining_allowance"),
            "next_eligible_scan_at": waiting.get("next_eligible_scan_at"),
        }
        _write_atomic(self.heartbeat_path, json.dumps(heartbeat, indent=2, sort_keys=True) + "\n")

    # -- controls --------------------------------------------------------------

    def stop_requested(self) -> bool:
        return self.stop_path.exists()

    def request_stop(self, reason: str = "operator") -> dict[str, Any]:
        self.root.mkdir(parents=True, exist_ok=True)
        self.stop_path.write_text(_iso(self.clock()) + f" {reason}\n")
        self.state["status"] = "stopping"
        self._write_state()
        return self.status()

    def start(self) -> dict[str, Any]:
        """Explicit start: takes the single-instance lock and clears any stop flag.

        A run left marked ``running`` by a dead process is stale and is recovered; a run
        whose process is still alive is refused, so two schedulers can never share one
        budget ledger or double-spend a window.
        """

        # The authoritative guard (bug hunt H8): an exclusive lock held for the run's
        # lifetime. The status/pid check below misses a runner that is between cycles or in
        # another container sharing the data volume; the kernel lock does not.
        self._acquire_lock()
        active = self.state.get("pid")
        if (
            self.state.get("status") == "running"
            and active
            and self.state.get("instance_id") == self.instance_id
            and int(active) not in {0, os.getpid()}
            and _pid_alive(int(active))
        ):
            raise RuntimeError(f"another runner is active (pid {active})")
        if self.stop_path.exists():
            self.stop_path.unlink()
        self.state["status"] = "running"
        self.state["interval_seconds"] = self.interval_seconds
        self.state["instance_id"] = self.instance_id
        self.state["started_at"] = _iso(self.clock())
        self.state["pid"] = os.getpid()
        self.state.setdefault("stop_requested", False)
        self._write_state()
        return self.status()

    def _acquire_lock(self) -> None:
        if getattr(self, "_lock_handle", None) is not None:
            return
        self.root.mkdir(parents=True, exist_ok=True)
        handle = (self.root / "runner.lock").open("a+")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            raise RuntimeError("another runner holds the runner lock") from None
        self._lock_handle = handle

    def release_lock(self) -> None:
        handle = getattr(self, "_lock_handle", None)
        if handle is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            handle.close()
            self._lock_handle = None

    def status(self) -> dict[str, Any]:
        state = dict(self.state)
        waiting = dict(state.get("waiting") or {})
        return {
            "status": state.get("status"),
            "dry_run": self.dry_run,
            "started_at": state.get("started_at"),
            "updated_at": state.get("updated_at"),
            "cycles_completed": state.get("cycles_completed", 0),
            "cycles_failed": state.get("cycles_failed", 0),
            "consecutive_failures": state.get("consecutive_failures", 0),
            "stop_requested": self.stop_requested(),
            "last_heartbeat_at": state.get("last_heartbeat_at"),
            "last_success_at": state.get("last_success_at"),
            "heartbeat_age_seconds": self._heartbeat_age(),
            "stale": self.stale(),
            "stale_after_seconds": self.stale_after_seconds,
            "pid": state.get("pid"),
            "instance_id": state.get("instance_id", self.instance_id),
            "interval_seconds": state.get("interval_seconds", self.interval_seconds),
            "max_cycles": self.max_cycles,
            "budget": self.budget.snapshot(),
            "waiting": waiting,
            "blocking_provider": waiting.get("blocking_provider"),
            "remaining_allowance": waiting.get("remaining_allowance"),
            "next_eligible_scan_at": waiting.get("next_eligible_scan_at"),
            "state_path": str(self.state_path),
            "recent_cycles": state.get("cycles", [])[-5:],
        }

    # -- cycle window ----------------------------------------------------------

    def window_key(self) -> str:
        """Label for this cycle: the budget window plus the attempt ordinal."""

        attempt = self.state.get("cycles_completed", 0) + self.state.get("cycles_failed", 0) + 1
        return f"w{int(self.budget.window_started_at)}-c{attempt}"

    # -- liveness --------------------------------------------------------------

    def _heartbeat_age(self) -> float | None:
        stamp = self.state.get("last_heartbeat_at")
        if not stamp:
            return None
        try:
            parsed = datetime.fromisoformat(str(stamp))  # 3.11+ accepts a trailing Z
        except ValueError:
            return None
        return round(self.clock() - parsed.timestamp(), 3)

    def stale(self) -> bool:
        """True when a run claims to be live but its heartbeat has gone quiet.

        This is the stale-data signal for a dashboard: a ``running`` state with no recent
        heartbeat means the process died, is wedged, or a feed stopped advancing — the
        reader must not treat the last numbers as current.
        """

        if self.state.get("status") in TERMINAL_STATUSES:
            return False
        age = self._heartbeat_age()
        return age is None or age > self.stale_after_seconds

    def offline_cycle(self, window_key: str, residual: dict[str, int]) -> dict[str, Any]:
        """Mechanics-only cycle: reserves one unit, makes no provider call.

        It exists to verify scheduling, budget persistence, exhaustion and restart
        recovery without spending anything. Its records live under ``data/runner/dryrun``
        and are never strategy evidence.
        """

        self.budget.reserve("owls")
        return {
            "window_key": window_key,
            "offline": True,
            "residual_budget": dict(residual),
        }

    def _sleep(self, seconds: float) -> bool:
        """Sleep in slices so a stop request is noticed promptly. False if stopped."""

        remaining = float(seconds)
        since_heartbeat = 0.0
        while remaining > 0:
            if self.stop_requested():
                return False
            slice_seconds = min(1.0, remaining)
            self.sleeper(slice_seconds)
            remaining -= slice_seconds
            since_heartbeat += slice_seconds
            # Waits are most of the runner's life (between cycles, or hours for a budget
            # window); without a heartbeat here a dead runner looked alive (bug hunt H11).
            if since_heartbeat >= self.heartbeat_interval_seconds and remaining > 0:
                self._write_heartbeat()
                since_heartbeat = 0.0
        return True

    def _set_wait(self, reason: str, next_at: float, *, detail: str | None = None) -> None:
        """Publish why the runner cannot scan yet and when it can try again."""

        remaining = self.budget.remaining()
        candidates = {
            key: value for key, value in remaining.items() if key in {"owls", "kalshi_rest"}
        }
        blocking = min(candidates, key=candidates.get) if candidates else None
        self.state["waiting"] = {
            "reason": reason,
            "blocking_provider": blocking if reason.startswith("budget") else None,
            "remaining_allowance": remaining,
            "next_eligible_scan_at": _iso(next_at),
            "detail": detail,
        }

    def _clear_wait(self) -> None:
        self.state.pop("waiting", None)

    # -- worker integration ----------------------------------------------------

    @staticmethod
    def _worker_reservations(argv: Sequence[str], residual: Mapping[str, int]) -> dict[str, int]:
        """Read the worker's declared limits and reserve a bounded block for one cycle.

        Recognised worker flags are ``--owls-limit`` and ``--rest-limit``. If a worker does
        not declare HTTP limits, the HTTP residual is reserved for the cycle: that may stop
        later cycles after a crash, but it can never under-count an external attempt.
        WebSocket usage is one connection per worker invocation by construction and is not a
        cumulative request counter, so it stays outside this block reservation.
        """

        declared: dict[str, int] = {}
        for provider, flag in (
            ("owls", "--owls-limit"),
            ("kalshi_rest", "--rest-limit"),
            ("novig_rest", "--novig-limit"),
        ):
            for index, value in enumerate(argv):
                if value == flag and index + 1 < len(argv):
                    declared[provider] = max(0, int(argv[index + 1]))
                elif value.startswith(f"{flag}="):
                    declared[provider] = max(0, int(value.split("=", 1)[1]))

        if declared:
            return declared
        return {
            key: max(0, int(value))
            for key, value in residual.items()
            if key in {"owls", "kalshi_rest"}
        }

    @staticmethod
    def _worker_attempts(stdout: str) -> dict[str, int] | None:
        """Parse the worker's JSON usage report, if it emitted one."""

        payload = Runner._worker_payload(stdout)
        if not isinstance(payload, dict):
            return None

        attempts: dict[str, int] = {}
        for key in ("request_attempts", "requests_used"):
            counts = payload.get(key)
            if isinstance(counts, dict):
                for provider, value in counts.items():
                    if provider in AUTHORIZED_LIMITS or provider in VENUE_LIMITS:
                        attempts[provider] = int(value)
        return attempts or None

    @staticmethod
    def _worker_payload(stdout: str) -> Any:
        payload: Any = None
        try:
            payload = json.loads(stdout)
        except ValueError:
            for line in reversed(stdout.splitlines()):
                try:
                    payload = json.loads(line)
                    break
                except ValueError:
                    continue
        return payload

    def worker_cycle(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        timeout: float | None = None,
        prewarm: bool = False,
    ) -> Callable[[str, dict[str, int]], dict[str, Any]]:
        """Run one bounded worker while enforcing this runner's persistent budget.

        The worker's declared limits are reserved before launch. A successful worker must
        report its actual attempts as ``request_attempts`` or ``requests_used`` JSON; the
        unused reservation is then refunded. A missing report leaves the full reservation
        consumed, which is conservative by design.

        ``prewarm`` (only for a worker that implements :data:`WORKER_GO_ENV`, i.e.
        ``research.board_census``): the next cycle's worker is started as soon as this one
        exits, so its imports are done before the cycle begins; it waits for ``go`` on stdin
        and makes no request before it. The budget is still reserved first, then ``go`` sent:
        the reservation always precedes every request.
        """

        command = list(argv)
        if not command:
            raise ValueError("worker command must not be empty")

        def cycle(window_key: str, residual: dict[str, int]) -> dict[str, Any]:
            reservations = self._worker_reservations(command, residual)
            available = self.budget.remaining()
            for provider, amount in reservations.items():
                if amount > available.get(provider, 0):
                    raise BudgetExceeded(
                        f"{provider} has {available.get(provider, 0)} remaining but the "
                        f"worker requested {amount}"
                    )
            for provider, amount in reservations.items():
                self.budget.reserve_amount(provider, amount)

            prewarmed = self._take_prewarmed() if prewarm else None
            try:
                returncode, stdout, stderr = self._run_worker_process(
                    command, cwd, timeout, process=prewarmed, go=prewarm
                )
            finally:
                if prewarm:
                    self._prewarmed = self._spawn_worker(command, cwd, go=True)
            if returncode != 0:
                # The reservation intentionally remains spent: the worker may have made
                # requests before failing, and under-counting is the unsafe direction.
                raise RuntimeError(f"worker exited {returncode}: {stderr.strip()[:400]}")

            actual = self._worker_attempts(stdout)
            if actual is not None:
                for provider, reserved in reservations.items():
                    used = actual.get(provider, reserved)
                    if used > reserved:
                        raise RuntimeError(
                            f"worker used {used} {provider} attempts but only reserved {reserved}"
                        )
                    self.budget.refund(provider, reserved - used)

            # A worker that exits 0 but reports a failed step (store, paper entries,
            # settlement) did not complete its cycle; counting it as a success would hide a
            # stalled store behind a healthy runner (bug hunt H2). Its usage is refunded above.
            payload = self._worker_payload(stdout)
            if isinstance(payload, dict) and payload.get("cycle_ok") is False:
                steps = payload.get("step_errors") or []
                names = sorted({str(e.get("step")) for e in steps if isinstance(e, dict)})
                raise RuntimeError(f"worker reported failed steps: {', '.join(names) or '?'}")

            return {
                "command": command,
                "window_key": window_key,
                "reserved_budget": reservations,
                "actual_attempts": actual,
                "residual_budget": self.budget.remaining(),
                "stdout": stdout.strip()[:4000],
            }

        return cycle

    @staticmethod
    def _spawn_worker(command: Sequence[str], cwd: Path | None, *, go: bool) -> subprocess.Popen:
        return subprocess.Popen(
            list(command),
            cwd=str(cwd) if cwd else None,
            stdin=subprocess.PIPE if go else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env={**os.environ, WORKER_GO_ENV: "1"} if go else None,
        )

    def _take_prewarmed(self) -> subprocess.Popen | None:
        process, self._prewarmed = getattr(self, "_prewarmed", None), None
        if process is not None and process.poll() is not None:
            process.communicate()  # it died while waiting (e.g. an import error): reap it
            return None
        return process

    def _discard_prewarmed(self) -> None:
        process, self._prewarmed = getattr(self, "_prewarmed", None), None
        if process is not None and process.poll() is None:
            process.kill()  # never sent "go": it has made no request
            process.communicate()

    def _run_worker_process(
        self,
        command: Sequence[str],
        cwd: Path | None,
        timeout: float | None,
        *,
        process: subprocess.Popen | None = None,
        go: bool = False,
    ) -> tuple[int, str, str]:
        """Wait for a worker while refreshing the heartbeat.

        ``subprocess.run`` offers no liveness hook, so a long capture looks like a dead
        runner to monitoring. Polling ``communicate`` lets the process remain the source of
        truth while the heartbeat advances independently. ``go``: the worker waits for a
        ``go`` line (:data:`WORKER_GO_ENV`); ``process`` is one already started that way.
        """

        if process is None:
            process = self._spawn_worker(command, cwd, go=go)
        if go:
            try:
                process.stdin.write("go\n")
                process.stdin.flush()
            except (BrokenPipeError, OSError):
                pass  # it already exited; communicate() returns its status and output
        started = time.monotonic()
        while True:
            try:
                stdout, stderr = process.communicate(timeout=self.heartbeat_interval_seconds)
                return int(process.returncode or 0), stdout, stderr
            except subprocess.TimeoutExpired:
                self._write_heartbeat()
                if timeout is not None and time.monotonic() - started >= timeout:
                    process.kill()
                    stdout, stderr = process.communicate()
                    raise subprocess.TimeoutExpired(command, timeout, output=stdout, stderr=stderr)

    # -- main loop -------------------------------------------------------------

    def run(self) -> dict[str, Any]:
        """Run cycles until the plan, the budget, or the stop flag ends the run."""

        try:
            return self._run()
        finally:
            self._discard_prewarmed()
            self.release_lock()

    def _run(self) -> dict[str, Any]:
        self.root.mkdir(parents=True, exist_ok=True)
        if self.cycle is None:
            raise ValueError("a cycle callable is required")
        self.start()
        self.state["status"] = "running"
        self._write_state()

        while True:
            if self.stop_requested():
                self.state["status"] = "stopped"
                break
            attempts = self.state.get("cycles_completed", 0) + self.state.get("cycles_failed", 0)
            if self.max_cycles is not None and attempts >= self.max_cycles:
                self.state["status"] = "completed"
                break
            if self.budget.exhausted():
                if not self.supervise or all(limit <= 0 for limit in self.budget.limits.values()):
                    self.state["status"] = "budget_exhausted"
                    self._set_wait(
                        "budget_exhausted",
                        self.clock() + self.budget.seconds_until_roll(),
                    )
                    break
                self.state["status"] = "waiting_budget"
                self._set_wait(
                    "budget_exhausted",
                    self.clock() + self.budget.seconds_until_roll(),
                )
                self._write_state()
                if not self._sleep(self.budget.seconds_until_roll()):
                    self.state["status"] = "stopped"
                    break
                self.budget.roll()
                self._clear_wait()
                continue

            key = self.window_key()
            outcome = self._run_one(key)
            if self.supervise and not outcome.ok and outcome.error.startswith("budget:"):
                self.state["status"] = "waiting_budget"
                self._set_wait(
                    "budget_reservation",
                    self.clock() + self.budget.seconds_until_roll(),
                    detail=outcome.error.removeprefix("budget: "),
                )
                self._write_state()
                if not self._sleep(self.budget.seconds_until_roll()):
                    self.state["status"] = "stopped"
                    break
                self.budget.roll()
                self._clear_wait()
                continue
            self._record(outcome)
            attempts = self.state["cycles_completed"] + self.state["cycles_failed"]
            if self.max_cycles is not None and attempts >= self.max_cycles:
                self.state["status"] = "completed"
                break
            if not outcome.ok:
                delay = min(
                    self.backoff_max_seconds,
                    self.backoff_base_seconds
                    * (2 ** max(0, self.state["consecutive_failures"] - 1)),
                )
                if not self._sleep(delay):
                    self.state["status"] = "stopped"
                    break
                continue
            # Poll on a start-to-start cadence. A worker that takes 20 seconds still
            # leaves only 40 seconds until the next minute checkpoint.
            next_scan = outcome.started_at + self.interval_seconds
            wait_seconds = max(0.0, next_scan - self.clock())
            self.state["status"] = "waiting_interval"
            self._set_wait("interval", next_scan)
            self._write_state()
            if wait_seconds and not self._sleep(wait_seconds):
                self.state["status"] = "stopped"
                break
            self._clear_wait()
            self.state["status"] = "running"
            self._write_state()

        self._write_state()
        return self.status()

    def _run_one(self, key: str) -> CycleOutcome:
        started = self.clock()
        try:
            detail = self.cycle(key, self.budget.remaining())  # type: ignore[misc]
        except BudgetExceeded as error:
            return CycleOutcome(
                window_key=key,
                ok=False,
                detail={},
                error=f"budget: {error}",
                started_at=started,
                finished_at=self.clock(),
            )
        except Exception as error:  # noqa: BLE001 - a failed cycle is data, not a crash
            return CycleOutcome(
                window_key=key,
                ok=False,
                detail={},
                error=f"{type(error).__name__}: {error}",
                started_at=started,
                finished_at=self.clock(),
            )
        return CycleOutcome(
            window_key=key,
            ok=True,
            detail=dict(detail or {}),
            started_at=started,
            finished_at=self.clock(),
        )

    def _record(self, outcome: CycleOutcome) -> None:
        cycles = self.state.setdefault("cycles", [])
        cycles.append(outcome.as_record())
        del cycles[:-MAX_RECORDED_CYCLES]
        if outcome.skipped:
            self.state["status"] = "completed"
        elif outcome.ok:
            self.state["cycles_completed"] += 1
            self.state["consecutive_failures"] = 0
            self.state["last_success_at"] = _iso(outcome.finished_at)
            windows = self.state.setdefault("processed_windows", [])
            if outcome.window_key not in windows:
                windows.append(outcome.window_key)
            del windows[:-50]
        else:
            self.state["cycles_failed"] += 1
            self.state["consecutive_failures"] += 1
        self._write_state()


def _write_atomic(path: Path, text: str) -> None:
    """Unique temp file + ``os.replace``: no torn reads, no shared ``.tmp`` between writers."""

    temporary = path.with_name(f".{path.name}.{os.getpid()}.{time.monotonic_ns()}.tmp")
    temporary.write_text(text)
    os.replace(temporary, path)


def read_status(data_dir: Path | str = Path("data"), *, now: float | None = None) -> dict[str, Any]:
    """Read-only runner health, safe to call from the API when the runner never started.

    This deliberately does not construct a :class:`Runner`: a read must not create or lock
    state, so a dashboard can poll it freely.
    """

    root = Path(data_dir) / "runner" / "live"

    def load(name: str) -> dict[str, Any]:
        path = root / name
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            return {}

    heartbeat = load("heartbeat.json")
    state = load("state.json")
    ledger = load("budget.json")
    last_failure = next(
        (cycle for cycle in reversed(state.get("cycles", [])) if not cycle.get("ok")),
        None,
    )
    limits = {key: int(value) for key, value in (ledger.get("limits") or AUTHORIZED_LIMITS).items()}
    spent = {key: int((ledger.get("spent") or {}).get(key, 0)) for key in limits}
    remaining = {key: limits[key] - spent[key] for key in limits}
    window_started_raw = ledger.get("window_started_at")
    window_started = float(window_started_raw) if window_started_raw is not None else None
    window_seconds = int(ledger.get("window_seconds") or DEFAULT_WINDOW_SECONDS)
    next_window_at = _iso(window_started + window_seconds) if window_started is not None else None
    status = heartbeat.get("status") or state.get("status") or "never_started"
    threshold = float(
        heartbeat.get("stale_after_seconds")
        or state.get("stale_after_seconds")
        or DEFAULT_STALE_AFTER_SECONDS
    )
    waiting = heartbeat.get("waiting") or state.get("waiting") or {}
    updated = heartbeat.get("updated_at") or state.get("updated_at")
    age: float | None = None
    if updated:
        try:
            moment = datetime.fromisoformat(str(updated)).timestamp()
        except ValueError:
            moment = None
        if moment is not None:
            age = round((now if now is not None else time.time()) - moment, 3)
    return {
        "status": status,
        "stale": status not in TERMINAL_STATUSES and (age is None or age > threshold),
        "stale_after_seconds": threshold,
        "updated_at": updated,
        "heartbeat_age_seconds": age,
        "last_success_at": heartbeat.get("last_success_at") or state.get("last_success_at"),
        "last_failure_at": (last_failure or {}).get("finished_at"),
        "last_failure": (last_failure or {}).get("error") or (last_failure or {}).get("skipped"),
        "cycles_completed": int(
            heartbeat.get("cycles_completed", state.get("cycles_completed", 0))
        ),
        "cycles_failed": int(heartbeat.get("cycles_failed", state.get("cycles_failed", 0))),
        "consecutive_failures": int(
            heartbeat.get("consecutive_failures", state.get("consecutive_failures", 0))
        ),
        "stop_requested": bool(state.get("stop_requested", False)),
        "interval_seconds": int(
            heartbeat.get("interval_seconds")
            or state.get("interval_seconds")
            or DEFAULT_INTERVAL_SECONDS
        ),
        "waiting": waiting,
        "blocking_provider": heartbeat.get("blocking_provider") or waiting.get("blocking_provider"),
        "remaining_allowance": heartbeat.get("remaining_allowance")
        or waiting.get("remaining_allowance")
        or remaining,
        "next_eligible_scan_at": heartbeat.get("next_eligible_scan_at")
        or waiting.get("next_eligible_scan_at"),
        "budget": {
            "limits": limits,
            "spent": spent,
            "remaining": remaining,
            "window_started_at": _iso(window_started) if window_started is not None else None,
            "window_seconds": window_seconds,
            "next_window_at": next_window_at,
            "rollovers": int(ledger.get("rollovers", 0)),
        },
        "state_dir": str(root),
    }
