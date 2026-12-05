"""The close of every paper trade, from Pinnacle's closing ladder (methodology ``close-v2``).

Why this exists (2026-12-05): a third of finished spread and total trades had no closing
value. The game was read to the start, but the trade's own line had left Pinnacle's main line
and was quoted only as an alternate without a per-line timestamp, which the pricer rightly
ignores (``nfr.providers``, the 2026-11-15 withdrawn-alternate defect). Separately, a close
read from a venue observation needs the venue market itself to be read near the start.

So the runner now keeps, for every game starting within :data:`LADDER_WINDOW`, the latest
Pinnacle ladder of its moneyline, spread and total (``ReferenceLadderRow``): every line the
pricer accepted, plus a whole-number main line the pricer cannot use (``push``: an anchor for
conversion only), each line's HOME / OVER probability under every de-vig method, the main line
and the game's total. Nothing is written after the start, so the last row is the closing
ladder. No extra provider request: it is the read the cycle already made.

Once the game starts, each trade is scored once (``TradeCloseRow``):

* ``exact``: the closing ladder quotes the trade's own line. Its robust fair (least favourable
  de-vig) is the closing fair, exactly as the pricer would have computed it.
* ``converted``: the line is not quoted. Its probability is converted from the nearest quoted
  line of the closing ladder with ``nfr.line_conversion`` (Pinnacle-calibrated, per league and
  market type), applied to each de-vig method before taking the least favourable.
* ``none``: no ladder within :data:`CLOSE_WINDOW` of the start, or no conversion model for the
  league; ``reason`` says which.

Net CLV = closing fair - entry price - entry fee per contract, as ``clv-trades-v2``. The line
move is Pinnacle's main line at close minus at entry, in points, signed toward the trade's side.
Paper evidence only: nothing here places, sizes or blocks a trade.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from nfr import line_conversion
from nfr.fair_value import estimate
from nfr.persistence.identity import event_identity_key, public_id
from nfr.persistence.models import (
    DemoTradeRow,
    EventRow,
    MarketRow,
    ObservationRow,
    ReferenceLadderRow,
    TradeCloseRow,
)

METHODOLOGY_VERSION = "close-v2"
# Ladders are kept for games starting within this window of the read.
LADDER_WINDOW = timedelta(minutes=60)
# A ladder read longer than this before the start is not a close (same as clv-trades-v2).
CLOSE_WINDOW = timedelta(minutes=30)
# The runner scores games that started within this long; older ones are the backfill's
# (``research/backfill_trade_closes.py``), so a deploy never marks history as unscorable.
RUNNER_SCORE_HORIZON = timedelta(hours=6)
# Bounded work per cycle.
SCORE_BATCH = 500
FIRST_SIDE = {"SPREAD": "HOME", "TOTAL": "OVER", "MONEY": "HOME"}
SIDES = {"SPREAD": ("HOME", "AWAY"), "TOTAL": ("OVER", "UNDER"), "MONEY": ("HOME", "AWAY")}
MONEY_KEY = "ML"
NO_LADDER = "no Pinnacle ladder recorded for this game"


def _strike_key(strike: Any) -> str:
    """One spelling per line: ``Decimal('-3.50')`` and ``'-3.5'`` are the same key."""

    if strike in (None, "", "None"):
        return MONEY_KEY
    text = format(Decimal(str(strike)).normalize(), "f")
    return "0" if text in ("-0", "0") else text


def ladder_snapshots(
    quotes, now: datetime, risk, *, starting_within: timedelta | None = None
) -> list[dict[str, Any]]:
    """Pinnacle ladders of this read, one per game and two-way market type.

    Each line is priced by ``nfr.fair_value.estimate`` (the pricer's own validity and de-vig),
    so a line is ``valid`` here exactly when the pricer would have used it. Soccer three-way
    moneylines are not two-way and are skipped. ``starting_within`` limits the work to games
    starting that soon (the runner: :data:`LADDER_WINDOW`).
    """

    pairs: dict[str, list] = defaultdict(list)
    for quote in quotes:
        start = quote.market.event.scheduled_start
        if starting_within is None or now < start <= now + starting_within:
            pairs[quote.market.key].append(quote)
    games: dict[tuple, dict[str, Any]] = {}
    for pair in pairs.values():
        market = pair[0].market
        if market.market_type not in SIDES or market.period != "FULL_GAME":
            continue
        if {q.side for q in pair} != set(SIDES[market.market_type]):
            continue
        event = market.event
        key = (
            event.sport,
            event.league,
            event.scheduled_start,
            event.home_team,
            event.away_team,
            market.market_type,
        )
        fair = estimate(pair, FIRST_SIDE[market.market_type], now, risk)
        game = games.setdefault(
            key,
            {
                "event": event,
                "market_type": market.market_type,
                "observed_at": now,
                "main_strike": None,
                "lines": {},
            },
        )
        metadata = pair[0].provider_metadata
        if metadata.get("main_line") not in (None, "None"):
            game["main_strike"] = Decimal(str(metadata["main_line"]))
        game["lines"][_strike_key(market.strike)] = {
            "source": metadata.get("line_source") or "main",
            "valid": bool(fair.valid),
            "p": {method: str(value) for method, value in fair.method_probabilities.items()},
            # A whole-number main line: its de-vigged price is "wins, given no push". Never a
            # trade's own line (trades are half-point); a conversion anchor only.
            **({"push": True} if metadata.get("push_line") else {}),
        }
    totals = {
        key[:5]: game["main_strike"]
        for key, game in games.items()
        if game["market_type"] == "TOTAL" and game["main_strike"] is not None
    }
    out = []
    for key, game in games.items():
        game["game_total"] = totals.get(key[:5])
        out.append(game)
    return out


def record_ladders(session, snapshots, now: datetime, *, environment: str = "live") -> int:
    """Keep each game's latest pre-start ladder; returns how many rows were written."""

    written = 0
    for snapshot in snapshots:
        event = snapshot["event"]
        start = event.scheduled_start
        if not (now < start <= now + LADDER_WINDOW):
            continue
        event_id = public_id(
            event_identity_key(event.sport, event.league, start, event.home_team, event.away_team)
        )
        if session.get(EventRow, event_id) is None:
            continue  # a game no venue lists: nothing could trade it
        ladder_id = f"{event_id}:{snapshot['market_type']}"
        row = session.get(ReferenceLadderRow, ladder_id)
        if row is None:
            row = ReferenceLadderRow(
                ladder_id=ladder_id,
                event_id=event_id,
                market_type=snapshot["market_type"],
                data_environment=environment,
            )
            session.add(row)
        elif row.observed_at is not None and row.observed_at > snapshot["observed_at"]:
            continue
        row.observed_at = snapshot["observed_at"]
        row.main_strike = snapshot["main_strike"]
        row.game_total = snapshot["game_total"]
        row.lines = snapshot["lines"]
        written += 1
    session.flush()
    return written


def _side_probabilities(line: dict[str, Any], first: bool) -> dict[str, Decimal]:
    values = {method: Decimal(str(value)) for method, value in (line.get("p") or {}).items()}
    return values if first else {method: 1 - value for method, value in values.items()}


def _line_move(market_type, selection, entry_main, close_main) -> Decimal | None:
    if market_type not in ("SPREAD", "TOTAL") or entry_main is None or close_main is None:
        return None
    moved = Decimal(str(close_main)) - Decimal(str(entry_main))
    # A home spread point falling (home more favoured) helps HOME; a total rising helps OVER.
    toward = {"HOME": -1, "AWAY": 1, "OVER": 1, "UNDER": -1}.get(selection)
    return moved * toward if toward is not None else None


def score_trade(
    *,
    league: str,
    market_type: str,
    strike: Any,
    selection: str,
    scheduled_start: datetime,
    entry_price: Decimal,
    entry_fee: Decimal,
    entry_fair: Decimal | None,
    entry_main_line: Any,
    ladder: Any,
) -> dict[str, Any]:
    """Pure close of one trade against its game's closing ladder (or ``None``)."""

    result: dict[str, Any] = {
        "methodology_version": METHODOLOGY_VERSION,
        "method": "none",
        "reason": None,
        "close_observed_at": None,
        "close_fair_probability": None,
        "close_fair_proportional": None,
        "entry_fair_probability": entry_fair,
        "net_clv": None,
        "conversion_version": None,
        "conversion_points": None,
        "entry_main_line": (
            Decimal(str(entry_main_line)) if entry_main_line not in (None, "None") else None
        ),
        "close_main_line": None,
        "line_move": None,
    }
    if market_type not in SIDES or selection not in SIDES[market_type]:
        return {**result, "reason": f"unsupported market {market_type}/{selection}"}
    if ladder is None:
        return {**result, "reason": NO_LADDER}
    result["close_observed_at"] = ladder.observed_at
    result["close_main_line"] = ladder.main_strike
    result["line_move"] = _line_move(
        market_type, selection, result["entry_main_line"], ladder.main_strike
    )
    if scheduled_start - ladder.observed_at > CLOSE_WINDOW:
        return {**result, "reason": "no Pinnacle read in the final 30 minutes"}
    first = selection == FIRST_SIDE[market_type]
    lines = {key: line for key, line in (ladder.lines or {}).items() if line.get("valid")}
    target = _strike_key(strike)
    # A whole-number line closes a whole-number trade exactly (both are "wins, given no
    # push"); it is never a half-point trade's exact close.
    whole_trade = market_type != "MONEY" and line_conversion.is_push_line(Decimal(target))
    if target in lines and bool(lines[target].get("push")) == whole_trade:
        method, probabilities = "exact", _side_probabilities(lines[target], first)
        distance = Decimal(0)
    else:
        if market_type == "MONEY" or not lines:
            return {**result, "reason": "line not quoted at the close"}
        if whole_trade:
            return {
                **result,
                "reason": "whole-number line not quoted at the close (conversion to a "
                "whole-number line is not validated)",
            }
        # Whole-number alternates are not validated anchors (only whole-number main lines).
        lines = {
            key: line
            for key, line in lines.items()
            if not (line.get("push") and line.get("source") == "alternate")
        }
        if not lines:
            return {**result, "reason": "line not quoted at the close"}
        target_strike = Decimal(target)
        model = line_conversion.model_for(league, market_type)
        if model is None:
            return {
                **result,
                "reason": f"line not quoted at the close; no conversion model for {league}",
            }
        # The nearest quoted line within its own validated distance (a whole-number line has a
        # separate, usually shorter, range); a tie goes to the lower strike, deterministically.
        by_distance = sorted(lines, key=lambda key: (abs(Decimal(key) - target_strike), key))
        anchor = next(
            (
                key
                for key in by_distance
                if abs(Decimal(key) - target_strike) <= line_conversion.max_points(model, key)
            ),
            None,
        )
        if anchor is None:
            nearest = by_distance[0]
            distance = abs(target_strike - Decimal(nearest))
            return {
                **result,
                "conversion_points": distance,
                "reason": (
                    f"line {distance} points from the nearest quoted line; beyond the "
                    "validated conversion range "
                    f"({line_conversion.max_points(model, nearest)} points)"
                ),
            }
        distance = abs(target_strike - Decimal(anchor))
        converted = {}
        for name, value in (lines[anchor].get("p") or {}).items():
            moved = line_conversion.convert(
                league,
                market_type,
                anchor_strike=Decimal(anchor),
                anchor_probability=Decimal(str(value)),
                target_strike=target_strike,
                game_total=ladder.game_total,
            )
            if moved is None:
                return {**result, "reason": "conversion failed (anchor probability unreachable)"}
            converted[name] = moved
        method, probabilities = "converted", _side_probabilities({"p": converted}, first)
        result["conversion_version"] = line_conversion.version()
    if not probabilities:
        return {**result, "reason": "closing line has no de-vigged probability"}
    close_fair = min(probabilities.values())
    return {
        **result,
        "method": method,
        "close_fair_probability": close_fair,
        "close_fair_proportional": probabilities.get("proportional"),
        "net_clv": close_fair - Decimal(entry_price) - Decimal(entry_fee or 0),
        "conversion_points": distance,
    }


def _entry_observation(session, trade) -> ObservationRow | None:
    from nfr.services.closing_line import _entry_observation as lookup

    return lookup(session, trade)


def entry_fair_and_main(session, trade) -> tuple[Decimal | None, Any]:
    """The robust fair and Pinnacle main line recorded with the trade's entry observation."""

    from nfr.services.closing_line import fair_of

    observation = _entry_observation(session, trade)
    if observation is None:
        return None, None
    return fair_of(observation), (observation.allowances or {}).get("main_line")


def record_trade_closes(
    session,
    now: datetime,
    *,
    environment: str = "live",
    horizon: timedelta | None = RUNNER_SCORE_HORIZON,
    ladders: dict[str, Any] | None = None,
    entry_main_lines: dict[str, Any] | None = None,
    source: str = "runner",
    limit: int = SCORE_BATCH,
) -> dict[str, int]:
    """Score every trade whose game has started and that has no close yet.

    ``ladders`` (event_id:market_type -> ladder) and ``entry_main_lines`` (trade id -> line)
    let the backfill supply ladders replayed from saved provider payloads; by default the
    stored ``ReferenceLadderRow`` is used. ``horizon`` limits the runner to recent games.
    """

    if now.tzinfo is None:
        raise ValueError("naive datetime refused")
    statement = (
        select(DemoTradeRow, MarketRow, EventRow)
        .join(MarketRow, MarketRow.market_id == DemoTradeRow.market_id)
        .join(EventRow, EventRow.event_id == DemoTradeRow.event_id)
        .outerjoin(TradeCloseRow, TradeCloseRow.demo_trade_id == DemoTradeRow.demo_trade_id)
        .where(TradeCloseRow.demo_trade_id.is_(None), EventRow.scheduled_start <= now)
        .order_by(EventRow.scheduled_start)
        .limit(limit)
    )
    if environment != "all":
        statement = statement.where(DemoTradeRow.data_environment == environment)
    if horizon is not None:
        statement = statement.where(EventRow.scheduled_start >= now - horizon)
    counts: dict[str, int] = defaultdict(int)
    for trade, market, event in session.execute(statement).all():
        key = f"{event.event_id}:{market.market_type}"
        ladder = (ladders or {}).get(key) if ladders is not None else None
        if ladders is None:
            ladder = session.get(ReferenceLadderRow, key)
            # Only a ladder read before the start is a close (it is never written after).
            if ladder is not None and ladder.observed_at >= event.scheduled_start:
                ladder = None
        entry_fair, entry_main = entry_fair_and_main(session, trade)
        if entry_main_lines is not None and entry_main is None:
            entry_main = entry_main_lines.get(trade.demo_trade_id)
        scored = score_trade(
            league=event.league,
            market_type=market.market_type,
            strike=market.strike,
            selection=trade.selection,
            scheduled_start=event.scheduled_start,
            entry_price=Decimal(trade.entry_price),
            entry_fee=Decimal(trade.entry_fee_per_contract or 0),
            entry_fair=entry_fair,
            entry_main_line=entry_main,
            ladder=ladder,
        )
        session.add(
            TradeCloseRow(demo_trade_id=trade.demo_trade_id, scored_at=now, source=source, **scored)
        )
        counts[scored["method"]] += 1
    session.flush()
    return dict(counts)


def utc_now() -> datetime:
    return datetime.now(UTC)
