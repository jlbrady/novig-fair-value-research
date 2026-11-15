"""Closing-line value (CLV) of fee-clearing candidates, computed from stored observations.

The paper strategy has opened no live position: every candidate that beats the fee is
then rejected by the fixed allowance stack (uncertainty floor, latency, adverse selection
and model risk). Lowering that stack without evidence would only manufacture trades. CLV
is the cheapest evidence that can justify or refute it. It asks whether the reference
price moved toward the entry price by the close, which a forecasting edge requires.

Methodology ``clv-v1``. It uses no new provider request; it only reads observations the
runner already stored.

* **Entry**: the first stored observation of a market side that has a valid fresh
  reference and whose raw edge (fair probability minus executable ask) exceeds the
  modelled fee. The entry uses only information recorded at that instant.
* **Close**: the last valid observation of the same side strictly before the scheduled
  start. It counts only when the event has started and the close falls within
  ``close_window`` of the start. Otherwise the candidate is ``awaiting_close`` or
  ``censored``. Nothing after the start is read, so there is no look-ahead.
* **Net CLV** = closing fair probability - entry ask - entry fee per contract. This is the
  expected profit per $1-payout contract if the closing reference price is the true
  probability. It deliberately excludes the strategy's allowances, because it measures
  them.

Correlated lines on one game are not independent experiments, so the primary averages are
clustered: each event's candidates are averaged first, then the events are averaged.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from nfr.persistence import db
from nfr.persistence.models import EventRow, MarketRow, ObservationRow, OpportunityRow

METHODOLOGY_VERSION = "clv-v1"
ENTRY_RULE = (
    "first stored observation with a valid fresh reference whose raw edge exceeds the "
    "modelled fee (allowances not applied)"
)
CLOSE_RULE = (
    "last valid observation strictly before the scheduled start, within the close window, "
    "after the event has started"
)
DEFAULT_LOOKBACK = timedelta(days=30)
DEFAULT_CLOSE_WINDOW = timedelta(minutes=30)
# Below this many independent events a mean CLV is reported but not treated as evidence.
MIN_EVENTS_FOR_EVIDENCE = 30
# Bounded scan when looking backwards for the last valid pre-start observation.
CLOSE_SCAN_LIMIT = 50


def _valid(observation: ObservationRow) -> bool:
    allowances = observation.allowances or {}
    return (
        allowances.get("fair_valid") is True
        and observation.fair_probability is not None
        and observation.market_price is not None
        and observation.fee_per_contract is not None
        and observation.raw_edge is not None
    )


def _fee_clearing(observation: ObservationRow) -> bool:
    return _valid(observation) and Decimal(observation.raw_edge) > Decimal(
        observation.fee_per_contract
    )


def _iso(moment: datetime | None) -> str | None:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z") if moment else None


def _text(value: Decimal | None) -> str | None:
    return str(value) if value is not None else None


def _mean(values: list[Decimal]) -> Decimal | None:
    return sum(values, Decimal(0)) / len(values) if values else None


def _standard_error(values: list[Decimal]) -> Decimal | None:
    if len(values) < 2:
        return None
    return Decimal(str(statistics.stdev(float(v) for v in values))) / Decimal(len(values)).sqrt()


def evaluate_candidate(
    entry_candidates: list[ObservationRow],
    pre_start_recent: list[ObservationRow],
    *,
    scheduled_start: datetime,
    now: datetime,
    close_window: timedelta = DEFAULT_CLOSE_WINDOW,
) -> dict[str, Any] | None:
    """Pure evaluation of one market side.

    ``entry_candidates`` are the side's observations in ascending time order.
    ``pre_start_recent`` are its observations before the start, newest first. The function
    never reads an observation at or after ``scheduled_start``.
    """

    entry = next(
        (
            observation
            for observation in entry_candidates
            if observation.observed_at < scheduled_start and _fee_clearing(observation)
        ),
        None,
    )
    if entry is None:
        return None
    entry_ask = Decimal(entry.market_price)
    entry_fee = Decimal(entry.fee_per_contract)
    entry_fair = Decimal(entry.fair_probability)
    result: dict[str, Any] = {
        # Pinnacle main vs alternate reference line; "unknown" for rows scored before v2.
        "line_source": (entry.allowances or {}).get("line_source") or "unknown",
        "entry_observation_id": entry.observation_id,
        "entry_observed_at": _iso(entry.observed_at),
        "entry_ask": _text(entry_ask),
        "entry_fee_per_contract": _text(entry_fee),
        "entry_fair_probability": _text(entry_fair),
        "entry_raw_edge": _text(Decimal(entry.raw_edge)),
        "entry_net_edge": _text(Decimal(entry.net_edge) if entry.net_edge is not None else None),
        "close_observation_id": None,
        "close_observed_at": None,
        "close_minutes_before_start": None,
        "close_fair_probability": None,
        "close_ask": None,
        "gross_clv": None,
        "net_clv": None,
        "fair_move": None,
        "venue_move": None,
    }
    if now < scheduled_start:
        return {**result, "status": "awaiting_close"}
    close = next(
        (
            observation
            for observation in pre_start_recent
            if observation.observed_at < scheduled_start
            and observation.observed_at >= entry.observed_at
            and _valid(observation)
        ),
        None,
    )
    if close is None or scheduled_start - close.observed_at > close_window:
        return {
            **result,
            "status": "censored",
            "close_observed_at": _iso(close.observed_at) if close else None,
            "close_minutes_before_start": (
                _text(
                    Decimal(str((scheduled_start - close.observed_at).total_seconds()))
                    / Decimal(60)
                )
                if close
                else None
            ),
        }
    close_fair = Decimal(close.fair_probability)
    close_ask = Decimal(close.market_price)
    gross = close_fair - entry_ask
    return {
        **result,
        "status": "closed",
        "close_observation_id": close.observation_id,
        "close_observed_at": _iso(close.observed_at),
        "close_minutes_before_start": _text(
            Decimal(str((scheduled_start - close.observed_at).total_seconds())) / Decimal(60)
        ),
        "close_fair_probability": _text(close_fair),
        "close_ask": _text(close_ask),
        "gross_clv": _text(gross),
        "net_clv": _text(gross - entry_fee),
        "fair_move": _text(close_fair - entry_fair),
        "venue_move": _text(close_ask - entry_ask),
    }


def _cohort_summary(items: list[dict[str, Any]]) -> dict[str, Any]:
    closed = [item for item in items if item["status"] == "closed"]
    by_event: dict[str, list[Decimal]] = defaultdict(list)
    for item in closed:
        by_event[item["event_id"]].append(Decimal(item["net_clv"]))
    event_means = [_mean(values) for values in by_event.values()]
    net = [Decimal(item["net_clv"]) for item in closed]
    mean_event = _mean(event_means)
    return {
        "candidates": len(items),
        "awaiting_close": sum(item["status"] == "awaiting_close" for item in items),
        "censored": sum(item["status"] == "censored" for item in items),
        "closed": len(closed),
        "closed_events": len(by_event),
        "mean_net_clv_by_event": _text(mean_event),
        "standard_error_by_event": _text(_standard_error(event_means)),
        "mean_net_clv": _text(_mean(net)),
        "median_net_clv": _text(Decimal(str(statistics.median(net))) if net else None),
        "positive_share": (
            _text(Decimal(sum(value > 0 for value in net)) / Decimal(len(net))) if net else None
        ),
        "mean_entry_raw_edge": _text(_mean([Decimal(item["entry_raw_edge"]) for item in closed])),
        "mean_fair_move": _text(_mean([Decimal(item["fair_move"]) for item in closed])),
        "sample_sufficient": len(by_event) >= MIN_EVENTS_FOR_EVIDENCE,
    }


def report(
    *,
    environment: str = "live",
    now: datetime | None = None,
    lookback: timedelta = DEFAULT_LOOKBACK,
    close_window: timedelta = DEFAULT_CLOSE_WINDOW,
    limit: int = 100,
    entered_after: datetime | None = None,
    session=None,
) -> dict[str, Any]:
    """CLV evaluation of fee-clearing candidates for events starting inside ``lookback``.

    ``entered_after`` ignores entry observations before that instant, so the report can be
    restricted to data recorded after a pricing fix (close observations are unaffected).
    """

    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("naive datetime refused")

    def run(scoped) -> dict[str, Any]:
        statement = (
            select(OpportunityRow, MarketRow, EventRow)
            .join(MarketRow, MarketRow.market_id == OpportunityRow.market_id)
            .join(EventRow, EventRow.event_id == OpportunityRow.event_id)
            .where(EventRow.scheduled_start >= now - lookback)
        )
        if environment != "all":
            statement = statement.where(OpportunityRow.data_environment == environment)
        items: list[dict[str, Any]] = []
        for opportunity, market, event in scoped.execute(statement).all():
            observations = scoped.scalars(
                select(ObservationRow)
                .where(ObservationRow.opportunity_id == opportunity.opportunity_id)
                .order_by(ObservationRow.observed_at)
            ).all()
            if entered_after is not None:
                observations = [o for o in observations if o.observed_at >= entered_after]
            if not any(_fee_clearing(observation) for observation in observations):
                continue
            # Close candidates include observations that never had a positive raw edge and so
            # carry no opportunity id; read them by market side, newest first, before start.
            recent = scoped.scalars(
                select(ObservationRow)
                .where(
                    ObservationRow.market_id == market.market_id,
                    ObservationRow.selection == opportunity.selection,
                    ObservationRow.observed_at < event.scheduled_start,
                )
                .order_by(ObservationRow.observed_at.desc())
                .limit(CLOSE_SCAN_LIMIT)
            ).all()
            evaluated = evaluate_candidate(
                list(observations),
                list(recent),
                scheduled_start=event.scheduled_start,
                now=now,
                close_window=close_window,
            )
            if evaluated is None:
                continue
            items.append(
                {
                    "opportunity_id": opportunity.opportunity_id,
                    "event_id": event.event_id,
                    "market_id": market.market_id,
                    "event_name": event.display_name,
                    "sport": event.sport,
                    "league": event.league,
                    "market_type": market.market_type,
                    "strike": _text(market.strike),
                    "selection": opportunity.selection,
                    "venue_ticker": market.venue_ticker,
                    "scheduled_start": _iso(event.scheduled_start),
                    "data_environment": opportunity.data_environment,
                    **evaluated,
                }
            )
        items.sort(key=lambda item: (item["scheduled_start"], item["venue_ticker"] or ""))
        leagues: dict[str, list[dict[str, Any]]] = defaultdict(list)
        families: dict[str, list[dict[str, Any]]] = defaultdict(list)
        line_sources: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for item in items:
            line_sources[item["line_source"]].append(item)
            leagues[item["league"]].append(item)
            families[f"{item['league']}:{item['market_type']}"].append(item)
        return {
            "methodology_version": METHODOLOGY_VERSION,
            "generated_at": _iso(now),
            "environment": environment,
            "lookback_days": lookback.days,
            "close_window_minutes": int(close_window.total_seconds() // 60),
            "min_events_for_evidence": MIN_EVENTS_FOR_EVIDENCE,
            "entry_rule": ENTRY_RULE,
            "close_rule": CLOSE_RULE,
            "summary": _cohort_summary(items),
            "by_league": {name: _cohort_summary(group) for name, group in sorted(leagues.items())},
            "by_family": {name: _cohort_summary(group) for name, group in sorted(families.items())},
            "by_line_source": {
                name: _cohort_summary(group) for name, group in sorted(line_sources.items())
            },
            # Closed evidence first, newest first within each status group.
            "items": sorted(
                sorted(items, key=lambda item: item["scheduled_start"], reverse=True),
                key=lambda item: item["status"] != "closed",
            )[:limit],
        }

    if session is not None:
        return run(session)
    with db.session_scope() as scoped:
        return run(scoped)


# --- Closing-line value of the paper trades themselves (``clv-trades-v1``) -----------------

TRADE_METHODOLOGY_VERSION = "clv-trades-v1"
TRADE_ENTRY_RULE = (
    "the paper trade's own simulated fill: entry price and fee per contract at the trade's quantity"
)


def _close_observation(
    pre_start_recent: list[ObservationRow],
    *,
    entered_at: datetime,
    scheduled_start: datetime,
) -> ObservationRow | None:
    """Last valid observation strictly before the start and not before the entry."""

    return next(
        (
            observation
            for observation in pre_start_recent
            if entered_at <= observation.observed_at < scheduled_start and _valid(observation)
        ),
        None,
    )


def evaluate_trade(
    trade: Any,
    pre_start_recent: list[ObservationRow],
    *,
    scheduled_start: datetime,
    now: datetime,
    close_window: timedelta = DEFAULT_CLOSE_WINDOW,
) -> dict[str, Any]:
    """Pure CLV evaluation of one paper trade against the close of its market side.

    Net CLV = closing fair probability - entry price - entry fee per contract: the expected
    profit per contract had the trade been priced at the closing reference. Nothing at or
    after ``scheduled_start`` is read.
    """

    entry_price = Decimal(trade.entry_price)
    entry_fee = Decimal(trade.entry_fee_per_contract or 0)
    entry_fair = (
        Decimal(trade.entry_fair_probability) if trade.entry_fair_probability is not None else None
    )
    entered_at = trade.entry_observed_at or trade.opened_at
    result: dict[str, Any] = {
        "entry_observed_at": _iso(entered_at),
        "entry_ask": _text(entry_price),
        "entry_fee_per_contract": _text(entry_fee),
        "entry_fair_probability": _text(entry_fair),
        "entry_raw_edge": _text(entry_fair - entry_price if entry_fair is not None else None),
        "close_observation_id": None,
        "close_observed_at": None,
        "close_minutes_before_start": None,
        "close_fair_probability": None,
        "close_ask": None,
        "gross_clv": None,
        "net_clv": None,
        "fair_move": None,
        "venue_move": None,
    }
    if now < scheduled_start:
        return {**result, "status": "awaiting_close"}
    close = _close_observation(
        pre_start_recent, entered_at=entered_at, scheduled_start=scheduled_start
    )
    minutes = (
        Decimal(str((scheduled_start - close.observed_at).total_seconds())) / Decimal(60)
        if close
        else None
    )
    if close is None or scheduled_start - close.observed_at > close_window:
        return {
            **result,
            "status": "censored",
            "close_observed_at": _iso(close.observed_at) if close else None,
            "close_minutes_before_start": _text(minutes),
        }
    close_fair = Decimal(close.fair_probability)
    close_ask = Decimal(close.market_price)
    gross = close_fair - entry_price
    return {
        **result,
        "status": "closed",
        "close_observation_id": close.observation_id,
        "close_observed_at": _iso(close.observed_at),
        "close_minutes_before_start": _text(minutes),
        "close_fair_probability": _text(close_fair),
        "close_ask": _text(close_ask),
        "gross_clv": _text(gross),
        "net_clv": _text(gross - entry_fee),
        "fair_move": _text(close_fair - entry_fair if entry_fair is not None else None),
        "venue_move": _text(close_ask - entry_price),
    }


def trade_report(
    *,
    environment: str = "live",
    now: datetime | None = None,
    close_window: timedelta = DEFAULT_CLOSE_WINDOW,
    session=None,
) -> dict[str, Any]:
    """CLV of every paper trade, split by strategy version, entry audit and line source.

    Unlike :func:`report` (a proxy candidate set), this scores the strategy's actual
    entries, so it answers "did the trades we took beat the close?" hours before they
    settle. It is evidence about the entries, not realised P&L.
    """

    from nfr.persistence.models import DemoTradeRow

    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("naive datetime refused")

    def run(scoped) -> dict[str, Any]:
        statement = (
            select(DemoTradeRow, MarketRow, EventRow)
            .join(MarketRow, MarketRow.market_id == DemoTradeRow.market_id)
            .join(EventRow, EventRow.event_id == DemoTradeRow.event_id)
        )
        if environment != "all":
            statement = statement.where(DemoTradeRow.data_environment == environment)
        items: list[dict[str, Any]] = []
        for trade, market, event in scoped.execute(statement).all():
            recent = (
                scoped.scalars(
                    select(ObservationRow)
                    .where(
                        ObservationRow.market_id == market.market_id,
                        ObservationRow.selection == trade.selection,
                        ObservationRow.observed_at < event.scheduled_start,
                    )
                    .order_by(ObservationRow.observed_at.desc())
                    .limit(CLOSE_SCAN_LIMIT)
                ).all()
                if now >= event.scheduled_start
                else []
            )
            evaluated = evaluate_trade(
                trade,
                list(recent),
                scheduled_start=event.scheduled_start,
                now=now,
                close_window=close_window,
            )
            items.append(
                {
                    "demo_trade_id": trade.demo_trade_id,
                    "strategy_id": trade.strategy_id,
                    "strategy_version": trade.strategy_version,
                    "entry_audit": trade.entry_audit or "clean",
                    "line_source": trade.entry_line_source or "unknown",
                    "trade_status": trade.status,
                    "realized_net_pnl": _text(
                        Decimal(trade.net_pnl) if trade.net_pnl is not None else None
                    ),
                    "event_id": event.event_id,
                    "event_name": event.display_name,
                    "league": event.league,
                    "market_type": market.market_type,
                    "selection": trade.selection,
                    "venue_ticker": market.venue_ticker,
                    "scheduled_start": _iso(event.scheduled_start),
                    **evaluated,
                }
            )

        def split(key: str) -> dict[str, Any]:
            groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for item in items:
                groups[item[key]].append(item)
            return {name: _cohort_summary(group) for name, group in sorted(groups.items())}

        clean = [item for item in items if item["entry_audit"] == "clean"]
        return {
            "methodology_version": TRADE_METHODOLOGY_VERSION,
            "generated_at": _iso(now),
            "environment": environment,
            "close_window_minutes": int(close_window.total_seconds() // 60),
            "min_events_for_evidence": MIN_EVENTS_FOR_EVIDENCE,
            "entry_rule": TRADE_ENTRY_RULE,
            "close_rule": CLOSE_RULE,
            "summary": _cohort_summary(items),
            "clean_summary": _cohort_summary(clean),
            "by_strategy": split("strategy_id"),
            "by_strategy_version": split("strategy_version"),
            "by_entry_audit": split("entry_audit"),
            "by_line_source": split("line_source"),
            "items": sorted(
                items,
                key=lambda item: (item["status"] != "closed", item["scheduled_start"]),
            ),
        }

    if session is not None:
        return run(session)
    with db.session_scope() as scoped:
        return run(scoped)
