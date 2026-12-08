"""Replay every best-venue paper strategy over the saved scan rows (owner, 2026-12-08).

    nice -n 19 python research/replay_research_strategies.py --from-db   # on the server
    python research/replay_research_strategies.py --rows DIR --ladders a.json b.json \\
        --live-trades trades.json --out out.json                         # anywhere

On the server it runs daily (``deploy/cron-sillysportsdash``) and writes
``derived/research_replay.json``, which the trade closing-line report serves
(``research_replay``); ``--from-db`` reads the stored closing ladders and the live
``ssd-paper-ev-best`` entries read-only, plus ``derived/replay_closing_ladders.json`` (games
before 2026-12-05, from ``research/replay_closing_ladders.py``).

"Backfill all research strategies with our available data as possible. Ensure invalid data
or extreme (assuming incorrect) outliers are not included and do not skew the data."

The research strategies (``nfr.paper_research``) started trading on 2026-12-07, so each has a
handful of closed games. Every scan's rows are saved (``derived/board_census_rows*.jsonl[.gz]``
for Kalshi, ``derived/venue_census_rows*`` for Novig and ProphetX, from 2026-12-02), so this
replays each strategy scan by scan through the production code: ``assess_candidate`` (the
best-venue rules at $10), each strategy's own gate, the best-venue ranking, one position per
event and the 50-open cap. ``ssd-paper-ev-best`` is replayed too, as a check: its replayed
entries are compared with the ones it really made.

What differs from the live runner, all stated in the output:

* History gates (lead, steam, persist) read the side's earlier scan rows instead of stored
  observations. A row the store skipped was an exact repeat of the stored one
  (``nfr.services.record.unchanged_repeat``), and a row with robust fair above the ask is
  always stored, so both give the same numbers.
* A replayed position counts as open until 3 h after the start (the live one until it
  settles) for the 50-open cap.
* The scan time is the Kalshi read time (live: the moment scoring started, seconds later).

Close (``clv-trades-v3`` priority): Pinnacle's closing ladder at the exact line, else the side's
last valid scan row in the 30 min before the start and after the entry, else the line
converted from the closing ladder (``nfr.trade_close.score_trade``). Ladders come from the
database (``reference_ladders``, kept from 2026-12-05) and, for earlier games, from the saved
Owls reads (``--ladders``, written by ``research/replay_closing_ladders.py``).

Excluded, counted and listed, never silently dropped (repository rule):

* the integrity flags of ``nfr.services.trade_integrity``: ``wrong_game_mapping`` (the Kalshi
  series belongs to another league), ``implausible_entry_price`` (fair - price over 15c);
  entries after the start or on a reference over 120 s old cannot occur (the eligibility
  rules refuse them);
* ``implausible_close_move``: the closing fair is more than :data:`MAX_FAIR_MOVE` from the
  entry fair (no pre-game move that large is plausible on a main line; such a close is a
  mapping or feed error).

Paper research only: nothing here places, sizes or blocks a trade, and nothing is written to
the database.
"""

from __future__ import annotations

import argparse
import glob
import gzip
import json
import statistics
from collections import Counter, defaultdict, deque
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from nfr import line_conversion, paper_lead, paper_research
from nfr.paper_best import (
    BEST,
    BEST_MAX_OPEN,
    BestVariant,
    assess_candidate,
    rank_key,
    row_ticker,
    row_venue,
)
from nfr.persistence.identity import event_identity_key, public_id
from nfr.services.trade_integrity import MAX_PLAUSIBLE_EDGE
from nfr.sports import series_league
from nfr.trade_close import CLOSE_WINDOW, FIRST_SIDE, _side_probabilities, _strike_key, score_trade
from nfr.venues.fees import load_venue_fees

REPLAY_VERSION = "replay-1.0.0"
# Earlier scan rows kept per side: the longest look-back of any gate (lead: 15 min).
HISTORY = timedelta(minutes=16)
# A replayed position counts toward the 50-open cap until this long after the start.
OPEN_AFTER_START = timedelta(hours=3)
# A closing fair further than this from the entry fair is treated as a data error.
MAX_FAIR_MOVE = Decimal("0.15")
MIN_EVENTS_FOR_EVIDENCE = 30
# Scans replayed from (owner, 2026-12-08: no data poisoned by earlier bugs). Older rows sit in
# one 441 MB segment from 2026-09-18, scored by earlier pricer versions and before the
# withdrawn-alternate-line fix; Novig and ProphetX rows start on 2026-12-02.
DEFAULT_SINCE = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
# Address-space cap (the server's runner container is shared; research/mapping_audit.py).
MAX_MEMORY_MB = 900


