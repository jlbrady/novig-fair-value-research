"""Real-money status and the arm switch (docs/LIVE_TRADING.md).

* ``GET /api/v1/live/status``: switches, executor heartbeat, limits and today's use, open
  positions (with the game, the bet in words and its expected P&L), recent orders, how the
  mirrored paper signals compare with real money (``paper_parity``) and the control audit
  log. Read-only.
* ``GET /api/v1/live/orders``: the live order record, newest first. Read-only.
* ``POST /api/v1/live/control``: ``{"armed": true|false}``, or one book switch
  ``{"book": "kalshi"|"novig"|"prophetx", "on": true|false}``. The only write route of the API.
  It requires ``X-Live-Control-Token`` equal to the server's ``LIVE_CONTROL_TOKEN`` (at least
  32 characters; the route answers 503 until one is set). Only the website's server sends it,
  and only after the owner re-entered the site password to arm. Arming also requires a live
  executor that reports the server switch on and the trade key loaded. Disarming is always
  accepted. A book switch changes where real money may go; the website asks for the site
  password to switch one ON (like arming) and never to switch one OFF.
"""

from __future__ import annotations

import hmac
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, Field, StrictBool, model_validator
from sqlalchemy import select

from nfr.live import control, limits
from nfr.live.executor import OPEN_STATUSES, orders_today, risk_snapshot
from nfr.persistence import db
from nfr.persistence.models import (
    DemoTradeRow,
    EventRow,
    LiveControlEventRow,
    LiveOrderRow,
    MarketRow,
)
from nfr.safety import EXECUTION_MODE

router = APIRouter(prefix="/live", tags=["live"])
TOKEN_VARIABLE = "LIVE_CONTROL_TOKEN"
MIN_TOKEN_LENGTH = 32
# The executor writes a heartbeat every ~5 s; arming needs one this recent.
EXECUTOR_FRESH_SECONDS = 60
BALANCE_STALE_SECONDS = 300  # the executor refreshes balances every minute
BALANCE_BOOKS = ("kalshi", "novig", "prophetx")


class ControlRequest(BaseModel):
    # Exactly one action: the arm switch, or one book switch. Only JSON true/false count;
    # "yes" or 1 never arms and never switches a book on.
    armed: StrictBool | None = None
    book: Literal["kalshi", "novig", "prophetx"] | None = None
    on: StrictBool | None = None
    actor: str = Field(default="website", max_length=64)
    note: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def one_action(self):
        arm_switch = self.armed is not None
        book_switch = self.book is not None or self.on is not None
        if arm_switch == book_switch:
            raise ValueError('send either "armed" or "book" with "on"')
        if book_switch and (self.book is None or self.on is None):
            raise ValueError('a book switch needs both "book" and "on"')
        return self


def _iso(moment: datetime | None) -> str | None:
    if moment is None:
        return None
    moment = moment if moment.tzinfo else moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _money(value: Any) -> str | None:
    return None if value is None else str(Decimal(value).quantize(Decimal("0.01")))


VENUES = ("kalshi", "novig", "prophetx")


def expected_pnl(row: LiveOrderRow) -> Decimal | None:
    """Expected profit of what was bought: contracts held x expected profit per contract at
    entry (fair - price - fee at the live size). None when nothing was bought."""

    filled = Decimal(row.filled_count or 0)
    if filled <= 0 or row.expected_profit_per_contract is None:
        return None
    return filled * Decimal(row.expected_profit_per_contract)


def bet_label(event: EventRow, market: MarketRow, selection: str) -> str:
    """The bet in words: ``Elon +2.5``, ``Under 224.5``, ``UC Irvine moneyline``."""

    from nfr.api.routes import _selection_label

    label = _selection_label(event, market, selection)
    if (market.market_type or "").upper() == "MONEY" and str(selection).upper() in (
        "HOME",
        "AWAY",
    ):
        label = f"{label} moneyline"
    return label


