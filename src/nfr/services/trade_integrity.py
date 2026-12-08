"""Paper-trade integrity: flag trades no strategy should be judged on (owner, 2026-12-08).

"Ensure all strategies are only tracking valid bets and ensure the data is not poisoned from
any earlier bugs." Each check below catches one way a stored trade can misstate what the
strategy would have done; a failing trade gets ``entry_audit = <flag>`` and from then on counts
in no view (``nfr.venues.filters.trade_strategy_clause``). Entry fields, status and P&L are
never changed and nothing is deleted (repository rule: flag bad data, never delete it).

| Flag | Meaning |
|---|---|
| ``wrong_game_mapping`` | the contract belongs to another league's Kalshi series than the game |
| ``entered_after_start`` | the entry was priced at or after the scheduled start (pre-game fair) |
| ``stale_reference_quote`` | Pinnacle's quote was older than the 120 s research policy |
| ``implausible_entry_price`` | fair minus price over 15c: no main-line edge is that large |
| ``settlement_inconsistent`` | won/lost disagrees with the settlement price or payout |

Earlier flags (``withdrawn_reference_line``, ``stale_reference_fill``) are kept as they are.
Run hourly by cron (``deploy/cron-sillysportsdash``, ``scripts/flag_trade_integrity.py``).
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow, EventRow, MarketRow
from nfr.sports import series_league

MAX_QUOTE_AGE_SECONDS = Decimal(120)
MAX_PLAUSIBLE_EDGE = Decimal("0.15")
_KALSHI_CODE = re.compile(r"^(KX[A-Z0-9]+?)(?:-|:)")


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _kalshi_series(trade: DemoTradeRow, market: MarketRow) -> str | None:
    """The Kalshi series behind a trade: its own ticker on Kalshi, else the Kalshi game key a
    Novig or ProphetX trade was grouped under (``venue_ref["game_keys"]``)."""

    codes = [market.venue_ticker or ""]
    if (trade.venue or "kalshi") != "kalshi":
        codes = [k for k in (trade.venue_ref or {}).get("game_keys") or [] if k.startswith("KX")]
    for code in codes:
        found = _KALSHI_CODE.match(code)
        if found:
            return found.group(1)
    return None


def problem(trade: DemoTradeRow, market: MarketRow, event: EventRow) -> str | None:
    """The first integrity flag this trade earns, or ``None`` when it is valid."""

    series = _kalshi_series(trade, market)
    owner = series_league(series) if series else None
    if owner is not None and owner != event.league:
        return "wrong_game_mapping"
    entered = trade.entry_observed_at or trade.opened_at
    if entered is not None and _aware(entered) >= _aware(event.scheduled_start):
        return "entered_after_start"
    if (
        trade.entry_quote_age_seconds is not None
        and Decimal(trade.entry_quote_age_seconds) > MAX_QUOTE_AGE_SECONDS
    ):
        return "stale_reference_quote"
    if trade.entry_fair_probability is not None and (
        Decimal(trade.entry_fair_probability) - Decimal(trade.entry_price) > MAX_PLAUSIBLE_EDGE
    ):
        return "implausible_entry_price"
    if trade.status in ("won", "lost"):
        price = Decimal(trade.settlement_price) if trade.settlement_price is not None else None
        net = Decimal(trade.net_pnl) if trade.net_pnl is not None else None
        payout = Decimal(trade.payout) if trade.payout is not None else None
        expected = Decimal(1) if trade.status == "won" else Decimal(0)
        if (
            price != expected
            or net is None
            or payout is None
            or abs(payout - Decimal(trade.quantity) * expected) > Decimal("0.0001")
        ):
            return "settlement_inconsistent"
    return None


def audit(*, apply: bool = False, database_url: str | None = None) -> dict[str, Any]:
    """Check every unflagged paper trade; with ``apply``, write the flags found."""

    def run(scoped) -> dict[str, Any]:
        rows = scoped.execute(
            select(DemoTradeRow, MarketRow, EventRow)
            .join(MarketRow, MarketRow.market_id == DemoTradeRow.market_id)
            .join(EventRow, EventRow.event_id == DemoTradeRow.event_id)
            .where(DemoTradeRow.entry_audit.is_(None))
        ).all()
        found = []
        for trade, market, event in rows:
            flag = problem(trade, market, event)
            if flag is None:
                continue
            found.append(
                {
                    "demo_trade_id": trade.demo_trade_id,
                    "strategy_id": trade.strategy_id,
                    "flag": flag,
                    "event": event.display_name,
                    "venue_ticker": market.venue_ticker,
                    "entry_price": str(trade.entry_price),
                    "status": trade.status,
                }
            )
            if apply:
                trade.entry_audit = flag
        return {
            "checked": len(rows),
            "flagged": len(found),
            "applied": apply,
            "by_flag": dict(Counter(item["flag"] for item in found)),
            "trades": found,
        }

    if apply:
        with db.session_scope(database_url) as scoped:
            return run(scoped)
    with db.session_scope(database_url, read_only=True) as scoped:
        return run(scoped)