def _dec(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value)) if value not in (None, "", "None") else None
    except ArithmeticError:
        return None


def _time(value: Any) -> datetime | None:
    if not value:
        return None
    moment = datetime.fromisoformat(str(value))
    return moment if moment.tzinfo is not None else None


def side_key(row: dict) -> tuple:
    return (
        row_venue(row),
        str(row_ticker(row) or ""),
        str(row.get("venue_outcome_id") or ""),
        str(row.get("side") or "").upper(),
    )


def event_id_of(row: dict) -> str | None:
    start = _time(row.get("scheduled_start"))
    if start is None or not row.get("home_team") or not row.get("away_team"):
        return None
    return public_id(
        event_identity_key(
            row.get("sport"), row.get("league"), start, row["home_team"], row["away_team"]
        )
    )


def _lines(path: str):
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt") as handle:
        for line in handle:
            try:
                yield json.loads(line)
            except ValueError:
                continue  # a partial last line of a file copied while being written


def _segments(rows_dir: Path, stem: str, since: datetime | None = None) -> list[str]:
    """Rotated segments in time order, then the live file (a .jsonl with a .gz is skipped).
    A segment is named by its rotation time, the end of what it holds: one rotated before
    ``since`` is not read."""

    rotated = sorted(glob.glob(str(rows_dir / f"{stem}-*.jsonl.gz")))
    plain = [
        p
        for p in sorted(glob.glob(str(rows_dir / f"{stem}-*.jsonl")))
        if not Path(p + ".gz").exists()
    ]
    live = [str(rows_dir / f"{stem}.jsonl")] if (rows_dir / f"{stem}.jsonl").exists() else []

    def rotated_at(path: str) -> datetime | None:
        stamp = Path(path).name.removeprefix(f"{stem}-").split(".")[0]
        try:
            return datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        except ValueError:
            return None

    kept = [
        p
        for p in sorted(rotated + plain)
        if since is None or (at := rotated_at(p)) is None or at >= since
    ]
    return kept + live


def kalshi_polls(paths):
    """(poll start, Kalshi read time, rows) per scan, in file order."""

    current, rows, read = None, [], None
    for path in paths:
        for row in _lines(path):
            poll = row.get("poll_started_at")
            if poll != current:
                if rows:
                    yield _time(current), read, rows
                current, rows, read = poll, [], None
            rows.append(row)
            received = _time(row.get("received_at"))
            if received is not None and (read is None or received > read):
                read = received
    if rows:
        yield _time(current), read, rows


class History:
    """Each side's scan rows of the last :data:`HISTORY`: (time, robust fair, ask)."""

    def __init__(self) -> None:
        self.rows: dict[tuple, deque] = defaultdict(deque)

    def add(self, now: datetime, batch) -> None:
        for row in batch:
            robust, ask = _dec(row.get("robust_fair_probability")), _dec(row.get("ask"))
            if robust is None or ask is None or row.get("fair_valid") is not True:
                continue
            series = self.rows[side_key(row)]
            series.append((now, robust, ask))
            while series and series[0][0] < now - HISTORY:
                series.popleft()

    def prune(self, now: datetime) -> None:
        for key in [k for k, s in self.rows.items() if not s or s[-1][0] < now - HISTORY]:
            del self.rows[key]

    def latest(self, key, earliest, latest):
        found = None
        for moment, robust, ask in self.rows.get(key, ()):
            if earliest <= moment <= latest:
                found = (moment, robust, ask)
        return found


def install_history(history: History) -> None:
    """Point the gates' stored-quote lookup at the replayed scan rows."""

    def current_and_earlier(scoped, row, outcome, *, earliest, latest):
        found = history.latest(side_key(row), earliest, latest)
        current = SimpleNamespace(market_id=side_key(row))
        if found is None:
            return current, None
        moment, robust, ask = found
        return current, SimpleNamespace(
            observed_at=moment,
            market_price=ask,
            allowances={"robust_fair_probability": str(robust)},
        )

    paper_lead.current_and_earlier = current_and_earlier
    paper_research.current_and_earlier = current_and_earlier


