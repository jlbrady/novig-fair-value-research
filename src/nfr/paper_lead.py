"""Research paper strategy ``ssd-paper-lead`` 1.0.0: best-venue entries only when Pinnacle led.

Owner request 2026-12-07 (paper only, for research; never mirrored by real money). Paper-trade
closing-line value was negative in every entry-edge bucket, and the fair value moved against
entries more the larger the edge (about -0.7c, -1.1c and -2.6c per contract for edges under
0.5c, 0.5-1c and 1c or more): most apparent edges were noise in the fair value, or a book that
moved first on information Pinnacle had not priced yet.

This strategy takes the ``ssd-paper-ev-best`` candidates (same rules, stake, caps and
settlement; its own positions and caps) and keeps a candidate only if the gap opened because
**Pinnacle moved toward the side while the book stayed put**:

* reference: the side's latest stored quote on the same book 3-15 min before the scan
  (quotes are stored on every change and at least every 5 min, ``nfr.services.record``);
* Pinnacle's robust fair rose by at least ``LEAD_MIN_FAIR_MOVE`` (0.5c) since then, and
* the book's ask did not fall by more than ``LEAD_MAX_BOOK_DROP`` (0.25c): a cheaper ask means
  the book moved toward the side first, which is the case that reverts.

Every decision's numbers are kept on the trade (``venue_ref["gate"]``), so the rule can be
re-cut later. The closing-line report splits it out (``by_strategy``, ``by_venue``).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from nfr.paper_best import BestVariant
from nfr.persistence.models import ObservationRow

LEAD_STRATEGY_ID = "ssd-paper-lead"
LEAD_STRATEGY_VERSION = "1.0.0"
LEAD_LOOKBACK_MIN = timedelta(minutes=3)
LEAD_LOOKBACK_MAX = timedelta(minutes=15)
LEAD_MIN_FAIR_MOVE = Decimal("0.005")
LEAD_MAX_BOOK_DROP = Decimal("0.0025")


def _robust(observation: ObservationRow) -> Decimal | None:
    value = (observation.allowances or {}).get("robust_fair_probability")
    return Decimal(str(value)) if value not in (None, "", "None") else None


def _dec(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value)) if value not in (None, "") else None
    except ArithmeticError:
        return None


def _cents(value: Decimal) -> str:
    return f"{value * 100:+.2f}c"


def current_and_earlier(
    scoped, row: Mapping[str, Any], outcome: Mapping[str, Any], *, earliest, latest
) -> tuple[ObservationRow | None, ObservationRow | None]:
    """This scan's stored quote for the side, and the side's latest stored quote on the same
    book observed between ``earliest`` and ``latest`` (or ``None``)."""

    current_id = outcome.get("observation_id")
    current = scoped.get(ObservationRow, current_id) if current_id else None
    if current is None:
        return None, None
    reference = scoped.scalars(
        select(ObservationRow)
        .where(
            ObservationRow.market_id == current.market_id,
            ObservationRow.selection == current.selection,
            ObservationRow.observed_at <= latest,
            ObservationRow.observed_at >= earliest,
        )
        .order_by(ObservationRow.observed_at.desc())
        .limit(1)
    ).first()
    return current, reference


def pinnacle_led_gate(strategy: str, min_fair_move: Decimal):
    """A gate: Pinnacle's robust fair rose at least ``min_fair_move`` toward the side over the
    last 3-15 min while the book's ask fell no more than ``LEAD_MAX_BOOK_DROP``."""

    def gate(
        scoped, row: Mapping[str, Any], outcome: Mapping[str, Any], now: datetime, candidate=None
    ) -> tuple[str | None, dict[str, Any]]:
        fair_now = _dec(row.get("robust_fair_probability"))
        ask_now = _dec(row.get("ask"))
        current, reference = current_and_earlier(
            scoped, row, outcome, earliest=now - LEAD_LOOKBACK_MAX, latest=now - LEAD_LOOKBACK_MIN
        )
        if current is None or fair_now is None or ask_now is None:
            return "no stored quote for this side to compare with", {}
        fair_then = _robust(reference) if reference is not None else None
        if reference is None or fair_then is None:
            return "no quote for this side 3-15 min earlier to tell who moved first", {}
        ask_then = Decimal(reference.market_price)
        fair_move, book_move = fair_now - fair_then, ask_now - ask_then
        details = {
            "rule": strategy,
            "reference_at": reference.observed_at.isoformat(),
            "fair_then": str(fair_then),
            "fair_now": str(fair_now),
            "ask_then": str(ask_then),
            "ask_now": str(ask_now),
            "fair_move": str(fair_move),
            "book_move": str(book_move),
        }
        if book_move < -LEAD_MAX_BOOK_DROP:
            reason = (
                f"book moved first: its ask fell {_cents(book_move)} while Pinnacle moved "
                f"{_cents(fair_move)}"
            )
            return reason, details
        if fair_move < min_fair_move:
            reason = (
                f"Pinnacle moved {_cents(fair_move)} toward this side (needs "
                f"{_cents(min_fair_move)}); the gap did not open on a Pinnacle move"
            )
            return reason, details
        return None, details

    return gate


pinnacle_led = pinnacle_led_gate(f"{LEAD_STRATEGY_ID} {LEAD_STRATEGY_VERSION}", LEAD_MIN_FAIR_MOVE)
LEAD = BestVariant(LEAD_STRATEGY_ID, LEAD_STRATEGY_VERSION, gate=pinnacle_led)
