"""Operational monitoring surface.

Additive to the frozen v1 research contract: it reports runner health, budget consumption
and prospective-record state only. It reads no research table, so it cannot alter the
meaning of the data endpoints — the point is that a human can answer "is the system
running, what has it spent, and what has it concluded" without reading JSON on disk.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

from nfr.config import Settings
from nfr.prospective import ProspectiveLedger, summarise
from nfr.runner import read_status


class BudgetStatus(BaseModel):
    limits: dict[str, int]
    spent: dict[str, int]
    remaining: dict[str, int]
    window_started_at: str | None = None
    window_seconds: int | None = None
    next_window_at: str | None = None
    rollovers: int = 0


class RunnerHealth(BaseModel):
    status: str
    stale: bool
    stale_after_seconds: float
    updated_at: str | None = None
    heartbeat_age_seconds: float | None = None
    last_success_at: str | None = None
    last_failure_at: str | None = None
    last_failure: str | None = None
    cycles_completed: int = 0
    cycles_failed: int = 0
    consecutive_failures: int = 0
    stop_requested: bool = False
    budget: BudgetStatus
    state_dir: str


class ProspectiveDecision(BaseModel):
    decision_key: str
    decided_at: str
    decision: str
    reason: str
    expected_value_per_contract: str
    assumed_execution: str


class ProspectiveSummary(BaseModel):
    decisions: int
    rejected: int
    open: int
    settled: int
    unfilled: int
    uncertain_fills: int
    realized_net_pnl: str
    max_drawdown: str
    realized_by_strategy_version: dict[str, str]
    recent_decisions: list[ProspectiveDecision]


class MonitoringDTO(BaseModel):
    runner: RunnerHealth
    prospective: ProspectiveSummary
    generated_at: str


def monitoring_state() -> MonitoringDTO:
    data_dir = Path(Settings().data_dir)
    ledger = ProspectiveLedger(data_dir / "prospective")
    summary = summarise(ledger)
    performance = summary["performance"]
    return MonitoringDTO(
        runner=RunnerHealth(**read_status(data_dir)),
        prospective=ProspectiveSummary(
            decisions=performance["decisions"],
            rejected=performance["rejected"],
            open=performance["open"],
            settled=performance["settled"],
            unfilled=performance["unfilled"],
            uncertain_fills=performance["uncertain_fills"],
            realized_net_pnl=performance["realized_net_pnl"],
            max_drawdown=performance["max_drawdown"],
            realized_by_strategy_version=performance["realized_by_strategy_version"],
            recent_decisions=summary["recent_decisions"],
        ),
        generated_at=datetime.now(tz=UTC).isoformat().replace("+00:00", "Z"),
    )