def integrity_flag(row: dict) -> str | None:
    """``nfr.services.trade_integrity.problem`` for a replayed entry (entry-time checks)."""

    code = row.get("series_ticker") if row_venue(row) == "kalshi" else None
    code = code or str(row.get("settlement_ref_ticker") or "").split("-")[0] or None
    owner = series_league(code) if code else None
    if owner is not None and owner != row.get("league"):
        return "wrong_game_mapping"
    fair, ask = _dec(row.get("fair_probability")), _dec(row.get("ask"))
    if fair is not None and ask is not None and fair - ask > MAX_PLAUSIBLE_EDGE:
        return "implausible_entry_price"
    return None


class Strategy:
    def __init__(self, variant: BestVariant) -> None:
        self.variant = variant
        self.events: set[str] = set()
        self.keys: set[str] = set()
        self.open: list[datetime] = []  # starts of positions counted as open
        self.trades: list[dict] = []
        self.blocked_by_cap = 0


def decide(strategy: Strategy, batch, candidates, events, now) -> None:
    """``nfr.paper_best.process_best`` for one scan, in memory."""

    variant = strategy.variant
    cands = [replace(c, keys=set(c.keys)) for c in candidates]
    gated: dict[int, dict] = {}
    if variant.gate is not None:
        for c in cands:
            if c.qualified:
                reason, details = variant.gate(None, batch[c.index], {}, now, c)
                gated[c.index] = details
                if reason is not None:
                    c.qualified, c.reason = False, reason
    groups: dict[str, list] = defaultdict(list)
    for c in cands:
        if events[c.index] is not None:
            groups[events[c.index]].append(c)
    strategy.open = [s for s in strategy.open if s + OPEN_AFTER_START > now]
    for event_id in sorted(groups, key=lambda e: min(rank_key(c) for c in groups[e])):
        members = sorted(groups[event_id], key=rank_key)
        qualified = [c for c in members if c.qualified]
        if not qualified:
            continue
        chosen = qualified[0]
        keys = set().union(*(c.keys for c in members))
        if event_id in strategy.events or keys & strategy.keys:
            continue
        if len(strategy.open) >= BEST_MAX_OPEN:
            strategy.blocked_by_cap += 1
            continue
        row = batch[chosen.index]
        start = _time(row.get("scheduled_start"))
        strategy.events.add(event_id)
        strategy.keys |= keys
        strategy.open.append(start)
        strategy.trades.append(
            {
                "strategy_id": variant.strategy_id,
                "event_id": event_id,
                "side_key": side_key(row),
                "venue": chosen.venue,
                "ticker": row_ticker(row),
                "league": row.get("league"),
                "market_type": row.get("market_type"),
                "strike": row.get("strike"),
                "selection": str(row.get("side") or "").upper(),
                "game": f"{row.get('away_team')} at {row.get('home_team')}",
                "scheduled_start": start,
                "entered_at": now,
                "entry_price": chosen.ask,
                "entry_fee": chosen.fee_per_contract,
                "entry_ev": chosen.ev_per_contract,
                "entry_robust_fair": _dec(row.get("robust_fair_probability")),
                "entry_fair_proportional": _dec(row.get("fair_probability")),
                "source_age_seconds": _dec(row.get("source_age_seconds")),
                "integrity_flag": integrity_flag(row),
                "gate": gated.get(chosen.index),
            }
        )


