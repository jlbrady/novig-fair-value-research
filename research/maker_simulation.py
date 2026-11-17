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

``maker-sim-v1`` adds a second policy, ``fresh_reference`` (the candidate rules for
``ssd-paper-maker`` 1.1.0), beside the frozen v0 policy:

* **staleness cancel**: a resting bid is cancelled ``stale_after`` (120 s) after its last
  confirmation by a valid observation, unless a valid observation confirms it first. A
  Pinnacle line that is withdrawn, lags its market, or stops being scanned produces no valid
  observation, so the bid comes down instead of resting on a price nobody is updating
  (v0 left such bids up for hours, and they were filled when the market moved through them);
* **re-quote**: after any cancel the side may bid again at the next valid observation; at
  most one fill per side;
* **every started fill is scored**: ``scored_net_clv`` is the Pinnacle closing-line value
  when a close exists, else the Kalshi proxy ``kalshi_close_mid - b - fee``, the mid of the
  side's last snapshot within 30 minutes before the start. v0's headline dropped fills with
  no Pinnacle close ("censored"), which were mostly the stale ones.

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

METHODOLOGY_VERSION = "maker-sim-v1"
STALE_AFTER = timedelta(seconds=120)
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


def kalshi_close_mid(snapshots: list[Snapshot], start: datetime) -> Decimal | None:
    """Mid of the side's last two-sided snapshot within CLOSE_WINDOW before ``start``."""

    for snap in reversed(snapshots):
        if snap.at >= start:
            continue
        if start - snap.at > CLOSE_WINDOW:
            return None
        if snap.bid is not None and snap.ask is not None:
            return (snap.bid + snap.ask) / 2
    return None


def _score(result: dict, bid: Decimal, fee: Decimal, snapshots, side: Side, now: datetime):
    """Add the Kalshi proxy and the every-fill score to a result dict, in place."""

    mid = kalshi_close_mid(snapshots, side.start) if now >= side.start else None
    result["kalshi_close_mid"] = str(mid) if mid is not None else None
    filled = result["filled_at"] is not None and now >= side.start
    proxy = mid - bid - fee if filled and mid is not None else None
    result["kalshi_net_clv"] = str(proxy) if proxy is not None else None
    if not filled:
        result["scored_net_clv"], result["score_source"] = None, None
    elif result.get("maker_net_clv") is not None:
        result["scored_net_clv"], result["score_source"] = result["maker_net_clv"], "pinnacle"
    elif proxy is not None:
        result["scored_net_clv"], result["score_source"] = str(proxy), "kalshi_mid"
    else:
        result["scored_net_clv"], result["score_source"] = None, "unscored"
    return result


def reference_age_at(valid: list[Observation], at: datetime) -> float | None:
    """Seconds since the last valid observation at or before ``at``."""

    before = [o.at for o in valid if o.at <= at]
    return (at - before[-1]).total_seconds() if before else None


def simulate_side_v0(side, snapshots, now, margin, placed_after=None):
    """The frozen v0 policy as a list of at most one order, scored on every fill."""

    result = simulate_side(side, snapshots, now, margin, placed_after)
    if result is None:
        return []
    valid = [o for o in side.observations if o.valid and o.at < side.start]
    bid, fee = Decimal(result["bid"]), Decimal(result["maker_fee_per_contract"])
    filled = _ts(result["filled_at"]) if result["filled_at"] else None
    result["reference_age_at_fill"] = reference_age_at(valid, filled) if filled else None
    result["end_reason"] = "cancel_ev" if result["cancelled_at"] else "start"
    return [_score(result, bid, fee, snapshots, side, now)]


