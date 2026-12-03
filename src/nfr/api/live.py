"""Real-money status and the arm switch (docs/LIVE_TRADING.md).

* ``GET /api/v1/live/status``: switches, executor heartbeat, limits and today's use, open
  positions, recent orders and the control audit log. Read-only.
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
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, Field, StrictBool, model_validator
from sqlalchemy import select

from nfr.live import control, limits
from nfr.live.executor import OPEN_STATUSES, orders_today, risk_snapshot
from nfr.persistence import db
from nfr.persistence.models import LiveOrderRow
from nfr.safety import EXECUTION_MODE

router = APIRouter(prefix="/live", tags=["live"])
TOKEN_VARIABLE = "LIVE_CONTROL_TOKEN"
MIN_TOKEN_LENGTH = 32
# The executor writes a heartbeat every ~5 s; arming needs one this recent.
EXECUTOR_FRESH_SECONDS = 60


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


def order_dto(row: LiveOrderRow) -> dict[str, Any]:
    response = row.venue_response if isinstance(row.venue_response, dict) else {}
    return {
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
        "positions": [order_dto(row) for row in open_rows],
        "recent_orders": [order_dto(row) for row in recent],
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
        return {"items": [order_dto(row) for row in rows], "limit": limit, "offset": offset}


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