def bet_labels(session, rows: list[LiveOrderRow]) -> dict[str, dict[str, Any]]:
    """Per live order: the game and the bet in words (``Cleveland Cavaliers moneyline``,
    ``Under 224.5``), so Novig/ProphetX orders read as bets instead of venue ids."""

    ids = {row.market_id for row in rows}
    if not ids:
        return {}
    found = {
        market.market_id: (market, event)
        for market, event in session.execute(
            select(MarketRow, EventRow)
            .join(EventRow, EventRow.event_id == MarketRow.event_id)
            .where(MarketRow.market_id.in_(ids))
        ).all()
    }
    out = {}
    for row in rows:
        market, event = found.get(row.market_id, (None, None))
        if market is None:
            continue
        kind = (market.market_type or "").upper()
        label = bet_label(event, market, row.selection)
        out[row.live_order_id] = {
            "event_name": event.display_name
            or f"{event.away_participant} at {event.home_participant}",
            "league": event.league,
            "market_type": kind or None,
            "line": market.strike,
            "bet_label": label,
        }
    return out


def order_dto(row: LiveOrderRow, labels: dict[str, Any] | None = None) -> dict[str, Any]:
    response = row.venue_response if isinstance(row.venue_response, dict) else {}
    expected = expected_pnl(row)
    labels = labels or {}
    return {
        "event_name": labels.get("event_name"),
        "league": labels.get("league"),
        "market_type": labels.get("market_type"),
        "line": labels.get("line"),
        "bet_label": labels.get("bet_label"),
        "expected_pnl": None if expected is None else str(expected.quantize(Decimal("0.0001"))),
        "live_order_id": row.live_order_id,
        "venue": row.venue or "kalshi",  # NULL: every order before multi-venue trading
        "venue_order_id": row.venue_order_id,
        "corrections": list(response.get("corrections") or []),
        "demo_trade_id": row.demo_trade_id,
        "strategy_version": row.strategy_version,
        "ticker": row.venue_ticker,
        "selection": row.selection,
        "contract_side": row.contract_side,
        "contract_price": str(row.contract_price),
        "requested_count": str(row.requested_count),
        "max_cost": _money(row.max_cost),
        "status": row.status,
        "position_status": row.position_status,
        "filled_count": str(row.filled_count),
        "fill_cost": _money(row.fill_cost),
        "fees": _money(row.fees),
        "fills_reconciled": bool(row.fills_reconciled),
        "payout": _money(row.payout),
        "net_pnl": _money(row.net_pnl),
        "market_result": row.market_result,
        "error": row.error,
        "expected_profit_per_contract": None
        if row.expected_profit_per_contract is None
        else str(row.expected_profit_per_contract),
        "signal_age_seconds": str(row.signal_age_seconds),
        "scheduled_start": _iso(row.scheduled_start),
        "submitted_at": _iso(row.submitted_at),
        "settled_at": _iso(row.settled_at),
    }


def executor_readiness(heartbeat: dict | None, now: datetime) -> tuple[bool, str]:
    """Whether arming would have any effect, and why not."""

    age = control.heartbeat_age_seconds(heartbeat, now)
    if heartbeat is None or age is None:
        return False, "the live executor has never reported (is the executor container running?)"
    if age > EXECUTOR_FRESH_SECONDS:
        return False, f"the live executor last reported {age:.0f}s ago"
    if not heartbeat.get("server_switch"):
        return False, "LIVE_EXECUTION_ENABLED=1 is not set on the server"
    if not heartbeat.get("trade_key_loaded"):
        return False, heartbeat.get("trade_key_problem") or "the trade key is not loaded"
    return True, "ready"


