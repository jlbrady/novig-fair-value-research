"""Per-bet closing-line value for the research explorer (owner, 2026-12-10).

The owner asked to see every research report with the sports toggled in or out, "so we can
investigate if there are specific combinations that may be profitable". Summaries cannot be
re-cut by league, so this serves the scored bets themselves, one compact row each, and the
website aggregates any combination of leagues, market types, books and price bands exactly as
the reports do (mean of per-game means, standard error across games).

Two sources, never mixed in one figure:

* ``own``: the paper bets each strategy actually placed (``closing_line.trade_report``, valid
  entries only, every book), with realised P&L once settled.
* ``backfill``: the daily replay of every best-venue strategy over the saved scans
  (``research/replay_research_strategies.py`` writes ``derived/research_replay_trades.jsonl``),
  bets it flagged as invalid or implausible left out exactly as in its summary.

Only closed bets are rows (a closing price to score against); awaiting and unscored bets are
counted per strategy so the page can say what is missing. Read-only: it reads the database
through the trade report's read-only session and one file.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from nfr.services import closing_line

EXPLORER_VERSION = "explorer-1.0.0"
COLUMNS = (
    "strategy_id",
    "source",
    "event",  # index into ``events``: per-game means need the game, not its name
    "league",
    "market_type",
    "venue",
    "price",  # entry price per contract, dollars
    "lead_minutes",  # entry to scheduled start
    "net_clv",  # robust (conservative) close − price − fee, per contract
    "net_clv_proportional",  # the same close on the proportional de-vig
    "net_pnl",  # realised paper P&L in dollars, own bets once settled; else null
)
SETTLED = {"won", "lost", "push", "void", "settled"}


def _number(value: Any, places: int = 6) -> float | None:
    if value is None or value == "":
        return None
    return round(float(Decimal(str(value))), places)


def _parse(value: Any) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(str(value))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def replay_trades_path() -> Path:
    from nfr.config import Settings

    return Path(Settings().data_dir) / "derived" / "research_replay_trades.jsonl"


def explorer(
    *,
    environment: str = "live",
    now: datetime | None = None,
    session=None,
    replay_path: Path | None = None,
) -> dict[str, Any]:
    """Every scored bet of every strategy, own bets and backfill, as compact rows."""

    now = now or datetime.now(UTC)
    report = closing_line.trade_report(
        environment=environment,
        venue="all",
        now=now,
        session=session,
        with_research_items=True,
    )
    events: dict[str, int] = {}
    rows: list[list[Any]] = []
    counts: dict[str, dict[str, dict[str, int]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(int))
    )

    def event_index(event_id: str) -> int:
        return events.setdefault(event_id, len(events))

    for item in report["items"] + report.get("research_items", []):
        tally = counts[item["strategy_id"]]["own"]
        tally[item["status"]] += 1
        if item["status"] != "closed" or item.get("net_clv") is None:
            continue
        pnl = (
            _number(item.get("realized_net_pnl"), 4)
            if item.get("trade_status") in SETTLED
            else None
        )
        rows.append(
            [
                item["strategy_id"],
                "own",
                event_index(item["event_id"]),
                item.get("league") or "unknown",
                item.get("market_type") or "unknown",
                item.get("venue") or "kalshi",
                _number(item.get("entry_ask"), 4),
                _number(item.get("entry_lead_minutes"), 1),
                _number(item["net_clv"]),
                _number(item.get("net_clv_proportional")),
                pnl,
            ]
        )

    replay = closing_line.research_replay()
    path = replay_path or replay_trades_path()
    try:
        lines = path.read_text().splitlines()
    except OSError:
        lines = []
    for line in lines:
        if not line.strip():
            continue
        trade = json.loads(line)
        tally = counts[trade["strategy_id"]]["backfill"]
        if trade.get("excluded") or trade.get("integrity_flag"):
            tally["excluded"] += 1
            continue
        tally[trade["status"]] += 1
        if trade["status"] != "closed" or trade.get("net_clv") is None:
            continue
        start, entered = _parse(trade.get("scheduled_start")), _parse(trade.get("entered_at"))
        lead = (start - entered).total_seconds() / 60 if start and entered else None
        rows.append(
            [
                trade["strategy_id"],
                "backfill",
                event_index(trade["event_id"]),
                trade.get("league") or "unknown",
                trade.get("market_type") or "unknown",
                trade.get("venue") or "kalshi",
                _number(trade.get("entry_price"), 4),
                round(lead, 1) if lead is not None else None,
                _number(trade["net_clv"]),
                _number(trade.get("net_clv_proportional")),
                None,
            ]
        )

    return {
        "methodology_version": EXPLORER_VERSION,
        "clv_methodology_version": report["methodology_version"],
        "generated_at": now.isoformat(),
        "environment": environment,
        "replay_generated_at": (replay or {}).get("generated_at"),
        "replay_coverage": (replay or {}).get("coverage") or {},
        "min_events_for_evidence": closing_line.MIN_EVENTS_FOR_EVIDENCE,
        "columns": list(COLUMNS),
        "events": len(events),
        "rows": rows,
        "counts": {
            strategy: {source: dict(tally) for source, tally in by_source.items()}
            for strategy, by_source in sorted(counts.items())
        },
    }
