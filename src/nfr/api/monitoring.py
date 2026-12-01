"""Operational monitoring surface.

Additive to the frozen v1 research contract: it reports runner health, budget consumption
and prospective-record state only. It reads no research table, so it cannot alter the
meaning of the data endpoints — the point is that a human can answer "is the system
running, what has it spent, and what has it concluded" without reading JSON on disk.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field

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
    interval_seconds: int | None = None
    waiting: dict = Field(default_factory=dict)
    blocking_provider: str | None = None
    remaining_allowance: dict[str, int] | None = None
    next_eligible_scan_at: str | None = None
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
    """The offline prospective ledger (``prospective_feed.py``/``cli.py``), *not* the runner's
    paper trades: the runner never writes it. ``in_use`` is false while it holds no decision,
    so a reader must not show its zeros as P&L (bug hunt M11)."""

    in_use: bool = False
    source: str = "prospective ledger (offline tool); the runner's paper P&L is /performance"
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


class PaperCoverageLeague(BaseModel):
    sport: str
    league: str
    events: int
    observations: int
    fresh_eligible_markets: int
    positive_net_ev_candidates: int
    paper_entries: int
    paper_duplicates: int
    rejection_reasons: list[dict[str, str | int]]
    settlement_coverage: str
    coverage_gap: str | None = None


class UnsupportedCoverage(BaseModel):
    sport: str
    league: str | None = None
    reason: str


class PaperCoverage(BaseModel):
    generated_at: str | None = None
    leagues: list[PaperCoverageLeague]
    unsupported: list[UnsupportedCoverage]


class MonitoringDTO(BaseModel):
    runner: RunnerHealth
    prospective: ProspectiveSummary
    paper_coverage: PaperCoverage
    generated_at: str


def _paper_coverage(data_dir: Path) -> PaperCoverage:
    path = data_dir / "derived" / "board_census.json"
    payload = {}
    if path.is_file():
        try:
            lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line]
            payload = json.loads(lines[-1]) if lines else {}
        except (OSError, ValueError):
            payload = {}
    rows = []
    for league, row in (payload.get("coverage_by_league") or {}).items():
        reasons = row.get("rejection_reasons") or {}
        gaps = row.get("coverage_gaps") or []
        rows.append(
            PaperCoverageLeague(
                sport=row.get("sport") or "unknown",
                league=league,
                events=int(row.get("events") or 0),
                observations=int(row.get("observations") or 0),
                fresh_eligible_markets=int(row.get("fresh_eligible_markets") or 0),
                positive_net_ev_candidates=int(row.get("positive_net_ev_candidates") or 0),
                paper_entries=int(row.get("paper_entries_created") or 0),
                paper_duplicates=int(row.get("paper_duplicates") or 0),
                rejection_reasons=[
                    {"reason": reason, "count": int(count)}
                    for reason, count in sorted(reasons.items())
                ],
                settlement_coverage=(
                    "supported_full_game_binary"
                    if row.get("venue_series")
                    else "no_supported_venue_series"
                ),
                coverage_gap="; ".join(str(gap) for gap in gaps) or None,
            )
        )
    return PaperCoverage(
        generated_at=payload.get("retrieved_at"),
        leagues=sorted(rows, key=lambda row: (row.sport, row.league)),
        unsupported=[
            UnsupportedCoverage(
                sport="soccer",
                league="other competitions",
                reason="only EPL and UCL result (1X2) and total-goals markets are configured",
            ),
            UnsupportedCoverage(
                sport="all configured sports",
                reason="integer/quarter lines and player props/futures/live markets are excluded",
            ),
            UnsupportedCoverage(
                sport="all configured sports",
                reason="exceptional or void settlement remains unresolved without venue evidence",
            ),
        ],
    )


def monitoring_state() -> MonitoringDTO:
    data_dir = Path(Settings().data_dir)
    ledger = ProspectiveLedger(data_dir / "prospective")
    summary = summarise(ledger)
    performance = summary["performance"]
    return MonitoringDTO(
        runner=RunnerHealth(**read_status(data_dir)),
        prospective=ProspectiveSummary(
            in_use=performance["decisions"] > 0,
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
        paper_coverage=_paper_coverage(data_dir),
        generated_at=datetime.now(tz=UTC).isoformat().replace("+00:00", "Z"),
    )