def book_balances(heartbeat: dict | None, now: datetime) -> dict[str, dict[str, Any]]:
    """Each book's last balance read by the executor (``nfr.live.balances``), with its age.

    Kalshi: ``total`` and ``shards``; ProphetX: ``total``; Novig: ``wallet`` (main wallet) and
    ``subaccount`` (the trading subaccount, with its own ``subaccount_read_at`` and
    ``subaccount_error``)."""

    reported = (heartbeat or {}).get("book_balances") or {}
    out = {}
    for book in BALANCE_BOOKS:
        entry = dict(reported.get(book) or {"error": "not reported by the executor yet"})
        try:
            read_at = datetime.fromisoformat(str(entry.get("read_at")))
        except ValueError:
            read_at = None
        age = None if read_at is None else max(0.0, (now - read_at).total_seconds())
        entry["age_seconds"] = None if age is None else round(age)
        entry["stale"] = age is None or age > BALANCE_STALE_SECONDS
        out[book] = entry
    return out


def multi_venue_status(heartbeat: dict | None, books: frozenset[str]) -> dict[str, Any]:
    """Each book: the owner's switch (authoritative, from the database) and whether the
    executor can trade it (from its heartbeat). ``trading``: real money goes there when armed."""

    beat = heartbeat or {}
    multi = beat.get("multi_venue")
    if multi and multi.get("venues"):
        reported = multi["venues"]
    else:
        off = "needs the three-book engine: LIVE_MIRROR_STRATEGY=ssd-paper-ev-best on the server"
        reported = {
            "kalshi": {
                # older heartbeats lack live_venues: Kalshi was the only venue then
                "in_live_venues": "kalshi" in beat.get("live_venues", ["kalshi"]),
                "client_ready": bool(beat.get("trade_key_loaded")),
                "problem": None if beat.get("trade_key_loaded") else beat.get("trade_key_problem"),
            },
            **{
                venue: {"in_live_venues": False, "client_ready": False, "problem": off}
                for venue in ("novig", "prophetx")
            },
        }
    venues = {}
    for venue in VENUES:
        report = dict(reported.get(venue) or {})
        allowed = bool(report.get("in_live_venues"))
        ready = bool(report.get("client_ready"))
        paused = str(report.get("problem") or "").startswith("paused")
        problem = report.get("problem")
        if problem is None and not allowed:
            problem = f"not allowed on the server: add {venue} to LIVE_VENUES"
        venues[venue] = {
            **report,
            "switched_on": venue in books,
            "can_switch_on": allowed and ready,
            "trading": venue in books and allowed and ready and not paused,
            "problem": problem,
        }
    return {
        "active": bool(multi),
        "mirror_strategy": beat.get("mirror_strategy") or "ssd-paper-ev",
        "version": (multi or {}).get("version"),
        "venues": venues,
        "counters": (multi or {}).get("counters") or {},
        "last_error": (multi or {}).get("last_error"),
    }


def by_venue(rows: list[LiveOrderRow]) -> dict[str, dict[str, Any]]:
    out = {
        v: {"orders": 0, "open": 0, "settled": 0, "net_pnl": Decimal(0), "regraded": 0}
        for v in VENUES
    }
    for row in rows:
        entry = out.setdefault(
            row.venue or "kalshi",
            {"orders": 0, "open": 0, "settled": 0, "net_pnl": Decimal(0), "regraded": 0},
        )
        if row.status != "skipped":
            entry["orders"] += 1
        entry["open"] += row.position_status == "open"
        if row.position_status == "settled":
            entry["settled"] += 1
            entry["net_pnl"] += Decimal(row.net_pnl or 0)
        response = row.venue_response if isinstance(row.venue_response, dict) else {}
        entry["regraded"] += bool(response.get("corrections"))
    return {v: {**e, "net_pnl": _money(e["net_pnl"])} for v, e in out.items()}


PARITY_HOURS = 24
PARITY_ROWS = 40


