"""Derived performance for the demo-trade ledger.

Everything here is computed from settled simulated trades. There is no statistical claim:
the summary reports counts and sums, never significance, and it never mixes ``live`` and
``synthetic`` rows unless the caller asks for both explicitly.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select

from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow, EventRow
from nfr.venues.filters import trade_strategy_clause, trade_venue_clause

SETTLED = ("won", "lost", "push", "void", "closed")


def _zero(value) -> Decimal:
    return Decimal(value) if value is not None else Decimal(0)


def _iso_z(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _environment_filter(statement, environment: str):
    if environment == "all":
        return statement
    return statement.where(DemoTradeRow.data_environment == environment)


def _strategy_filter(statement, strategy_id: str | None, venue: str | None = None):
    # Default views exclude opt-in strategies (nfr.venues.filters): unchanged results.
    statement = statement.where(trade_strategy_clause(strategy_id, venue))
    clause = trade_venue_clause(venue)
    return statement if clause is None else statement.where(clause)


def _expected_total(rows) -> str | None:
    values = [
        Decimal(row.quantity) * Decimal(row.entry_expected_return)
        for row in rows
        if row.entry_expected_return is not None and row.quantity is not None
    ]
    return str(sum(values, Decimal(0))) if values else None


def _breakdown(rows, key_of, label: str) -> list[dict]:
    """Per-group counts and realized P&L; ``key_of(row)`` returns (key, extra fields)."""

    groups: dict[str, dict] = {}
    for row in rows:
        key, extra = key_of(row)
        bucket = groups.setdefault(
            key,
            {
                **extra,
                label: key,
                "total_trades": 0,
                "open_trades": 0,
                "closed_trades": 0,
                "wins": 0,
                "losses": 0,
                "pushes": 0,
                "voids": 0,
                "total_staked": Decimal(0),
                "realized_net_pnl": Decimal(0),
            },
        )
        bucket["total_trades"] += 1
        if row.status == "open":
            bucket["open_trades"] += 1
        if row.status in SETTLED:
            bucket["closed_trades"] += 1
            bucket["total_staked"] += _zero(row.stake)
            bucket["realized_net_pnl"] += _zero(row.net_pnl)
            plural = {"won": "wins", "lost": "losses", "push": "pushes", "void": "voids"}.get(
                row.status
            )
            if plural:
                bucket[plural] += 1
    result = []
    for key in sorted(groups):
        bucket = groups[key]
        staked = bucket["total_staked"]
        result.append(
            {
                **bucket,
                "total_staked": str(staked),
                "realized_net_pnl": str(bucket["realized_net_pnl"]),
                "realized_return_fraction": (
                    str(bucket["realized_net_pnl"] / staked) if staked else "0"
                ),
            }
        )
    return result


def summary(
    *,
    strategy_id: str | None = None,
    environment: str = "live",
    venue: str | None = None,
    session=None,
) -> dict:
    """Counts and sums over the demo ledger, split by status."""

    def run(scoped) -> dict:
        base = _strategy_filter(
            _environment_filter(select(DemoTradeRow), environment), strategy_id, venue
        )
        rows = scoped.scalars(base).all()
        settled = [row for row in rows if row.status in SETTLED]
        staked = sum((_zero(row.stake) for row in settled), Decimal(0))
        payout = sum((_zero(row.payout) for row in settled), Decimal(0))
        gross = sum((_zero(row.gross_pnl) for row in settled), Decimal(0))
        net = sum((_zero(row.net_pnl) for row in settled), Decimal(0))
        edges = [
            Decimal(row.entry_probability_edge)
            for row in settled
            if row.entry_probability_edge is not None
        ]
        returns = [
            Decimal(row.entry_expected_return)
            for row in settled
            if row.entry_expected_return is not None
        ]
        opened = [row.opened_at for row in rows if row.opened_at is not None]
        closed = [row.closed_at for row in settled if row.closed_at is not None]

        def event_of(row):
            return scoped.get(EventRow, row.event_id)

        def league_key(row):
            event = event_of(row)
            return (
                event.league if event is not None else "UNKNOWN",
                {"sport": event.sport if event is not None else "unknown"},
            )

        def line_key(row):
            return (row.entry_line_source or "unknown", {})

        by_league = _breakdown(rows, league_key, "league")
        by_line_source = _breakdown(rows, line_key, "line_source")
        by_entry_audit = _breakdown(
            rows, lambda row: (row.entry_audit or "clean", {}), "entry_audit"
        )
        by_strategy_version = _breakdown(
            rows, lambda row: (row.strategy_version, {}), "strategy_version"
        )
        # Taker (ssd-paper-ev) and maker (ssd-paper-maker) are different experiments; the
        # unfiltered headline totals mix them, so every reader also gets this split.
        by_strategy = _breakdown(rows, lambda row: (row.strategy_id, {}), "strategy_id")
        open_rows = [row for row in rows if row.status == "open"]
        expected = {
            "open_staked": str(sum((_zero(row.stake) for row in open_rows), Decimal(0))),
            # Estimates, never realized: quantity x entry expected profit per contract.
            "open_expected_net_pnl": _expected_total(open_rows),
            "settled_expected_net_pnl": _expected_total(settled),
        }
        return {
            "environment": environment,
            "strategy_id": strategy_id,
            "total_trades": len(rows),
            "open_trades": sum(1 for row in rows if row.status == "open"),
            "closed_trades": len(settled),
            "wins": sum(1 for row in settled if row.status == "won"),
            "losses": sum(1 for row in settled if row.status == "lost"),
            "pushes": sum(1 for row in settled if row.status == "push"),
            "voids": sum(1 for row in settled if row.status == "void"),
            "total_staked": str(staked),
            "total_payout": str(payout),
            "realized_gross_pnl": str(gross),
            "realized_net_pnl": str(net),
            "realized_return_fraction": str(net / staked) if staked else "0",
            "average_entry_probability_edge": (
                str(sum(edges, Decimal(0)) / len(edges)) if edges else None
            ),
            "average_entry_expected_return": (
                str(sum(returns, Decimal(0)) / len(returns)) if returns else None
            ),
            "first_opened_at": _iso_z(min(opened)) if opened else None,
            "last_closed_at": _iso_z(max(closed)) if closed else None,
            # Window the aggregates cover (R-6): earliest open to latest close.
            "since": _iso_z(min(opened)) if opened else None,
            "until": _iso_z(max(closed)) if closed else None,
            "breakdown_by_league": by_league,
            "breakdown_by_line_source": by_line_source,
            "breakdown_by_entry_audit": by_entry_audit,
            "breakdown_by_strategy_version": by_strategy_version,
            "breakdown_by_strategy": by_strategy,
            **expected,
        }

    if session is not None:
        return run(session)
    with db.session_scope(read_only=True) as scoped:
        return run(scoped)


# Day buckets are US Eastern calendar days, the day the dashboard labels them with (bug hunt
# M9: UTC-midnight buckets were labelled one day early in Eastern time, and an evening game
# settled after 00:00 UTC fell into the next day).
DAY_BUCKET_ZONE = ZoneInfo("America/New_York")


def _bucket_start(moment: datetime, bucket: str) -> datetime:
    if bucket == "hour":
        return moment.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    if bucket == "day":
        local = moment.astimezone(DAY_BUCKET_ZONE)
        return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
    raise ValueError(f"unsupported bucket {bucket!r}")


def _bucket_end(start: datetime, bucket: str) -> datetime:
    """Exclusive end of a bucket, so the client never has to guess its width."""
    if bucket == "hour":
        return start.replace(minute=0) + timedelta(hours=1)
    if bucket == "day":
        # The next Eastern midnight: 23 or 25 hours away on daylight-saving changes.
        next_day = (start.astimezone(DAY_BUCKET_ZONE) + timedelta(days=1)).date()
        return datetime.combine(next_day, datetime.min.time(), DAY_BUCKET_ZONE).astimezone(UTC)
    raise ValueError(f"unsupported bucket {bucket!r}")


def series(
    *,
    strategy_id: str | None = None,
    environment: str = "live",
    since: datetime | None = None,
    bucket: str = "day",
    venue: str | None = None,
    session=None,
) -> list[dict]:
    """Cumulative realized P&L over settled trades, ordered by bucket start."""

    def run(scoped) -> list[dict]:
        statement = _environment_filter(select(DemoTradeRow), environment).where(
            DemoTradeRow.status.in_(SETTLED), DemoTradeRow.closed_at.is_not(None)
        )
        statement = _strategy_filter(statement, strategy_id, venue)
        if since is not None:
            statement = statement.where(DemoTradeRow.closed_at >= since)
        buckets: dict[datetime, list] = {}
        for row in scoped.scalars(statement.order_by(DemoTradeRow.closed_at)).all():
            buckets.setdefault(_bucket_start(row.closed_at, bucket), []).append(row)
        out: list[dict] = []
        cumulative_net = Decimal(0)
        cumulative_staked = Decimal(0)
        for start in sorted(buckets):
            rows = buckets[start]
            net = sum((_zero(row.net_pnl) for row in rows), Decimal(0))
            staked = sum((_zero(row.stake) for row in rows), Decimal(0))
            cumulative_net += net
            cumulative_staked += staked
            out.append(
                {
                    "bucket_start": _iso_z(start),
                    # Explicit bucket boundaries so the chart never infers them (R-6).
                    "bucket_end": _iso_z(_bucket_end(start, bucket)),
                    "trades_closed": len(rows),
                    "realized_net_pnl": str(net),
                    "incremental_net_pnl": str(net),
                    "cumulative_realized_net_pnl": str(cumulative_net),
                    "cumulative_return_fraction": (
                        str(cumulative_net / cumulative_staked) if cumulative_staked else "0"
                    ),
                }
            )
        return out

    if session is not None:
        return run(session)
    with db.session_scope(read_only=True) as scoped:
        return run(scoped)