def replay(rows_dir: Path, *, since: datetime | None = None, until: datetime | None = None):
    fees = load_venue_fees()
    history = History()
    install_history(history)
    strategies = [Strategy(v) for v in (BEST, *paper_research.VARIANTS)]
    closes: dict[tuple, tuple[datetime, Decimal, Decimal | None]] = {}
    venue_iter = (
        row
        for path in _segments(rows_dir, "venue_census_rows", since)
        for row in _lines(path)
        if row.get("received_at")
    )
    pending_venue = next(venue_iter, None)
    polls = kalshi_polls(_segments(rows_dir, "board_census_rows", since))
    current = next(polls, None)
    coverage = {"scans": 0, "first": None, "last": None, "gaps_over_10min": []}
    previous_now = None
    while current is not None:
        upcoming = next(polls, None)
        poll, now, kalshi_rows = current
        boundary = upcoming[0] if upcoming is not None else None
        venue_rows = []
        while pending_venue is not None:
            received = _time(pending_venue["received_at"])
            if boundary is not None and received >= boundary:
                break
            if poll is None or received >= poll:
                venue_rows.append(pending_venue)
            pending_venue = next(venue_iter, None)
        current = upcoming
        if now is None or (since and now < since) or (until and now >= until):
            continue
        batch = kalshi_rows + venue_rows
        coverage["scans"] += 1
        coverage["first"] = coverage["first"] or now
        coverage["last"] = now
        if previous_now is not None and now - previous_now > timedelta(minutes=10):
            coverage["gaps_over_10min"].append([previous_now.isoformat(), now.isoformat()])
        previous_now = now
        # Close candidates: the last valid row of each side in the final 30 min.
        for row in batch:
            start = _time(row.get("scheduled_start"))
            robust = _dec(row.get("robust_fair_probability"))
            if (
                start is not None
                and robust is not None
                and row.get("fair_valid") is True
                and _dec(row.get("ask")) is not None
                and now < start <= now + CLOSE_WINDOW
            ):
                closes[side_key(row)] = (now, robust, _dec(row.get("fair_probability")))
        indexes = [
            i
            for i, row in enumerate(batch)
            if (r := _dec(row.get("robust_fair_probability"))) is not None
            and (a := _dec(row.get("ask"))) is not None
            and r > a
        ]
        candidates = [assess_candidate(batch[i], i, now=now, fees_by_venue=fees) for i in indexes]
        if any(c.qualified for c in candidates):
            events = {i: event_id_of(batch[i]) for i in indexes}
            for strategy in strategies:
                decide(strategy, batch, candidates, events, now)
        history.add(now, batch)
        if coverage["scans"] % 200 == 0:
            history.prune(now)
    return strategies, closes, coverage


def _worse_toward(selection: str, target: Decimal, bound: Decimal) -> bool:
    """True when moving the line from ``bound`` to ``target`` makes ``selection`` less likely
    (a home spread is the home team's points; a total is the total)."""

    if selection in ("HOME", "UNDER"):
        return target < bound
    return target > bound


def bounded_close(trade: dict, ladder) -> dict | None:
    """A close beyond the validated conversion range, bounded (``nfr.trade_close`` cannot
    score it). The side's probability is monotonic in the line, so its probability at the
    trade's line is at most (or at least) the one converted to the farthest validated line
    in that direction: an upper bound when the line moved against the side, else a lower one.
    Used only for the sensitivity figure, never for the headline closing-line value."""

    if ladder is None or trade["market_type"] not in ("SPREAD", "TOTAL"):
        return None
    model = line_conversion.model_for(trade["league"], trade["market_type"])
    lines = {k: v for k, v in (ladder.lines or {}).items() if v.get("valid")}
    if model is None or not lines:
        return None
    target = Decimal(_strike_key(trade["strike"]))
    anchor = min(lines, key=lambda key: (abs(Decimal(key) - target), key))
    reach = line_conversion.max_points(model, anchor)
    if abs(target - Decimal(anchor)) <= reach:
        return None
    step = reach if target > Decimal(anchor) else -reach
    bound_line = Decimal(anchor) + step
    converted = {}
    for name, value in (lines[anchor].get("p") or {}).items():
        moved = line_conversion.convert(
            trade["league"],
            trade["market_type"],
            anchor_strike=Decimal(anchor),
            anchor_probability=Decimal(str(value)),
            target_strike=bound_line,
            game_total=ladder.game_total,
        )
        if moved is None:
            return None
        converted[name] = moved
    first = trade["selection"] == FIRST_SIDE[trade["market_type"]]
    probabilities = _side_probabilities({"p": converted}, first)
    if not probabilities:
        return None
    fair = min(probabilities.values())
    return {
        "bound": "upper" if _worse_toward(trade["selection"], target, bound_line) else "lower",
        "bound_line": str(bound_line),
        "net_clv": fair - trade["entry_price"] - (trade["entry_fee"] or Decimal(0)),
    }