def _armed_periods(session) -> list[tuple[datetime, datetime | None]]:
    """``(armed from, armed until or None)`` from the append-only control log."""

    periods: list[tuple[datetime, datetime | None]] = []
    start = None
    for row in session.scalars(
        select(LiveControlEventRow).order_by(LiveControlEventRow.at, LiveControlEventRow.event_id)
    ).all():
        at = row.at if row.at.tzinfo else row.at.replace(tzinfo=UTC)
        if row.action == "arm" and start is None:
            start = at
        elif row.action in ("disarm", "auto_disarm") and start is not None:
            periods.append((start, at))
            start = None
    if start is not None:
        periods.append((start, None))
    return periods


def _was_armed(periods, moment: datetime) -> bool:
    return any(a <= moment and (b is None or moment < b) for a, b in periods)


def paper_parity(session, now: datetime, strategy_id: str) -> dict[str, Any]:
    """Every paper signal of the mirrored strategy in the last day, and what real money did
    with it: an order (filled / no fill / rejected), a skip with the executor's reason, or
    never considered, with the reason derived from the control log (real money was off)."""

    since = now - timedelta(hours=PARITY_HOURS)
    periods = _armed_periods(session)
    rows = session.execute(
        select(DemoTradeRow, LiveOrderRow)
        .outerjoin(LiveOrderRow, LiveOrderRow.demo_trade_id == DemoTradeRow.demo_trade_id)
        .where(
            DemoTradeRow.strategy_id == strategy_id,
            DemoTradeRow.data_environment == "live",
            DemoTradeRow.created_at >= since,
        )
        .order_by(DemoTradeRow.created_at.desc())
    ).all()
    trades = [trade for trade, _ in rows]
    markets = {
        m.market_id: (m, e)
        for m, e in session.execute(
            select(MarketRow, EventRow)
            .join(EventRow, EventRow.event_id == MarketRow.event_id)
            .where(MarketRow.market_id.in_({t.market_id for t in trades}))
        ).all()
    }
    first_mirrored = session.scalar(
        select(LiveOrderRow.submitted_at)
        .where(LiveOrderRow.strategy_id == strategy_id)
        .order_by(LiveOrderRow.submitted_at)
        .limit(1)
    )
    if first_mirrored is not None and first_mirrored.tzinfo is None:
        first_mirrored = first_mirrored.replace(tzinfo=UTC)
    counts = {"signals": len(rows), "ordered": 0, "skipped": 0, "not_considered": 0}
    items = []
    for trade, order in rows:
        created = (
            trade.created_at if trade.created_at.tzinfo else trade.created_at.replace(tzinfo=UTC)
        )
        if trade.entry_audit:
            outcome, reason = "not_considered", f"paper entry flagged ({trade.entry_audit})"
        elif order is None:
            outcome = "not_considered"
            if not _was_armed(periods, created):
                reason = "real money was off when the paper trade opened"
            elif first_mirrored is None or created < first_mirrored - timedelta(hours=1):
                reason = "real money was mirroring a different paper strategy then"
            elif now - created < timedelta(seconds=float(limits.LIVE_MAX_SIGNAL_AGE_SECONDS) * 2):
                outcome, reason = "pending", "waiting for the executor"
            else:
                reason = "not picked up within the signal window (executor busy or restarting)"
        elif order.status == "skipped":
            outcome, reason = "skipped", order.error
        else:
            outcome = "ordered"
            reason = {
                "filled": None,
                "partial": "partly filled",
                "no_fill": "sent, but nothing filled at the paper price",
                "rejected": order.error or "the venue refused the order",
            }.get(order.status, order.error)
        counts[outcome] = counts.get(outcome, 0) + 1
        if len(items) >= PARITY_ROWS:
            continue
        market, event = markets.get(trade.market_id, (None, None))
        items.append(
            {
                "demo_trade_id": trade.demo_trade_id,
                "opened_at": _iso(created),
                "event_name": None if event is None else event.display_name,
                "bet_label": None if market is None else bet_label(event, market, trade.selection),
                "paper_venue": trade.venue or "kalshi",
                "paper_price": str(trade.entry_price),
                "paper_stake": _money(trade.stake),
                "live_venue": None
                if order is None or order.status == "skipped"
                else order.venue or "kalshi",
                "live_status": None if order is None else order.status,
                "outcome": outcome,
                "reason": reason,
            }
        )
    return {
        "strategy_id": strategy_id,
        "hours": PARITY_HOURS,
        "counts": counts,
        "items": items,
        "note": "Paper trades $10 and every signal; real money trades $10 and only while it is on. "
        "Each skip is the executor's own recorded reason.",
    }


