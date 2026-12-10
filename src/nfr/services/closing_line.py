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

Methodology ``clv-v2`` (2026-11-16, bug hunt H1) scores entry and close on the **robust** fair
probability the strategy decides on (``allowances.robust_fair_probability``: the least
favourable of proportional, power and Shin de-vig). ``clv-v1`` used the proportional de-vig,
which is never below the robust one and over-weights longshots, so its CLV was biased toward
"edge". The entry rule is the same in spirit: robust fair - ask - fee > 0. ``basis =
"proportional"`` reproduces ``clv-v1`` exactly for studies pre-registered on it, and every
``clv-v2`` item and summary also carries the proportional figure as a secondary column. Since
``clv-v2`` the close must be strictly after the entry observation (bug hunt M13): an entry with
no later valid observation is censored rather than scored against itself.

Correlated lines on one game are not independent experiments, so the primary averages are
clustered: each event's candidates are averaged first, then the events are averaged.
"""

from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import and_, select

from nfr.persistence import db
from nfr.persistence.models import EventRow, MarketRow, ObservationRow, OpportunityRow
from nfr.venues.filters import (
    RESEARCH_STRATEGY_IDS,
    market_venue_clause,
    trade_strategy_clause,
    trade_venue_clause,
)

METHODOLOGY_VERSION = "clv-v2"
PROPORTIONAL_METHODOLOGY_VERSION = "clv-v1"
BASES = ("robust", "proportional")
ENTRY_RULE = (
    "first stored observation with a valid fresh reference whose robust fair probability "
    "minus the ask exceeds the modelled fee (allowances not applied)"
)
PROPORTIONAL_ENTRY_RULE = (
    "first stored observation with a valid fresh reference whose raw edge exceeds the "
    "modelled fee (allowances not applied)"
)
CLOSE_RULE = (
    "last valid observation strictly after the entry and strictly before the scheduled "
    "start, within the close window, after the event has started"
)
PROPORTIONAL_CLOSE_RULE = (
    "last valid observation strictly before the scheduled start, within the close window, "
    "after the event has started"
)
DEFAULT_LOOKBACK = timedelta(days=30)
DEFAULT_CLOSE_WINDOW = timedelta(minutes=30)
# Below this many independent events a mean CLV is reported but not treated as evidence.
MIN_EVENTS_FOR_EVIDENCE = 30
# Bounded scan when looking backwards for the last valid pre-start observation.
CLOSE_SCAN_LIMIT = 50


def fair_of(observation: ObservationRow, basis: str = "robust") -> Decimal | None:
    """The observation's fair probability on ``basis``; ``None`` when not recorded."""

    if basis == "proportional":
        return (
            Decimal(observation.fair_probability)
            if observation.fair_probability is not None
            else None
        )
    robust = (observation.allowances or {}).get("robust_fair_probability")
    return Decimal(str(robust)) if robust not in (None, "", "None") else None


def _valid(observation: ObservationRow, basis: str = "robust") -> bool:
    allowances = observation.allowances or {}
    return (
        allowances.get("fair_valid") is True
        and observation.fair_probability is not None
        and fair_of(observation, basis) is not None
        and observation.market_price is not None
        and observation.fee_per_contract is not None
        and observation.raw_edge is not None
    )


