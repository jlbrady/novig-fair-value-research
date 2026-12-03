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

Books (owner request 2026-12-03): one switch per book (Kalshi, Novig, ProphetX), stored apart
from the arm switch (``live_state`` key ``books``) so arming and disarming never change them.
Real money goes only to books that are switched on here AND allowed on the server
(``LIVE_VENUES``) AND have a working client; among those, the best +EV one wins. Turning a book
on follows the arm rule (website, site password); turning one off is always allowed.

* No stored row means Kalshi only (what ran before book switches existed).
* An unreadable row means **no book**: fail safe.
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
BOOKS_KEY = "books"
BOOKS = ("kalshi", "novig", "prophetx")
DEFAULT_BOOKS = frozenset({"kalshi"})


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


def read_books(session: Session) -> frozenset[str]:
    """Books switched on for real money (``DEFAULT_BOOKS`` until the owner changes one)."""

    row = session.get(LiveStateRow, BOOKS_KEY)
    if row is None:
        return DEFAULT_BOOKS
    value = row.value if isinstance(row.value, dict) else None
    on = value.get("on") if value else None
    if not isinstance(on, list):
        return frozenset()  # unreadable: fail safe, nothing trades
    return frozenset(book for book in on if book in BOOKS)


def set_book(
    session: Session,
    book: str,
    on: bool,
    *,
    actor: str,
    note: str | None = None,
    now: datetime | None = None,
) -> frozenset[str]:
    """Switch one book on or off for real money; audited like the arm switch."""

    if book not in BOOKS:
        raise ValueError(f"unknown book {book!r}")
    if not isinstance(on, bool):
        raise TypeError("on must be a bool")
    now = now or datetime.now(UTC)
    books = set(read_books(session))
    books.add(book) if on else books.discard(book)
    value = {"on": sorted(books), "changed_at": _iso(now), "changed_by": actor[:64]}
    row = session.get(LiveStateRow, BOOKS_KEY)
    if row is None:
        session.add(LiveStateRow(key=BOOKS_KEY, value=value, updated_at=now))
    else:
        row.value = value
        row.updated_at = now
    session.add(
        LiveControlEventRow(
            at=now,
            action="book_on" if on else "book_off",
            actor=actor[:64],
            note=f"{book}{f': {note}' if note else ''}"[:300],
        )
    )
    session.flush()
    return frozenset(books)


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
