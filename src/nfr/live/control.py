"""The real-money arm switch: OFF by default, turned ON only by the owner.

State lives in the database (``live_state`` key ``control``) so the API, which receives the
owner's request from the website, and the executor, which acts on it, agree without sharing a
process. Every change is appended to ``live_control_events``.

* No stored row, or an unreadable one, means **disarmed**.
* ``arm`` is reachable only through ``POST /api/v1/live/control`` (website, after the site
  password) and records who armed and when. The executor mirrors only paper signals written
  *after* ``armed_at``: arming never replays old signals.
* ``disarm`` is always allowed, from the website (no password), the CLI
  (``kalshi-research live-disarm``) or the executor itself (``auto_disarm``) on any anomaly.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from nfr.persistence.models import LiveControlEventRow, LiveStateRow

CONTROL_KEY = "control"
HEARTBEAT_KEY = "heartbeat"


@dataclass(frozen=True)
class ControlState:
    armed: bool
    armed_at: datetime | None = None
    armed_by: str | None = None
    changed_at: datetime | None = None
    changed_by: str | None = None
    reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "armed": self.armed,
            "armed_at": _iso(self.armed_at),
            "armed_by": self.armed_by,
            "changed_at": _iso(self.changed_at),
            "changed_by": self.changed_by,
            "reason": self.reason,
        }


DISARMED = ControlState(armed=False, reason="real-money trading has never been turned on")


def _iso(moment: datetime | None) -> str | None:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z") if moment else None


def _parse(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def read_control(session: Session) -> ControlState:
    row = session.get(LiveStateRow, CONTROL_KEY)
    value = row.value if row is not None and isinstance(row.value, dict) else None
    if not value or value.get("armed") is not True:
        if not value:
            return DISARMED
        return ControlState(
            armed=False,
            changed_at=_parse(value.get("changed_at")),
            changed_by=value.get("changed_by"),
            reason=value.get("reason"),
        )
    armed_at = _parse(value.get("armed_at"))
    if armed_at is None:  # corrupt arm record: fail safe
        return ControlState(armed=False, reason="arm record had no valid armed_at")
    return ControlState(
        armed=True,
        armed_at=armed_at,
        armed_by=value.get("armed_by"),
        changed_at=_parse(value.get("changed_at")),
        changed_by=value.get("changed_by"),
        reason=value.get("reason"),
    )


def _write(session: Session, state: ControlState, action: str, actor: str, note: str | None):
    row = session.get(LiveStateRow, CONTROL_KEY)
    value = state.as_dict()
    if row is None:
        session.add(LiveStateRow(key=CONTROL_KEY, value=value))
    else:
        row.value = value
        row.updated_at = state.changed_at or datetime.now(UTC)
    session.add(
        LiveControlEventRow(at=state.changed_at, action=action, actor=actor[:64], note=note)
    )
    session.flush()
    return state


def arm(session: Session, *, actor: str, note: str | None = None, now: datetime | None = None):
    """Turn real-money trading on. Re-arming while armed keeps the original ``armed_at``."""

    now = now or datetime.now(UTC)
    current = read_control(session)
    if current.armed:
        return current
    state = ControlState(
        armed=True,
        armed_at=now,
        armed_by=actor,
        changed_at=now,
        changed_by=actor,
        reason=note or "armed by the owner",
    )
    return _write(session, state, "arm", actor, note)


def disarm(
    session: Session,
    *,
    actor: str,
    reason: str,
    automatic: bool = False,
    now: datetime | None = None,
) -> ControlState:
    """Turn real-money trading off. Always allowed; idempotent but always audited."""

    now = now or datetime.now(UTC)
    state = ControlState(armed=False, changed_at=now, changed_by=actor, reason=reason)
    return _write(session, state, "auto_disarm" if automatic else "disarm", actor, reason)


def recent_events(session: Session, limit: int = 20) -> list[dict[str, Any]]:
    rows = session.scalars(
        select(LiveControlEventRow)
        .order_by(LiveControlEventRow.event_id.desc())
        .limit(max(1, min(limit, 200)))
    ).all()
    return [
        {"at": _iso(row.at), "action": row.action, "actor": row.actor, "note": row.note}
        for row in rows
    ]


def write_heartbeat(session: Session, value: dict[str, Any], now: datetime | None = None) -> None:
    now = now or datetime.now(UTC)
    payload = {**value, "at": _iso(now)}
    row = session.get(LiveStateRow, HEARTBEAT_KEY)
    if row is None:
        session.add(LiveStateRow(key=HEARTBEAT_KEY, value=payload, updated_at=now))
    else:
        row.value = payload
        row.updated_at = now


def read_heartbeat(session: Session) -> dict[str, Any] | None:
    row = session.get(LiveStateRow, HEARTBEAT_KEY)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else None


def heartbeat_age_seconds(heartbeat: dict[str, Any] | None, now: datetime) -> float | None:
    at = _parse((heartbeat or {}).get("at"))
    return (now - at).total_seconds() if at else None