def live_status(session, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    state = control.read_control(session)
    heartbeat = control.read_heartbeat(session)
    age = control.heartbeat_age_seconds(heartbeat, now)
    ready, ready_reason = executor_readiness(heartbeat, now)
    snapshot = risk_snapshot(session, now)
    open_rows = [
        row
        for row in session.scalars(
            select(LiveOrderRow)
            .where(
                (LiveOrderRow.position_status == "open") | (LiveOrderRow.status.in_(OPEN_STATUSES))
            )
            .order_by(LiveOrderRow.scheduled_start)
        ).all()
    ]
    recent = session.scalars(
        select(LiveOrderRow).order_by(LiveOrderRow.submitted_at.desc()).limit(25)
    ).all()
    settled = session.scalars(
        select(LiveOrderRow.net_pnl).where(LiveOrderRow.position_status == "settled")
    ).all()
    venue_rows = session.scalars(select(LiveOrderRow).where(LiveOrderRow.status != "skipped")).all()
    labels = bet_labels(session, [*open_rows, *recent])
    loss_used = snapshot.realized_loss_today
    token_set = len(os.environ.get(TOKEN_VARIABLE, "").strip()) >= MIN_TOKEN_LENGTH
    gates = [
        {
            "id": "build",
            "label": "Build allows orders",
            "ok": EXECUTION_MODE == "gated-live",
            "detail": "Signer allows GET plus one order-create route",
        },
        {
            "id": "control_token",
            "label": "Website control link",
            "ok": token_set,
            "detail": "LIVE_CONTROL_TOKEN set on the server"
            if token_set
            else "Set LIVE_CONTROL_TOKEN on the server and Vercel",
        },
        {
            "id": "executor",
            "label": "Executor online",
            "ok": age is not None and age <= EXECUTOR_FRESH_SECONDS,
            "detail": "never reported"
            if age is None
            else f"last report {age:.0f}s ago ({(heartbeat or {}).get('status')})",
        },
        {
            "id": "server_switch",
            "label": "Server switch",
            "ok": bool((heartbeat or {}).get("server_switch")),
            "detail": "LIVE_EXECUTION_ENABLED=1 in the server .env",
        },
        {
            "id": "trade_key",
            "label": "Kalshi trade key",
            "ok": bool((heartbeat or {}).get("trade_key_loaded")),
            "detail": (heartbeat or {}).get("trade_key_problem") or "loaded in the executor only",
        },
        {
            "id": "armed",
            "label": "Real money switched on",
            "ok": state.armed,
            "detail": f"since {_iso(state.armed_at)}" if state.armed else "OFF",
        },
    ]
    return {
        "generated_at": _iso(now),
        "execution_mode": EXECUTION_MODE,
        "mode": "live" if state.armed else "paper",
        "control": state.as_dict(),
        "trading_active": state.armed and ready,
        "can_arm": ready and token_set,
        "can_arm_reason": ready_reason
        if not ready
        else "ready"
        if token_set
        else ("LIVE_CONTROL_TOKEN is not set on the server"),
        "gates": gates,
        "executor": {
            **(heartbeat or {}),
            "age_seconds": None if age is None else round(age, 1),
            "online": age is not None and age <= EXECUTOR_FRESH_SECONDS,
        },
        "limits": limits.limits_summary(),
        "today": {
            "day_start": _iso(limits.utc_day_start(now)),
            "resets_at": _iso(limits.next_utc_day(now)),
            "realized_pnl": _money(snapshot.realized_pnl_today),
            "loss_used": _money(loss_used),
            "loss_remaining": _money(max(Decimal(0), limits.LIVE_MAX_DAILY_LOSS - loss_used)),
            "loss_limit_reached": loss_used >= limits.LIVE_MAX_DAILY_LOSS,
            "orders_sent": orders_today(session, now),
        },
        "exposure": {
            "open_positions": snapshot.open_positions,
            "open_expected_pnl": _money(
                sum(
                    (
                        expected_pnl(r) or Decimal(0)
                        for r in open_rows
                        if r.position_status == "open"
                    ),
                    Decimal(0),
                )
            ),
            "max_open_positions": limits.LIVE_MAX_OPEN_POSITIONS,
            "open_cost": _money(
                sum((Decimal(r.fill_cost) + Decimal(r.fees) for r in open_rows), Decimal(0))
            ),
            "worst_case_loss": _money(
                sum(
                    (
                        Decimal(r.fill_cost) + Decimal(r.fees)
                        if r.position_status == "open"
                        else Decimal(r.max_cost)
                        for r in open_rows
                    ),
                    Decimal(0),
                )
            ),
        },
        "totals": {
            "settled_positions": len(settled),
            "net_pnl": _money(sum((Decimal(v) for v in settled if v is not None), Decimal(0))),
            "by_venue": by_venue(venue_rows),
        },
        "multi_venue": multi_venue_status(heartbeat, control.read_books(session)),
        "balances": book_balances(heartbeat, now),
        "positions": [order_dto(row, labels.get(row.live_order_id)) for row in open_rows],
        "recent_orders": [order_dto(row, labels.get(row.live_order_id)) for row in recent],
        "paper_parity": paper_parity(
            session, now, (heartbeat or {}).get("mirror_strategy") or "ssd-paper-ev"
        ),
        "events": control.recent_events(session, 20),
    }


@router.get("/status")
def get_live_status() -> dict[str, Any]:
    with db.session_scope(read_only=True) as session:
        return live_status(session)


@router.get("/orders")
def list_live_orders(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    include_skipped: bool = True,
) -> dict[str, Any]:
    with db.session_scope(read_only=True) as session:
        query = select(LiveOrderRow)
        if not include_skipped:
            query = query.where(LiveOrderRow.status != "skipped")
        rows = session.scalars(
            query.order_by(LiveOrderRow.submitted_at.desc()).offset(offset).limit(limit)
        ).all()
        labels = bet_labels(session, list(rows))
        return {
            "items": [order_dto(row, labels.get(row.live_order_id)) for row in rows],
            "limit": limit,
            "offset": offset,
        }


def require_control_token(supplied: str | None) -> None:
    expected = os.environ.get(TOKEN_VARIABLE, "").strip()
    if len(expected) < MIN_TOKEN_LENGTH:
        raise HTTPException(
            status_code=503,
            detail=f"live control is not configured: set {TOKEN_VARIABLE} (32+ characters)",
        )
    if not hmac.compare_digest((supplied or "").encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="live control token required")


@router.post("/control")
def post_live_control(
    request: ControlRequest,
    x_live_control_token: str | None = Header(default=None),
) -> dict[str, Any]:
    require_control_token(x_live_control_token)
    now = datetime.now(UTC)
    with db.session_scope() as session:
        if request.book is not None:
            control.set_book(
                session, request.book, request.on, actor=request.actor, note=request.note, now=now
            )
            return live_status(session, now)
        if request.armed:
            ready, reason = executor_readiness(control.read_heartbeat(session), now)
            if not ready:
                raise HTTPException(status_code=409, detail=f"cannot turn on real money: {reason}")
            control.arm(session, actor=request.actor, note=request.note, now=now)
        else:
            control.disarm(
                session,
                actor=request.actor,
                reason=request.note or "turned off from the website",
                now=now,
            )
        return live_status(session, now)