def _fee_clearing(observation: ObservationRow, basis: str = "robust") -> bool:
    if not _valid(observation, basis):
        return False
    edge = fair_of(observation, basis) - Decimal(observation.market_price)
    return edge > Decimal(observation.fee_per_contract)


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
    basis: str = "robust",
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
            if observation.observed_at < scheduled_start and _fee_clearing(observation, basis)
        ),
        None,
    )
    if entry is None:
        return None
    entry_ask = Decimal(entry.market_price)
    entry_fee = Decimal(entry.fee_per_contract)
    entry_fair = fair_of(entry, basis)
    result: dict[str, Any] = {
        # Pinnacle main vs alternate reference line; "unknown" for rows scored before v2.
        "line_source": (entry.allowances or {}).get("line_source") or "unknown",
        "entry_observation_id": entry.observation_id,
        "entry_observed_at": _iso(entry.observed_at),
        "entry_ask": _text(entry_ask),
        "entry_fee_per_contract": _text(entry_fee),
        "entry_fair_probability": _text(entry_fair),
        "entry_raw_edge": _text(entry_fair - entry_ask),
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
    if basis == "robust":
        result["entry_fair_probability_proportional"] = _text(fair_of(entry, "proportional"))
        result["net_clv_proportional"] = None
    if now < scheduled_start:
        return {**result, "status": "awaiting_close"}
    close = next(
        (
            observation
            for observation in pre_start_recent
            if observation.observed_at < scheduled_start
            and (
                observation.observed_at > entry.observed_at
                if basis == "robust"
                else observation.observed_at >= entry.observed_at
            )
            and _valid(observation, basis)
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
    close_fair = fair_of(close, basis)
    close_ask = Decimal(close.market_price)
    gross = close_fair - entry_ask
    if basis == "robust":
        result["net_clv_proportional"] = _text(
            fair_of(close, "proportional") - entry_ask - entry_fee
        )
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
        "mean_entry_raw_edge": _text(
            _mean([Decimal(i["entry_raw_edge"]) for i in closed if i["entry_raw_edge"] is not None])
        ),
        "mean_fair_move": _text(
            _mean([Decimal(i["fair_move"]) for i in closed if i["fair_move"] is not None])
        ),
        "sample_sufficient": len(by_event) >= MIN_EVENTS_FOR_EVIDENCE,
        # Censored because the close failed the data-error screen (screen_close).
        "close_outliers": sum(item.get("close_excluded") is not None for item in items),
        # Unscored spread/total closes by which way the line moved (unscored_line_moved).
        "unscored_line_moved": dict(
            Counter(
                item["unscored_line_moved"] for item in items if item.get("unscored_line_moved")
            )
        ),
        # Secondary, clv-v2 only: the same closed set scored on the proportional de-vig.
        "mean_net_clv_by_event_proportional": _text(_proportional_event_mean(closed)),
    }


def _proportional_event_mean(closed: list[dict[str, Any]]) -> Decimal | None:
    by_event: dict[str, list[Decimal]] = defaultdict(list)
    for item in closed:
        if item.get("net_clv_proportional") is not None:
            by_event[item["event_id"]].append(Decimal(item["net_clv_proportional"]))
    return _mean([_mean(values) for values in by_event.values()])


# A stored observation is written within one runner cycle of its ``observed_at``; rescanning
# this much history covers a late write without re-reading a side's whole history.
ENTRY_RESCAN_OVERLAP = timedelta(minutes=10)
# After this long past the start no observation before the start can still arrive, so a
# side's evaluation can no longer change.
FINAL_AFTER_START = timedelta(minutes=30)


class ReportMemo:
    """Incremental state that lets repeated :func:`report` calls skip settled work.

    Re-reading every candidate's full observation history costs minutes once the store is
    larger than memory (1.5M rows on the production server, 2026-11-18), so a long-running
    caller (the API) keeps one memo per report configuration:

    * ``final``: the evaluation of a side whose event started at least
      :data:`FINAL_AFTER_START` ago. Nothing it depends on can change any more.
    * ``entries``: for a side not yet final, its entry observation id once found, else how far
      its history has been scanned without finding one; the next call scans only newer rows.

    The result is identical to a call without a memo. Entries no longer seen are dropped, so
    the memo stays bounded by the report's lookback.
    """

    def __init__(self) -> None:
        self.final: dict[str, dict[str, Any] | None] = {}
        self.entries: dict[str, tuple[str | None, datetime | None]] = {}


def _first_fee_clearing(
    scoped,
    opportunity_id: str,
    *,
    before: datetime,
    not_before: datetime | None,
    basis: str,
) -> tuple[ObservationRow | None, datetime | None]:
    """The side's first fee-clearing observation in ``[not_before, before)``, streamed.

    Returns it (or ``None``) and the latest ``observed_at`` read, so a later call can resume.
    """

    statement = (
        select(ObservationRow)
        .where(
            ObservationRow.opportunity_id == opportunity_id,
            ObservationRow.observed_at < before,
        )
        .order_by(ObservationRow.observed_at)
        .execution_options(yield_per=500)
    )
    if not_before is not None:
        statement = statement.where(ObservationRow.observed_at >= not_before)
    latest = None
    for observation in scoped.scalars(statement):
        latest = observation.observed_at
        if _fee_clearing(observation, basis):
            return observation, latest
    return None, latest


def report(
    *,
    environment: str = "live",
    now: datetime | None = None,
    lookback: timedelta = DEFAULT_LOOKBACK,
    close_window: timedelta = DEFAULT_CLOSE_WINDOW,
    limit: int = 100,
    entered_after: datetime | None = None,
    session=None,
    basis: str = "robust",
    memo: ReportMemo | None = None,
    venue: str | None = None,
) -> dict[str, Any]:
    """CLV evaluation of fee-clearing candidates for events starting inside ``lookback``.

    ``venue`` scopes candidates to one venue's markets (default Kalshi, as always).

    ``entered_after`` ignores entry observations before that instant, so the report can be
    restricted to data recorded after a pricing fix (close observations are unaffected).

    ``memo`` carries settled work between calls with the same ``environment``,
    ``close_window``, ``entered_after`` and ``basis`` (see :class:`ReportMemo`); the caller
    must not share one memo between configurations.
    """

    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("naive datetime refused")
    if basis not in BASES:
        raise ValueError(f"unknown basis {basis!r}")

    def run(scoped) -> dict[str, Any]:
        statement = (
            select(OpportunityRow, MarketRow, EventRow)
            .join(MarketRow, MarketRow.market_id == OpportunityRow.market_id)
            .join(EventRow, EventRow.event_id == OpportunityRow.event_id)
            .where(EventRow.scheduled_start >= now - lookback)
        )
        if environment != "all":
            statement = statement.where(OpportunityRow.data_environment == environment)
        venue_clause = market_venue_clause(scoped, venue)
        if venue_clause is not None:
            statement = statement.where(venue_clause)
        items: list[dict[str, Any]] = []
        state = memo or ReportMemo()
        final: dict[str, dict[str, Any] | None] = {}
        entries: dict[str, tuple[str | None, datetime | None]] = {}
        for opportunity, market, event in scoped.execute(statement).all():
            key = opportunity.opportunity_id
            settled = now >= event.scheduled_start + FINAL_AFTER_START
            if key in state.final:
                evaluated = final[key] = state.final[key]
            else:
                entry_id, scanned = state.entries.get(key, (None, None))
                entry = scoped.get(ObservationRow, entry_id) if entry_id else None
                if entry is None:
                    floors = [moment for moment in (entered_after,) if moment is not None]
                    if scanned is not None:
                        floors.append(scanned - ENTRY_RESCAN_OVERLAP)
                    entry, latest = _first_fee_clearing(
                        scoped,
                        key,
                        before=event.scheduled_start,
                        not_before=max(floors) if floors else None,
                        basis=basis,
                    )
                    seen = [moment for moment in (scanned, latest) if moment is not None]
                    scanned = max(seen) if seen else None
                entries[key] = (entry.observation_id if entry else None, scanned)
                if entry is None:
                    evaluated = None
                else:
                    # Close candidates include observations that never had a positive raw
                    # edge and so carry no opportunity id; read them by market side, newest
                    # first, before start. Not needed before the start.
                    recent = (
                        scoped.scalars(
                            select(ObservationRow)
                            .where(
                                ObservationRow.market_id == market.market_id,
                                ObservationRow.selection == opportunity.selection,
                                ObservationRow.observed_at < event.scheduled_start,
                            )
                            .order_by(ObservationRow.observed_at.desc())
                            .limit(CLOSE_SCAN_LIMIT)
                        ).all()
                        if now >= event.scheduled_start
                        else []
                    )
                    evaluated = evaluate_candidate(
                        [entry],
                        list(recent),
                        scheduled_start=event.scheduled_start,
                        now=now,
                        close_window=close_window,
                        basis=basis,
                    )
                if settled:
                    final[key] = evaluated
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
        if memo is not None:
            memo.final, memo.entries = final, entries
        items.sort(key=lambda item: (item["scheduled_start"], item["venue_ticker"] or ""))
        leagues: dict[str, list[dict[str, Any]]] = defaultdict(list)
        families: dict[str, list[dict[str, Any]]] = defaultdict(list)
        line_sources: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for item in items:
            line_sources[item["line_source"]].append(item)
            leagues[item["league"]].append(item)
            families[f"{item['league']}:{item['market_type']}"].append(item)
        robust = basis == "robust"
        return {
            "methodology_version": (
                METHODOLOGY_VERSION if robust else PROPORTIONAL_METHODOLOGY_VERSION
            ),
            "fair_basis": basis,
            "generated_at": _iso(now),
            "environment": environment,
            "lookback_days": lookback.days,
            "close_window_minutes": int(close_window.total_seconds() // 60),
            "min_events_for_evidence": MIN_EVENTS_FOR_EVIDENCE,
            "entry_rule": ENTRY_RULE if robust else PROPORTIONAL_ENTRY_RULE,
            "close_rule": CLOSE_RULE if robust else PROPORTIONAL_CLOSE_RULE,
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
    with db.session_scope(read_only=True) as scoped:
        return run(scoped)


# --- Closing-line value of the paper trades themselves (``clv-trades-v1``) -----------------

# clv-trades-v2 (2026-11-16): the close is scored on the robust fair, and must be strictly
# after the entry. clv-trades-v1 used the proportional fair (bug hunt H1, M13).
# clv-trades-v3 (2026-12-05): the close also comes from Pinnacle's closing ladder stored per
# trade (nfr.trade_close): its exact line first, else the venue observation (v2), else the
# line converted from the closing ladder (nfr.line_conversion). ``close_source`` says which.
TRADE_METHODOLOGY_VERSION = "clv-trades-v3"
TRADE_CLOSE_RULE = (
    "Pinnacle's closing ladder at the trade's own line (read within the close window before "
    "the start); else the last valid venue observation strictly after the entry and before the "
    "start, within the window; else the line converted from the closing ladder"
)
# Data-error screen (owner, 2026-12-08: "extreme (assuming incorrect) outliers are not
# included"): a closing fair this far from the entry fair is not a plausible pre-game move on
# a main line (the largest seen in 703 trades was 11c, on NBA injury news); such a close is
# reported as censored with ``close_excluded`` instead of counted.
MAX_CLOSE_FAIR_MOVE = Decimal("0.15")
# Entry lead: minutes from the entry to the scheduled start.
ENTRY_LEAD_BUCKETS = ((120, ">2h"), (30, "30m-2h"), (0, "<30m"))


# Entry edge: expected profit per contract after the fee at entry, in dollars (owner,
# 2026-12-07: set the minimum edge from which of these beats the close).
ENTRY_EDGE_BUCKETS = ((Decimal("0.01"), ">=1c"), (Decimal("0.005"), "0.5-1c"))


def entry_edge_bucket(edge: Decimal | None) -> str:
    if edge is None:
        return "unknown"
    return next((name for floor, name in ENTRY_EDGE_BUCKETS if edge >= floor), "<0.5c")


def entry_lead_bucket(minutes: Decimal | None) -> str:
    if minutes is None:
        return "unknown"
    return next((name for floor, name in ENTRY_LEAD_BUCKETS if minutes > floor), "<30m")


def merge_trade_close(
    evaluated: dict[str, Any],
    close: Any,
    *,
    entry_price: Decimal,
    entry_fee: Decimal,
    scheduled_start: datetime,
) -> dict[str, Any]:
    """Fold a stored ``TradeCloseRow`` into a ``clv-trades-v2`` evaluation (pure).

    Priority: Pinnacle exact line, then the v2 venue observation, then the converted line.
    """

    extra: dict[str, Any] = {
        "close_source": "venue_observation" if evaluated["status"] == "closed" else None,
        "close_method": close.method if close is not None else None,
        "close_reason": close.reason if close is not None else None,
        "conversion_points": _text(close.conversion_points) if close is not None else None,
        "conversion_version": close.conversion_version if close is not None else None,
        "entry_main_line": _text(close.entry_main_line) if close is not None else None,
        "close_main_line": _text(close.close_main_line) if close is not None else None,
        "line_move": _text(close.line_move) if close is not None else None,
    }
    usable = close is not None and close.method in ("exact", "converted")
    if not usable or (close.method == "converted" and evaluated["status"] == "closed"):
        return {**evaluated, **extra}
    close_fair = Decimal(close.close_fair_probability)
    entry_fair = (
        Decimal(evaluated["entry_fair_probability"])
        if evaluated.get("entry_fair_probability") is not None
        else None
    )
    proportional = (
        Decimal(close.close_fair_proportional)
        if close.close_fair_proportional is not None
        else None
    )
    minutes = (
        Decimal(str((scheduled_start - close.close_observed_at).total_seconds())) / Decimal(60)
        if close.close_observed_at is not None
        else None
    )
    return {
        **evaluated,
        **extra,
        "status": "closed",
        "close_source": f"pinnacle_{close.method}",
        "close_observation_id": None,
        "close_observed_at": _iso(close.close_observed_at),
        "close_minutes_before_start": _text(minutes),
        "close_fair_probability": _text(close_fair),
        "gross_clv": _text(close_fair - entry_price),
        "net_clv": _text(close_fair - entry_price - entry_fee),
        "net_clv_proportional": _text(
            proportional - entry_price - entry_fee if proportional is not None else None
        ),
        "fair_move": _text(close_fair - entry_fair if entry_fair is not None else None),
    }


def screen_close(evaluated: dict[str, Any]) -> dict[str, Any]:
    """Censor a close more than :data:`MAX_CLOSE_FAIR_MOVE` from the entry fair (pure)."""

    if evaluated.get("status") != "closed" or evaluated.get("close_fair_probability") is None:
        return evaluated
    entry = evaluated.get("entry_fair_probability") or evaluated.get(
        "entry_fair_probability_proportional"
    )
    if entry is None:
        return evaluated
    move = Decimal(evaluated["close_fair_probability"]) - Decimal(entry)
    if abs(move) <= MAX_CLOSE_FAIR_MOVE:
        return evaluated
    return {**evaluated, "status": "censored", "close_excluded": "implausible_close_move"}


def unscored_line_moved(
    market_type: str, strike: Any, selection: str, close_main_line: Any
) -> str | None:
    """Which way Pinnacle's line moved for a spread or total whose close could not be scored:
    ``against`` when the closing main line is better for the side than the trade's line (the
    trade's line is worse than the market's), ``for`` when worse, else ``None``. Unscored closes
    are mostly lines that moved far, so this says which way leaving them out leans."""

    if market_type not in ("SPREAD", "TOTAL") or strike is None or close_main_line is None:
        return None
    line, main = Decimal(str(strike)), Decimal(str(close_main_line))
    # A home spread's strike is the home team's points; a total's strike is the total.
    advantage = {
        "HOME": line - main,
        "AWAY": main - line,
        "OVER": main - line,
        "UNDER": line - main,
    }.get(selection)
    if advantage is None or advantage == 0:
        return None
    return "for" if advantage > 0 else "against"


TRADE_ENTRY_RULE = (
    "the paper trade's own simulated fill: entry price and fee per contract at the trade's quantity"
)


def _close_observation(
    pre_start_recent: list[ObservationRow],
    *,
    entered_at: datetime,
    scheduled_start: datetime,
) -> ObservationRow | None:
    """Last valid observation strictly before the start and strictly after the entry."""

    return next(
        (
            observation
            for observation in pre_start_recent
            if entered_at < observation.observed_at < scheduled_start and _valid(observation)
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
    entry_observation: ObservationRow | None = None,
) -> dict[str, Any]:
    """Pure CLV evaluation of one paper trade against the close of its market side.

    Net CLV = closing fair probability - entry price - entry fee per contract: the expected
    profit per contract had the trade been priced at the closing reference. Nothing at or
    after ``scheduled_start`` is read.
    """

    entry_price = Decimal(trade.entry_price)
    entry_fee = Decimal(trade.entry_fee_per_contract or 0)
    # The trade stores the proportional fair; the robust one comes from its entry observation.
    entry_fair = fair_of(entry_observation) if entry_observation is not None else None
    entry_fair_proportional = (
        Decimal(trade.entry_fair_probability) if trade.entry_fair_probability is not None else None
    )
    entered_at = trade.entry_observed_at or trade.opened_at
    result: dict[str, Any] = {
        "entry_observed_at": _iso(entered_at),
        "entry_ask": _text(entry_price),
        "entry_fee_per_contract": _text(entry_fee),
        "entry_fair_probability": _text(entry_fair),
        "entry_raw_edge": _text(entry_fair - entry_price if entry_fair is not None else None),
        "entry_fair_probability_proportional": _text(entry_fair_proportional),
        "net_clv_proportional": None,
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
    close_fair = fair_of(close)
    close_ask = Decimal(close.market_price)
    gross = close_fair - entry_price
    return {
        **result,
        "status": "closed",
        "net_clv_proportional": _text(fair_of(close, "proportional") - entry_price - entry_fee),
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


def _entry_observation(scoped, trade) -> ObservationRow | None:
    """The observation a trade entered on: by id, else by its market side and entry instant
    (trades opened before ``entry_observation_id`` was recorded)."""

    if trade.entry_observation_id:
        found = scoped.get(ObservationRow, trade.entry_observation_id)
        if found is not None:
            return found
    if trade.entry_observed_at is None:
        return None
    return scoped.scalars(
        select(ObservationRow)
        .where(
            ObservationRow.market_id == trade.market_id,
            ObservationRow.selection == trade.selection,
            ObservationRow.observed_at == trade.entry_observed_at,
        )
        .limit(1)
    ).first()


REPLAY_SUMMARY_FIELDS = (
    "trades",
    "closed",
    "censored",
    "awaiting_close",
    "closed_events",
    "mean_net_clv_by_event",
    "standard_error_by_event",
    "median_net_clv",
    "positive_share",
    "mean_fair_move",
    "mean_net_clv_by_event_proportional",
    "mean_net_clv_by_event_with_bounds",
    "censored_line_moved",
    "mean_entry_price",
    "sample_sufficient",
    "excluded",
    "blocked_by_open_cap",
    "close_sources",
)


def research_replay(path: Path | None = None) -> dict[str, Any] | None:
    """The research strategies replayed over the saved scans
    (``research/replay_research_strategies.py``, daily), or ``None`` before its first run."""

    if path is None:
        from nfr.config import Settings

        path = Path(Settings().data_dir) / "derived" / "research_replay.json"
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return {
        "methodology_version": data.get("methodology_version"),
        "generated_at": data.get("generated_at"),
        "scored_before": data.get("scored_before"),
        "coverage": {
            key: data.get("coverage", {}).get(key)
            for key in ("scans", "first", "last", "gaps_over_10min", "ladders")
        },
        "rules": data.get("rules") or {},
        "check_against_live_best": data.get("check_against_live_best"),
        "by_strategy": {
            name: {key: summary.get(key) for key in REPLAY_SUMMARY_FIELDS}
            for name, summary in (data.get("by_strategy") or {}).items()
        },
    }


def research_recut(clean: list[dict[str, Any]]) -> dict[str, Any]:
    """Past valid-entry trades re-cut by each research strategy's check (owner 2026-12-07):
    ``baseline`` is every trade all eight checks could be run on; each strategy's cohort is
    the trades its check would have kept. Same data that suggested the checks: a lead to
    watch, not proof (the research strategies' own trades are the test)."""

    known = [
        item
        for item in clean
        if item.get("research_filters") and "unknown" not in item["research_filters"].values()
    ]
    out = {"baseline": _cohort_summary(known)}
    for name in RESEARCH_STRATEGY_IDS:
        out[name] = _cohort_summary(
            [item for item in known if item["research_filters"].get(name) == "kept"]
        )
    return out


def trade_report(
    *,
    environment: str = "live",
    now: datetime | None = None,
    close_window: timedelta = DEFAULT_CLOSE_WINDOW,
    session=None,
    strategy_id: str | None = None,
    venue: str | None = None,
    with_research_items: bool = False,
) -> dict[str, Any]:
    """CLV of every paper trade, split by strategy version, entry audit and line source.

    Unlike :func:`report` (a proxy candidate set), this scores the strategy's actual
    entries, so it answers "did the trades we took beat the close?" hours before they
    settle. It is evidence about the entries, not realised P&L.
    """

    from nfr.persistence.models import DemoTradeRow, TradeCloseRow

    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("naive datetime refused")

    def run(scoped) -> dict[str, Any]:
        from nfr.paper_research import retro_filters  # lazy: it imports the paper strategies

        closes = {row.demo_trade_id: row for row in scoped.scalars(select(TradeCloseRow))}

        def scoped_trades(strategy_clause):
            statement = (
                select(DemoTradeRow, MarketRow, EventRow)
                .join(MarketRow, MarketRow.market_id == DemoTradeRow.market_id)
                .join(EventRow, EventRow.event_id == DemoTradeRow.event_id)
                .where(strategy_clause)
            )
            if environment != "all":
                statement = statement.where(DemoTradeRow.data_environment == environment)
            clause = trade_venue_clause(venue)
            if clause is not None:
                statement = statement.where(clause)
            return scoped.execute(statement).all()

        def build(rows, *, retro: bool) -> list[dict[str, Any]]:
            built = [one(trade, market, event, retro=retro) for trade, market, event in rows]
            return built

        def one(trade, market, event, *, retro: bool) -> dict[str, Any]:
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
            entry_observation = _entry_observation(scoped, trade)
            evaluated = evaluate_trade(
                trade,
                list(recent),
                scheduled_start=event.scheduled_start,
                now=now,
                close_window=close_window,
                entry_observation=entry_observation,
            )
            evaluated = merge_trade_close(
                evaluated,
                closes.get(trade.demo_trade_id),
                entry_price=Decimal(trade.entry_price),
                entry_fee=Decimal(trade.entry_fee_per_contract or 0),
                scheduled_start=event.scheduled_start,
            )
            evaluated = screen_close(evaluated)
            close = closes.get(trade.demo_trade_id)
            if evaluated["status"] == "censored" and close is not None:
                evaluated["unscored_line_moved"] = unscored_line_moved(
                    market.market_type, market.strike, trade.selection, close.close_main_line
                )
            entered = trade.entry_observed_at or trade.opened_at
            lead = Decimal(str((event.scheduled_start - entered).total_seconds())) / Decimal(60)
            edge = (
                Decimal(trade.entry_expected_return)
                if trade.entry_expected_return is not None
                else None
            )
            return {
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
                "entry_lead_minutes": _text(lead),
                "entry_lead": entry_lead_bucket(lead),
                "venue": trade.venue or "kalshi",
                "entry_edge": entry_edge_bucket(edge),
                "research_filters": (
                    retro_filters(scoped, trade, event, entry_observation) if retro else None
                ),
                **evaluated,
            }

        # Default: every strategy but the opt-in best-venue one and the research ones
        # (unchanged report); a ``strategy_id`` and/or ``venue`` scopes it (nfr.venues.filters).
        items = build(
            scoped_trades(trade_strategy_clause(strategy_id, venue)),
            retro=strategy_id not in RESEARCH_STRATEGY_IDS,
        )
        research_items = (
            build(
                scoped_trades(
                    and_(
                        DemoTradeRow.strategy_id.in_(RESEARCH_STRATEGY_IDS),
                        DemoTradeRow.entry_audit.is_(None),
                    )
                ),
                retro=False,
            )
            if strategy_id is None
            else []
        )
        # Flagged (invalid) trades in the same scope: excluded from every figure above and
        # shown only as their own rows (owner, 2026-12-08: "remove the invalid bets").
        flagged = build(
            scoped_trades(
                and_(
                    trade_strategy_clause(strategy_id, venue, valid_only=False),
                    DemoTradeRow.entry_audit.is_not(None),
                )
            ),
            retro=False,
        )

        def split(key: str) -> dict[str, Any]:
            groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for item in items:
                groups[item[key] or "none"].append(item)
            return {name: _cohort_summary(group) for name, group in sorted(groups.items())}

        clean = items  # every view is valid trades only; flagged ones are reported apart
        return {
            "methodology_version": TRADE_METHODOLOGY_VERSION,
            "fair_basis": "robust",
            "generated_at": _iso(now),
            "environment": environment,
            "close_window_minutes": int(close_window.total_seconds() // 60),
            "min_events_for_evidence": MIN_EVENTS_FOR_EVIDENCE,
            "entry_rule": TRADE_ENTRY_RULE,
            "close_rule": TRADE_CLOSE_RULE,
            "summary": _cohort_summary(items),
            "clean_summary": _cohort_summary(clean),
            "by_strategy": split("strategy_id"),
            "by_strategy_version": split("strategy_version"),
            "by_entry_audit": {
                name: _cohort_summary([i for i in items + flagged if i["entry_audit"] == name])
                for name in sorted({i["entry_audit"] for i in items + flagged})
            },
            "flagged_summary": _cohort_summary(flagged),
            "by_line_source": split("line_source"),
            "by_close_source": split("close_source"),
            "by_entry_lead": split("entry_lead"),
            "by_venue": split("venue"),
            "by_entry_edge": split("entry_edge"),
            "by_research_strategy": {
                name: _cohort_summary([i for i in research_items if i["strategy_id"] == name])
                for name in RESEARCH_STRATEGY_IDS
            },
            "by_research_filter": research_recut(clean),
            "research_replay": research_replay() if strategy_id is None else None,
            "items": sorted(
                items,
                key=lambda item: (item["status"] != "closed", item["scheduled_start"]),
            ),
            # The research strategies' own bets, for the explorer (nfr.services.research_explorer).
            **({"research_items": research_items} if with_research_items else {}),
        }

    if session is not None:
        return run(session)
    with db.session_scope(read_only=True) as scoped:
        return run(scoped)