def simulate_side_v1(
    side: Side,
    snapshots: list[Snapshot],
    now: datetime,
    margin: Decimal,
    placed_after: datetime | None = None,
    stale_after: timedelta = STALE_AFTER,
) -> list[dict]:
    """``fresh_reference`` policy: staleness cancel, re-quote, at most one fill per side."""

    valid = [o for o in side.observations if o.valid and o.at < side.start]
    close = valid[-1] if valid else None
    closed = now >= side.start and close is not None and side.start - close.at <= CLOSE_WINDOW
    results: list[dict] = []
    i = 0
    while i < len(valid):
        placed = valid[i]
        if placed_after is not None and placed.at < placed_after:
            i += 1
            continue
        bid = choose_bid(placed.robust_fair, placed.ask, margin)
        if bid is None:
            i += 1
            continue
        fee = order_fee_per_contract(bid, MAKER_COEFFICIENT)
        # Walk confirmations until an EV cancel, a staleness gap, or the start.
        confirmed, end, reason, j = placed.at, side.start, "start", i + 1
        while j < len(valid):
            o = valid[j]
            if o.at - confirmed > stale_after:
                end, reason = confirmed + stale_after, "cancel_stale"
                break
            if o.robust_fair - bid - fee <= margin:
                end, reason = o.at, "cancel_ev"
                break
            confirmed, j = o.at, j + 1
        else:
            if side.start - confirmed > stale_after:
                end, reason = confirmed + stale_after, "cancel_stale"
        end = min(end, side.start)
        filled_at = fill_time(bid, placed.at, end, snapshots)
        result = {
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
            "cancelled_at": end.isoformat() if reason != "start" and not filled_at else None,
            "end_reason": "filled" if filled_at else reason,
            "filled_at": filled_at.isoformat() if filled_at else None,
            "reference_age_at_fill": reference_age_at(valid, filled_at) if filled_at else None,
            "status": "closed" if closed else "awaiting_close" if now < side.start else "censored",
            "close_fair": str(close.fair) if closed else None,
            "maker_net_clv": str(close.fair - bid - fee) if closed and filled_at else None,
            "taker_net_clv": None,
            "fair_move_after_fill": (
                str(close.fair - next(o.fair for o in valid if o.at >= filled_at))
                if closed and filled_at and any(o.at >= filled_at for o in valid)
                else None
            ),
        }
        results.append(_score(result, bid, fee, snapshots, side, now))
        if filled_at:
            break
        # Re-quote from the next valid observation at or after the cancel.
        i = (
            j
            if reason == "cancel_ev"
            else next((k for k in range(j, len(valid)) if valid[k].at >= end), len(valid))
        )
    return results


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
        **every_fill_summary(results),
    }


def every_fill_summary(results: list[dict]) -> dict:
    """Every fill whose event has started, however it is scored (the 1.1.0 primary metric)."""

    started = [r for r in results if r["filled_at"] and r["status"] != "awaiting_close"]
    sources: dict[str, int] = defaultdict(int)
    for r in started:
        sources[r.get("score_source") or "unscored"] += 1
    ages = [
        r["reference_age_at_fill"] for r in started if r.get("reference_age_at_fill") is not None
    ]
    return {
        "fills_started": len(started),
        "fills_by_score_source": dict(sorted(sources.items())),
        "fills_reference_older_than_180s": sum(1 for a in ages if a > 180),
        "scored_net_clv_every_fill": _clustered(started, "scored_net_clv"),
        "kalshi_net_clv_every_fill": _clustered(started, "kalshi_net_clv"),
        "end_reasons": dict(sorted(_count(r["end_reason"] for r in results).items())),
    }


def _count(values) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for value in values:
        counts[value] += 1
    return counts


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

    compressed = sorted(raw_dir.glob(f"{stream}-*.jsonl.gz"))
    done = {path.with_suffix("") for path in compressed}
    pending = [p for p in raw_dir.glob(f"{stream}-*.jsonl") if p not in done]
    rotated = sorted([*compressed, *pending])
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
    policies = {
        "v0_frozen": lambda side, snaps, margin: simulate_side_v0(
            side, snaps, now, margin, args.placed_after
        ),
        "v1_fresh_reference": lambda side, snaps, margin: simulate_side_v1(
            side, snaps, now, margin, args.placed_after
        ),
        # Sensitivity only, not a candidate: the same rules with a 5-minute staleness limit.
        "v1_stale_after_300s": lambda side, snaps, margin: simulate_side_v1(
            side, snaps, now, margin, args.placed_after, timedelta(seconds=300)
        ),
    }
    report["stale_after_seconds"] = STALE_AFTER.total_seconds()
    for name, policy in policies.items():
        report["by_margin"][name] = {}
        for margin in MARGINS:
            results = [
                result
                for key, side in sides.items()
                for result in policy(side, snapshots.get(key, []), margin)
            ]
            by_line: dict[str, list[dict]] = defaultdict(list)
            for result in results:
                by_line[result["line_source"]].append(result)
            report["by_margin"][name][str(margin)] = {
                "summary": summarize(results),
                "by_line_source": {k: summarize(v) for k, v in sorted(by_line.items())},
            }
    if args.out:
        args.out.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