def close_of(trade: dict, ladders: dict, closes: dict) -> dict:
    """``clv-trades-v3`` close of a replayed entry."""

    start = trade["scheduled_start"]
    ladder = ladders.get(f"{trade['event_id']}:{trade['market_type']}")
    if ladder is not None and ladder.observed_at >= start:
        ladder = None
    scored = score_trade(
        league=trade["league"],
        market_type=trade["market_type"],
        strike=trade["strike"],
        selection=trade["selection"],
        scheduled_start=start,
        entry_price=trade["entry_price"],
        entry_fee=trade["entry_fee"] or Decimal(0),
        entry_fair=trade["entry_robust_fair"],
        entry_main_line=None,
        ladder=ladder,
    )
    fee = trade["entry_fee"] or Decimal(0)
    if scored["method"] == "exact":
        source, fair, proportional = (
            "pinnacle_exact",
            scored["close_fair_probability"],
            scored["close_fair_proportional"],
        )
    else:
        observed = closes.get(trade["side_key"])
        if observed is not None and observed[0] > trade["entered_at"]:
            source, fair, proportional = "venue_observation", observed[1], observed[2]
        elif scored["method"] == "converted":
            source, fair, proportional = (
                "pinnacle_converted",
                scored["close_fair_probability"],
                scored["close_fair_proportional"],
            )
        else:
            return {
                "status": "censored",
                "close_source": None,
                "reason": scored["reason"],
                "bounded": bounded_close(trade, ladder),
            }
    entry_fair = trade["entry_robust_fair"]
    return {
        "status": "closed",
        "close_source": source,
        "close_fair_probability": fair,
        "net_clv": fair - trade["entry_price"] - fee,
        "net_clv_proportional": (
            proportional - trade["entry_price"] - fee if proportional is not None else None
        ),
        "fair_move": fair - entry_fair if entry_fair is not None else None,
    }


def _mean(values):
    return sum(values, Decimal(0)) / len(values) if values else None


def summarize(items: list[dict]) -> dict[str, Any]:
    """Event-weighted closing-line value of closed, valid items (per contract, dollars)."""

    closed = [i for i in items if i["status"] == "closed"]
    by_event: dict[str, list] = defaultdict(list)
    for item in closed:
        by_event[item["event_id"]].append(item["net_clv"])
    means = [_mean(v) for v in by_event.values()]
    error = (
        Decimal(str(statistics.stdev(float(m) for m in means))) / Decimal(len(means)).sqrt()
        if len(means) > 1
        else None
    )
    proportional: dict[str, list] = defaultdict(list)
    for item in closed:
        if item.get("net_clv_proportional") is not None:
            proportional[item["event_id"]].append(item["net_clv_proportional"])
    net = [i["net_clv"] for i in closed]
    moves = [i["fair_move"] for i in closed if i.get("fair_move") is not None]
    return {
        "trades": len(items),
        "closed": len(closed),
        "censored": sum(i["status"] == "censored" for i in items),
        "awaiting_close": sum(i["status"] == "awaiting_close" for i in items),
        "closed_events": len(by_event),
        "mean_net_clv_by_event": _str(_mean(means)),
        "standard_error_by_event": _str(error),
        "median_net_clv": _str(Decimal(str(statistics.median(net))) if net else None),
        "positive_share": _str(Decimal(sum(v > 0 for v in net)) / len(net) if net else None),
        "mean_fair_move": _str(_mean(moves)),
        "mean_net_clv_by_event_proportional": _str(
            _mean([_mean(v) for v in proportional.values()])
        ),
        "mean_entry_price": _str(_mean([i["entry_price"] for i in items])),
        # Unscorable closes (the line moved past the validated conversion range): which way,
        # and the closing-line value with them included at their bound (sensitivity only).
        "censored_line_moved": dict(
            Counter(
                "against" if i["bounded"]["bound"] == "upper" else "for"
                for i in items
                if i["status"] == "censored" and i.get("bounded")
            )
        ),
        "mean_net_clv_by_event_with_bounds": _str(_with_bounds(items)),
        "sample_sufficient": len(by_event) >= MIN_EVENTS_FOR_EVIDENCE,
    }


def _with_bounds(items: list[dict]) -> Decimal | None:
    by_event: dict[str, list] = defaultdict(list)
    for item in items:
        if item["status"] == "closed":
            by_event[item["event_id"]].append(item["net_clv"])
        elif item["status"] == "censored" and item.get("bounded"):
            by_event[item["event_id"]].append(item["bounded"]["net_clv"])
    return _mean([_mean(v) for v in by_event.values()])


def _str(value):
    return str(value) if value is not None else None


