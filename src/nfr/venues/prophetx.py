"""ProphetX prices for paper trading only (docs/VENUE_VERIFICATION_NOVIG_PROPHETX.md §8-9).

ProphetX has no public market-data feed: prices need a session with the owner's trading key.
This module holds the **pure** half: normalizing ProphetX market payloads into a price
snapshot, reading that snapshot for the census, and pricing a side. It makes no request.

The reader that would log in and write the snapshot (in the executor, the only container with
the key) is **not in the code**: its session login would be a second non-GET call site, which
``tests/test_safety.py`` forbids until the owner approves that specific change. Without a
snapshot the census produces no ProphetX rows.

Pricing (docs.prophetx.co): ``price`` is the American odds a taker gets on that outcome and
``value`` the USD **stake** available at it, so contracts = stake / price per $1 payout.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from nfr.venues.odds import american_to_probability, stake_to_contracts

SNAPSHOT_MAX_AGE_SECONDS = 90  # the census ignores an older snapshot
# Our league code -> ProphetX tournament name (GET /mm/get_tournaments, 2026-12-02). Only
# leagues whose game-line settlement terms were read from ProphetX's CFTC filings.
PROPHETX_TOURNAMENTS = {
    "NFL": "NFL",
    "NBA": "NBA",
    "NHL": "NHL",
    "NCAAF": "College Football",
    "NCAAB": "College Basketball",
}
MAIN_SUB_TYPES = {"moneyline": "MONEY", "spread": "SPREAD", "total": "TOTAL"}
WOMENS_MARKERS = ("women", "(w)", " wbb", "lady ")


def snapshot_path() -> Path:
    root = os.environ.get("PAPER_ARTIFACT_DIR") or str(
        Path(os.environ.get("DATA_DIR") or "data") / "derived"
    )
    return Path(root) / "prophetx_snapshot.json"


# -- pure normalization ---------------------------------------------------------------------


def _dec(value: Any) -> Decimal | None:
    try:
        out = Decimal(str(value))
    except (ArithmeticError, ValueError, TypeError):
        return None
    return out if out.is_finite() else None


def _best(levels: Any) -> dict | None:
    """The best (first) priced level of one outcome's ladder, with a positive stake."""

    for level in levels or []:
        if not isinstance(level, dict):
            continue
        price, stake = _dec(level.get("price")), _dec(level.get("value"))
        if price is None or stake is None or stake <= 0:
            continue
        try:
            american_to_probability(price)
        except ValueError:
            continue
        return {
            "price": str(price),
            "value": str(stake),
            "strike_id": str(level.get("strike_id") or ""),
            "outcome_id": level.get("outcome_id"),
            "competitor_id": level.get("competitor_id"),
            "name": level.get("name"),
            "strike": None if level.get("strike") is None else str(level.get("strike")),
        }
    return None


def _ladders(entry: dict) -> list[list]:
    return [side for side in (entry.get("selections") or []) if isinstance(side, list)]


def _first(levels: list) -> dict:
    return next((x for x in levels if isinstance(x, dict)), {})


def normalize_event(event: dict, markets: list[dict]) -> dict | None:
    """One event's full-game moneyline, spread and total lines, by canonical side (pure).

    Spread ``strike`` is the **home** handicap (as Novig and the canonical market); total
    ``strike`` is the line. Anything ambiguous is dropped, never guessed.
    """

    competitors = event.get("competitors") or []
    home = [c for c in competitors if c.get("side") == "home"]
    away = [c for c in competitors if c.get("side") == "away"]
    if len(home) != 1 or len(away) != 1:
        return None
    home_id, away_id = home[0].get("id"), away[0].get("id")
    lines: list[dict] = []
    for market in markets or []:
        kind = MAIN_SUB_TYPES.get(str(market.get("sub_type") or ""))
        if kind is None or str(market.get("status") or "").lower() != "active":
            continue
        entries = (
            [market]
            if kind == "MONEY"
            else [m for m in market.get("market_strikes") or [] if isinstance(m, dict)]
        )
        for entry in entries:
            if str(entry.get("status") or market.get("status") or "").lower() != "active":
                continue
            ladders = _ladders(entry)
            if len(ladders) != 2:
                continue
            sides: dict[str, list] = {}
            strike: str | None = None
            for levels in ladders:
                head = _first(levels)
                if kind == "TOTAL":
                    name = str(head.get("name") or "").strip().lower()
                    side = (
                        "OVER"
                        if name.startswith("over")
                        else ("UNDER" if name.startswith("under") else None)
                    )
                    strike = None if head.get("strike") is None else str(head.get("strike"))
                else:
                    competitor = head.get("competitor_id")
                    side = (
                        "HOME"
                        if competitor == home_id
                        else ("AWAY" if competitor == away_id else None)
                    )
                    if kind == "SPREAD" and side == "HOME" and head.get("strike") is not None:
                        strike = str(head.get("strike"))
                if side is None or side in sides:
                    sides = {}
                    break
                sides[side] = levels
            if len(sides) != 2 or (kind != "MONEY" and strike is None):
                continue
            lines.append(
                {
                    "market_type": kind,
                    "strike": None if kind == "MONEY" else str(Decimal(strike)),
                    "market_id": market.get("id"),
                    "sides": {side: _best(levels) for side, levels in sides.items()},
                }
            )
    return {
        "event_id": event.get("event_id"),
        "name": event.get("name"),
        "scheduled": event.get("scheduled"),
        "status": event.get("status"),
        "home_team": home[0].get("name"),
        "away_team": away[0].get("name"),
        "lines": lines,
    }


def is_womens(event: dict) -> bool:
    text = " ".join(
        str(x or "")
        for x in [event.get("name"), event.get("display_name")]
        + [c.get("name") for c in event.get("competitors") or []]
    ).lower()
    return any(marker in text for marker in WOMENS_MARKERS)


@dataclass(frozen=True)
class ProphetXAsk:
    side: str
    strike_id: str
    ask: Decimal
    size_contracts: Decimal
    american: Decimal


def selection_ask(selection: dict | None, side: str) -> ProphetXAsk | None:
    """The price to buy ``side`` from one best-level entry (American price + USD stake)."""

    if not selection:
        return None
    try:
        american = Decimal(str(selection["price"]))
        stake = Decimal(str(selection.get("value") if selection.get("value") is not None else 0))
        strike_id = str(selection["strike_id"])
    except (KeyError, ArithmeticError, ValueError):
        return None
    try:
        price = american_to_probability(american)
    except ValueError:
        return None
    if stake <= 0:
        return None
    return ProphetXAsk(
        side=side,
        strike_id=strike_id,
        ask=price,
        size_contracts=stake_to_contracts(stake, price),
        american=american,
    )


def read_snapshot(path: Path | None = None, *, now: datetime | None = None) -> dict | None:
    """The executor's latest snapshot, or None if absent, unreadable or too old."""

    now = now or datetime.now(UTC)
    try:
        data = json.loads((path or snapshot_path()).read_text())
        fetched = datetime.fromisoformat(data["fetched_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if fetched.tzinfo is None or (now - fetched).total_seconds() > SNAPSHOT_MAX_AGE_SECONDS:
        return None
    return data


def write_snapshot(data: dict, path: Path | None = None) -> None:
    """Atomic replace, so the census never reads a torn file."""

    path = path or snapshot_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, sort_keys=True))
    os.replace(tmp, path)
