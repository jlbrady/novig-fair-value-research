"""Offline simulation of resting (maker) bids, from stored data only (``maker-sim-v0``).

    python3 research/maker_simulation.py --db data/research.db --raw-dir data/raw

Reads every ``kalshi_rest`` segment under ``--raw-dir``: rotated ``.jsonl.gz`` files in time
order, then the live ``.jsonl`` (see ``scripts/rotate_raw.sh``).

Why: a taker pays the spread and a fee of 0.07 x P x (1-P) (1.75c at 50c), about as large as
the typical raw edge. All the series we trade are ``quadratic_with_maker_fees`` (checked on
2026-11-14 via public ``GET /series``), so a resting order pays a quarter of that,
0.0175 x P x (1-P), and earns the spread instead of paying it. The open question is whether
bids fill often enough, and whether the fills are adversely selected.

Policy, for each market side, at the first valid observation with a fresh Pinnacle reference:

* bid ``b`` = the highest cent price strictly below the observed ask whose expected profit
  ``robust fair - b - maker fee(b)`` exceeds ``margin``; if none exists there is no order;
* the order rests until the event starts; it is cancelled at the first later valid
  observation where its expected profit is no longer above ``margin``. Cancelling is free;
* **fill rule (conservative)**: filled at ``b`` only if a later ``/markets`` snapshot taken
  before the cancel and the start shows the volume increased with the last trade price
  *strictly below* ``b`` (price priority: any seller would have hit our higher bid first),
  or the ask *strictly below* ``b``. A trade printed at ``b`` is not a fill, because the
  queue position is unknown. Trades between snapshots that leave no trace are missed, so
  the fill rate is a lower bound;
* a filled bid is scored like ``clv-v1``: net CLV = closing fair - b - maker fee, the close
  being the last valid observation before the start within 30 minutes.

Data hygiene: alternate-line observations before the withdrawn-line fix (commit 32e91c7,
2026-11-15T00:22Z) are ignored; their reference prices were often withdrawn quotes.

Reads ``research.db`` and the raw Kalshi archive. It makes no provider request and writes
only ``data/derived/maker_simulation.json`` when ``--out`` is given. Paper evidence about a
method, never a trade record or P&L.
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import sqlite3
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import ROUND_CEILING, Decimal
from pathlib import Path

METHODOLOGY_VERSION = "maker-sim-v0"
MAKER_COEFFICIENT = Decimal("0.0175")
TAKER_COEFFICIENT = Decimal("0.07")
STAKE = Decimal(10)
CENT = Decimal("0.01")
ALT_FIX_AT = datetime.fromisoformat("2026-11-15T00:22:00+00:00")
CLOSE_WINDOW = timedelta(minutes=30)
MARGINS = (Decimal(0), Decimal("0.005"), Decimal("0.01"), Decimal("0.02"))


def order_fee_per_contract(price: Decimal, coefficient: Decimal, stake: Decimal = STAKE):
    """Fee per contract for a ``stake``-dollar order at ``price``, total rounded up a cent."""

    quantity = stake / price
    total = (coefficient * quantity * price * (1 - price) / CENT).to_integral_value(
        rounding=ROUND_CEILING
    ) * CENT
    return total / quantity


def choose_bid(fair: Decimal, ask: Decimal, margin: Decimal = Decimal(0)) -> Decimal | None:
    """Highest cent bid strictly below ``ask`` with ``fair - b - maker fee > margin``."""

    bid = (ask - CENT).quantize(CENT)
    while bid >= CENT:
        if fair - bid - order_fee_per_contract(bid, MAKER_COEFFICIENT) > margin:
            return bid
        bid -= CENT
    return None


@dataclass(frozen=True)
class Snapshot:
    at: datetime
    bid: Decimal | None
    ask: Decimal | None
    last: Decimal | None  # last trade price on this side
    volume: Decimal


def fill_time(bid: Decimal, placed_at: datetime, until: datetime, snapshots: list[Snapshot]):
    """First snapshot time in (placed_at, until) proving a fill at ``bid``, else None.

    ``snapshots`` are one side's, in time order. The volume baseline is the last snapshot
    at or before placement.
    """

    baseline = None
    for snap in snapshots:
        if snap.at <= placed_at:
            baseline = snap.volume
            continue
        if snap.at >= until:
            break
        traded = baseline is not None and snap.volume > baseline
        if (traded and snap.last is not None and snap.last < bid) or (
            snap.ask is not None and snap.ask < bid
        ):
            return snap.at
        baseline = snap.volume
    return None


@dataclass
class Observation:
    at: datetime
    ask: Decimal
    fair: Decimal  # proportional fair (used for the close, as in clv-v1)
    robust_fair: Decimal
    valid: bool


@dataclass
class Side:
    ticker: str
    side: str  # "yes" or "no"
    event_id: str
    league: str
    market_type: str
    line_source: str
    start: datetime
    observations: list[Observation] = field(default_factory=list)


def simulate_side(
    side: Side,
    snapshots: list[Snapshot],
    now: datetime,
    margin: Decimal,
    placed_after: datetime | None = None,
):
    """One order lifecycle for one market side. Returns a result dict or None (no order).

    ``placed_after`` restricts placement to observations at or after that instant (an
    out-of-sample window); later observations still confirm, cancel and close the order.
    """

    valid = [o for o in side.observations if o.valid and o.at < side.start]
    entry = None
    for observation in valid:
        if placed_after is not None and observation.at < placed_after:
            continue
        bid = choose_bid(observation.robust_fair, observation.ask, margin)
        if bid is not None:
            entry = (observation, bid)
            break
    if entry is None:
        return None
    placed, bid = entry
    fee = order_fee_per_contract(bid, MAKER_COEFFICIENT)
    cancel_at = next(
        (o.at for o in valid if o.at > placed.at and o.robust_fair - bid - fee <= margin),
        None,
    )
    until = min(cancel_at or side.start, side.start)
    filled_at = fill_time(bid, placed.at, until, snapshots)
    close = next(
        (o for o in reversed(valid) if o.at >= placed.at),
        None,
    )
    closed = now >= side.start and close is not None and side.start - close.at <= CLOSE_WINDOW
    taker_fee = order_fee_per_contract(placed.ask, TAKER_COEFFICIENT)
    return {
        "ticker": side.ticker,
        "side": side.side,
        "event_id": side.event_id,
        "league": side.league,
        "market_type": side.market_type,
        "line_source": side.line_source,
        "placed_at": placed.at.isoformat(),
        "ask_at_placement": str(placed.ask),
        "bid": str(bid),
        "maker_fee_per_contract": str(fee),
        "expected_profit_at_placement": str(placed.robust_fair - bid - fee),
        "cancelled_at": cancel_at.isoformat() if cancel_at and cancel_at < side.start else None,
        "filled_at": filled_at.isoformat() if filled_at else None,
        "status": "closed" if closed else "awaiting_close" if now < side.start else "censored",
        "close_fair": str(close.fair) if closed else None,
        "maker_net_clv": str(close.fair - bid - fee) if closed and filled_at else None,
        # Same side bought at the ask at placement: the taker comparison.
        "taker_net_clv": str(close.fair - placed.ask - taker_fee) if closed else None,
        "fair_move_after_fill": (
            str(close.fair - next(o.fair for o in valid if o.at >= filled_at))
            if closed and filled_at and any(o.at >= filled_at for o in valid)
            else None
        ),
    }


def _clustered(items: list[dict], key: str):
    by_event: dict[str, list[float]] = defaultdict(list)
    for item in items:
        if item.get(key) is not None:
            by_event[item["event_id"]].append(float(item[key]))
    means = [statistics.mean(v) for v in by_event.values()]
    if not means:
        return {"events": 0, "mean_by_event": None, "standard_error": None}
    se = statistics.stdev(means) / math.sqrt(len(means)) if len(means) > 1 else None
    return {
        "events": len(means),
        "mean_by_event": round(statistics.mean(means), 6),
        "standard_error": round(se, 6) if se is not None else None,
    }


def summarize(results: list[dict]) -> dict:
    closed = [r for r in results if r["status"] == "closed"]
    filled = [r for r in closed if r["filled_at"]]
    return {
        "orders": len(results),
        "closed": len(closed),
        "filled_closed": len(filled),
        "fill_rate_closed": round(len(filled) / len(closed), 4) if closed else None,
        "cancelled": sum(1 for r in results if r["cancelled_at"]),
        "maker_net_clv_filled": _clustered(filled, "maker_net_clv"),
        "fair_move_after_fill": _clustered(filled, "fair_move_after_fill"),
        "taker_net_clv_same_sides": _clustered(closed, "taker_net_clv"),
        "taker_net_clv_on_filled_sides": _clustered(filled, "taker_net_clv"),
    }


# --- I/O -----------------------------------------------------------------------------------


def _ts(value: str) -> datetime:
    return datetime.fromisoformat(value)


def load_sides(db_path: Path) -> dict[tuple[str, str], Side]:
    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    rows = connection.execute(
        """select m.venue_ticker, m.yes_side, o.selection, e.event_id, e.league,
                  m.market_type, e.scheduled_start, o.observed_at, o.market_price,
                  o.fair_probability, o.allowances
           from observations o join markets m on m.market_id = o.market_id
           join events e on e.event_id = m.event_id
           where o.data_environment = 'live' and m.venue_ticker is not null
             and o.allowances like '%robust_fair_probability%'
           order by o.observed_at"""
    )
    sides: dict[tuple[str, str], Side] = {}
    for ticker, yes_side, selection, event_id, league, mtype, start, at, ask, fair, raw in rows:
        allowances = json.loads(raw)
        line_source = allowances.get("line_source") or "unknown"
        observed = _ts(at)
        if line_source != "main" and observed < ALT_FIX_AT:
            continue
        robust = allowances.get("robust_fair_probability")
        if fair is None or robust is None:
            continue
        side_name = "yes" if selection == yes_side else "no"
        key = (ticker, side_name)
        if key not in sides:
            sides[key] = Side(ticker, side_name, event_id, league, mtype, line_source, _ts(start))
        sides[key].observations.append(
            Observation(
                at=observed,
                ask=Decimal(ask),
                fair=Decimal(fair),
                robust_fair=Decimal(robust),
                valid=allowances.get("fair_valid") is True,
            )
        )
    return sides


def _decimal(value):
    return Decimal(value) if value not in (None, "") else None


def raw_lines(raw_dir: Path, stream: str = "kalshi_rest"):
    """Every stored line of a raw stream: rotated segments in time order, then the live file.

    Mirrors ``nfr.storage.iter_raw_lines`` so this script stays standard-library only.
    """

    rotated = sorted([*raw_dir.glob(f"{stream}-*.jsonl.gz"), *raw_dir.glob(f"{stream}-*.jsonl")])
    live = raw_dir / f"{stream}.jsonl"
    for path in [*rotated, *([live] if live.exists() else [])]:
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rb") as handle:
            yield from handle


def load_snapshots(raw_dir: Path, tickers: set[str], since: datetime):
    """Per (ticker, side) snapshots from archived ``/markets`` pages, change points only."""

    series: dict[tuple[str, str], list[Snapshot]] = defaultdict(list)
    for line in raw_lines(raw_dir):
        if b'"route": "/markets"' not in line[:400] and b'"route":"/markets"' not in line:
            continue
        record = json.loads(line)
        if record.get("metadata", {}).get("route") != "/markets":
            continue
        at = _ts(record["received_timestamp"])
        if at < since:
            continue
        payload = record["payload"]
        payload = json.loads(payload) if isinstance(payload, str) else payload
        for market in payload.get("markets", []):
            ticker = market.get("ticker")
            if ticker not in tickers:
                continue
            volume = _decimal(market.get("volume_fp")) or Decimal(0)
            last_yes = _decimal(market.get("last_price_dollars"))
            for side in ("yes", "no"):
                snap = Snapshot(
                    at=at,
                    bid=_decimal(market.get(f"{side}_bid_dollars")),
                    ask=_decimal(market.get(f"{side}_ask_dollars")),
                    last=(
                        None
                        if last_yes is None or last_yes == 0
                        else last_yes
                        if side == "yes"
                        else 1 - last_yes
                    ),
                    volume=volume,
                )
                history = series[(ticker, side)]
                previous = history[-1] if history else None
                if previous is None or (
                    previous.volume,
                    previous.ask,
                    previous.last,
                ) != (snap.volume, snap.ask, snap.last):
                    history.append(snap)
    return series


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--db", default="data/research.db", type=Path)
    parser.add_argument("--raw-dir", default="data/raw", type=Path)
    parser.add_argument("--out", default=None, type=Path)
    parser.add_argument(
        "--placed-after",
        default=None,
        type=datetime.fromisoformat,
        help="only place orders from observations at or after this ISO-8601 instant",
    )
    args = parser.parse_args(argv)

    sides = load_sides(args.db)
    if not sides:
        print(json.dumps({"error": "no scored observations"}))
        return 1
    since = min(o.at for s in sides.values() for o in s.observations) - timedelta(minutes=5)
    snapshots = load_snapshots(args.raw_dir, {ticker for ticker, _ in sides}, since)
    now = max(snap.at for history in snapshots.values() for snap in history)
    report = {
        "methodology_version": METHODOLOGY_VERSION,
        "generated_at": now.isoformat(),
        "sides_with_observations": len(sides),
        "sides_with_snapshots": sum(1 for key in sides if snapshots.get(key)),
        "placed_after": args.placed_after.isoformat() if args.placed_after else None,
        "by_margin": {},
    }
    for margin in MARGINS:
        results = [
            result
            for key, side in sides.items()
            if (
                result := simulate_side(
                    side, snapshots.get(key, []), now, margin, args.placed_after
                )
            )
            is not None
        ]
        by_line: dict[str, list[dict]] = defaultdict(list)
        for result in results:
            by_line[result["line_source"]].append(result)
        report["by_margin"][str(margin)] = {
            "summary": summarize(results),
            "by_line_source": {k: summarize(v) for k, v in sorted(by_line.items())},
        }
    if args.out:
        args.out.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