def evaluate(strategies, closes, ladders, *, now: datetime) -> dict[str, Any]:
    out: dict[str, Any] = {"by_strategy": {}, "excluded": [], "trades": []}
    for strategy in strategies:
        valid = []
        excluded = Counter()
        for trade in strategy.trades:
            if trade["scheduled_start"] > now:
                item = {**trade, "status": "awaiting_close"}
            else:
                item = {**trade, **close_of(trade, ladders, closes)}
            flag = trade["integrity_flag"]
            if (
                flag is None
                and item["status"] == "closed"
                and abs(item["fair_move"] or 0) > (MAX_FAIR_MOVE)
            ):
                flag = "implausible_close_move"
            item["excluded"] = flag
            out["trades"].append(item)
            if flag is not None:
                excluded[flag] += 1
                out["excluded"].append(item)
                continue
            valid.append(item)
        sources = Counter(i.get("close_source") for i in valid if i["status"] == "closed")
        out["by_strategy"][strategy.variant.strategy_id] = {
            **summarize(valid),
            "excluded": dict(excluded),
            "blocked_by_open_cap": strategy.blocked_by_cap,
            "close_sources": dict(sources),
            "by_close_source": {
                name: summarize([i for i in valid if i.get("close_source") == name])
                for name in ("pinnacle_exact", "venue_observation", "pinnacle_converted")
            },
        }
    return out


def compare_with_live(replayed: list[dict], live_trades: list[dict], *, since, until):
    """How closely the replayed ``ssd-paper-ev-best`` matches the entries it really made."""

    live = {
        t["event_id"]: t
        for t in live_trades
        if t["strategy_id"] == BEST.strategy_id
        and t.get("entry_audit") is None
        and since <= _time(t["opened_at"]) < until
    }
    mine = {t["event_id"]: t for t in replayed if t["strategy_id"] == BEST.strategy_id}
    both = set(live) & set(mine)
    same_bet = [
        e
        for e in both
        if (live[e]["venue"], live[e]["selection"], str(live[e]["market_type"]))
        == (mine[e]["venue"], mine[e]["selection"], str(mine[e]["market_type"]))
        and _dec(live[e]["strike"]) == _dec(mine[e]["strike"])
    ]
    minutes = [
        abs((_time(live[e]["opened_at"]) - mine[e]["entered_at"]).total_seconds()) / 60
        for e in same_bet
    ]
    return {
        "live_events": len(live),
        "replayed_events": len(mine),
        "both": len(both),
        "only_live": len(set(live) - set(mine)),
        "only_replayed": len(set(mine) - set(live)),
        "same_bet": len(same_bet),
        "median_entry_gap_minutes": round(statistics.median(minutes), 1) if minutes else None,
    }


def load_ladders(paths, extra: list[dict] = ()) -> dict[str, SimpleNamespace]:
    items = [item for path in paths for item in json.loads(Path(path).read_text())]
    ladders: dict[str, SimpleNamespace] = {}
    for item in [*items, *extra]:
        lines, observed = item["lines"], item["observed_at"]
        ladder = SimpleNamespace(
            observed_at=observed if isinstance(observed, datetime) else _time(observed),
            main_strike=_dec(item.get("main_strike")),
            game_total=_dec(item.get("game_total")),
            lines=json.loads(lines) if isinstance(lines, str) else lines,
        )
        key = item.get("ladder_id") or f"{item['event_id']}:{item['market_type']}"
        known = ladders.get(key)
        if known is None or known.observed_at < ladder.observed_at:
            ladders[key] = ladder
    return ladders


def from_database(database_url: str | None = None) -> tuple[list[dict], list[dict]]:
    """Stored closing ladders and live trades (read-only), in the ``--ladders`` and
    ``--live-trades`` shapes."""

    from sqlalchemy import select

    from nfr.persistence import db
    from nfr.persistence.models import DemoTradeRow, MarketRow, ReferenceLadderRow

    with db.session_scope(database_url, read_only=True) as scoped:
        ladders = [
            {
                "ladder_id": row.ladder_id,
                "event_id": row.event_id,
                "market_type": row.market_type,
                "observed_at": row.observed_at.replace(tzinfo=row.observed_at.tzinfo or UTC),
                "main_strike": row.main_strike,
                "game_total": row.game_total,
                "lines": row.lines,
            }
            for row in scoped.scalars(select(ReferenceLadderRow))
        ]
        trades = [
            {
                "event_id": trade.event_id,
                "strategy_id": trade.strategy_id,
                "entry_audit": trade.entry_audit,
                "opened_at": trade.opened_at.replace(tzinfo=trade.opened_at.tzinfo or UTC),
                "venue": trade.venue or "kalshi",
                "selection": trade.selection,
                "market_type": market.market_type,
                "strike": market.strike,
            }
            for trade, market in scoped.execute(
                select(DemoTradeRow, MarketRow)
                .join(MarketRow, MarketRow.market_id == DemoTradeRow.market_id)
                .where(DemoTradeRow.strategy_id == BEST.strategy_id)
            ).all()
        ]
    return ladders, trades


def _jsonable(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, tuple):
        return list(value)
    return value


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rows", type=Path, default=Path("data/derived"))
    parser.add_argument("--ladders", nargs="*", default=[], help="ladder JSON lists")
    parser.add_argument("--live-trades", help="JSON list of live trades, for the check")
    parser.add_argument("--since", default=DEFAULT_SINCE.isoformat(), help="first scan (ISO)")
    parser.add_argument("--until", help="scans before this (ISO time)")
    parser.add_argument("--now", help="games started before this are scored (ISO time)")
    parser.add_argument("--out", type=Path, help="default: <rows>/research_replay.json")
    parser.add_argument(
        "--from-db",
        action="store_true",
        help="server: rows, ladders and live trades from the data directory and database",
    )
    parser.add_argument("--max-memory-mb", type=int, default=MAX_MEMORY_MB)
    args = parser.parse_args(argv)
    if args.max_memory_mb > 0:  # allocations past it raise MemoryError in this process only
        import resource

        limit = args.max_memory_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    db_ladders: list[dict] = []
    live: list[dict] | None = None
    if args.from_db:
        from nfr.config import Settings

        args.rows = Path(Settings().data_dir) / "derived"
        rebuilt = args.rows / "replay_closing_ladders.json"
        args.ladders = [*args.ladders, *([str(rebuilt)] if rebuilt.exists() else [])]
        db_ladders, live = from_database()
    elif args.live_trades:
        live = json.loads(Path(args.live_trades).read_text())
    out = args.out or args.rows / "research_replay.json"
    since, until = _time(args.since), _time(args.until)
    now = _time(args.now) or datetime.now(UTC)
    strategies, closes, coverage = replay(args.rows, since=since, until=until)
    ladders = load_ladders(args.ladders, db_ladders)
    result = evaluate(strategies, closes, ladders, now=now)
    output: dict[str, Any] = {
        "methodology_version": REPLAY_VERSION,
        "generated_at": datetime.now(UTC).isoformat(),
        "scored_before": now.isoformat(),
        "coverage": {
            **coverage,
            "first": _jsonable(coverage["first"]),
            "last": _jsonable(coverage["last"]),
            "ladders": len(ladders),
        },
        "rules": {
            "max_fair_move": str(MAX_FAIR_MOVE),
            "max_entry_edge": str(MAX_PLAUSIBLE_EDGE),
            "open_after_start_hours": OPEN_AFTER_START.total_seconds() / 3600,
        },
        "by_strategy": result["by_strategy"],
        "excluded": [
            {k: _jsonable(v) for k, v in item.items() if k != "gate"} for item in result["excluded"]
        ],
    }
    if live is not None:
        output["check_against_live_best"] = compare_with_live(
            result["trades"],
            live,
            since=coverage["first"] or now,
            until=coverage["last"] or now,
        )
    # Written beside, then renamed: the API never reads a half-written file.
    partial = out.with_name(out.name + ".tmp")
    partial.write_text(json.dumps(output, indent=1, default=_jsonable))
    partial.replace(out)
    trades_out = out.with_name(out.stem + "_trades.jsonl")
    with trades_out.open("w") as handle:
        for item in result["trades"]:
            handle.write(json.dumps({k: _jsonable(v) for k, v in item.items()}, default=_jsonable))
            handle.write("\n")
    print(json.dumps({k: output[k] for k in ("coverage",)}, default=_jsonable)[:2000])
    for name, summary in output["by_strategy"].items():
        print(
            f"{name:24} trades {summary['trades']:4} closed games {summary['closed_events']:4} "
            f"CLV {summary['mean_net_clv_by_event']} ± {summary['standard_error_by_event']} "
            f"excluded {summary['excluded']} cap {summary['blocked_by_open_cap']}"
        )
    if "check_against_live_best" in output:
        print("check:", output["check_against_live_best"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
