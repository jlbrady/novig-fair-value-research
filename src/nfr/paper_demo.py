"""Bounded automated paper entries and authoritative Kalshi settlement.

This module is deliberately separate from the quantitative scan and from the research
candidate gate. It turns a scored diagnostic row into a simulated position only when the
explicit ``ssd-paper-ev`` rules in ``docs/PAPER_DEMO_CONTRACT.md`` pass. It never submits,
cancels or reconciles a venue order.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
from typing import Any

from nfr import three_way
from nfr.budget import BudgetExceeded
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow, EventRow, MarketRow, OpportunityRow
from nfr.persistence.repositories import TradeRepository
from nfr.services import record, trading
from nfr.sports import settlement_policy

# Version history (docs/PAPER_DEMO_CONTRACT.md):
# ssd-paper-ev-v1 1.0.0  net edge after fee AND a 4c allowance stack >= 0.5c; 20 open.
# ssd-paper-ev-v1 1.1.0  + at most one open position per event.
# ssd-paper-ev    2.0.0  (2026-11-14, owner decision) enter whenever the strict expected
#                        profit fair - ask - fee is above zero, with the fee computed at the
#                        real simulated quantity; best line per event; 50 open. No live
#                        position existed under v1, so no historical result changes.
# ssd-paper-ev    2.1.0  (2026-11-14) the fair probability in that rule is the least
#                        favourable of proportional, power and Shin de-vig. 2.0.0 trades
#                        (almost all longshots) keep their version and settle unchanged.
# ssd-paper-ev    2.2.0  (2026-11-14) expected profit also subtracts PAPER_ADVERSE_DRIFT, the
#                        measured move of the fair value against a flagged side between
#                        entry and close. Earlier versions settle unchanged.
# ssd-paper-ev    2.3.0  (2026-11-14, owner decision) PAPER_ADVERSE_DRIFT = 0: any strictly
#                        positive expected profit after the fee qualifies again. The 0.5c
#                        estimate came mostly from data priced before the withdrawn-line fix;
#                        post-fix closing-line value decides whether a haircut returns.
# ssd-paper-ev    2.4.0  (2026-11-17) doubleheader pairing guard, per-game cap by Kalshi game
#                        ticker, unresolved trades leave the cap.
# ssd-paper-ev    2.5.0  (2026-12-01, owner request) EPL and UCL three-way results join the
#                        universe: Kalshi's home / away / tie contracts priced against
#                        Pinnacle's 1X2 de-vigged jointly, NO on an outcome valued as its
#                        complement (nfr.three_way). Entry rule, stake, caps unchanged; the
#                        per-game cap spans all three contracts of a match.
# ssd-paper-ev    2.6.0  (2026-12-07, owner rules) no entry on an event starting more than
#                        PAPER_MAX_TIME_TO_START (3 days) ahead, and expected profit after the
#                        fee must be at least PAPER_MIN_NET_EDGE (0.5c) per contract. Earlier
#                        entries settle unchanged.
PAPER_STRATEGY_ID = "ssd-paper-ev"
PAPER_STRATEGY_VERSION = "2.6.0"
PAPER_STAKE = Decimal("10.00")
PAPER_MAX_OPEN = 50
PAPER_MAX_OPEN_PER_EVENT = 1
PAPER_MAX_SOURCE_AGE_SECONDS = Decimal(120)
# No bet on an event starting further ahead than this (owner rule 2026-12-07: "Do not allow
# bets more than 3 days in the future"). Applies to every paper strategy through
# reference_eligibility; real money has its own copy (nfr.live.limits.LIVE_MAX_TIME_TO_START).
PAPER_MAX_TIME_TO_START = timedelta(days=3)
# Minimum expected profit per contract after fees (owner, 2026-12-07; 0 = strictly positive
# from 2.0.0 to 2.5.0). Paper-trade closing-line value was -0.4c to -0.6c per contract over
# ~240 closed games, with the fair value moving ~1c against entries; set from the CLV
# breakdown by entry edge (nfr.trade_close). Real money: nfr.live.limits.LIVE_MIN_EV_PER_CONTRACT.
PAPER_MIN_NET_EDGE = Decimal("0.005")
# Selection-bias haircut on the fair probability (2.2.0 used 0.5c). Zero since 2.3.0; set it
# from the post-fix closing-line report (`entered_after=2026-11-15T00:22:00Z`) only once that
# shows a significant adverse move of the fair value after entry.
PAPER_ADVERSE_DRIFT = Decimal(0)
REQUIRED_SCORING_VERSION = "v3-robust-devig"
PAPER_EXECUTION_ASSUMPTION = "assumed_taker_fill_at_observed_ask"
PAPER_UNRESOLVED_AFTER = timedelta(hours=48)


def _decimal(value: Any) -> Decimal | None:
    if value in (None, "", "UNSCORED"):
        return None
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return result if result.is_finite() else None


def _aware(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else None
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo is not None else None


def venue_game_key(ticker: str | None) -> str | None:
    """League stem and game part of a Kalshi ticker, shared by its moneyline, spread and total
    series.

    ``KXNFLSPREAD-26NOV22PITPHI-PIT3`` -> ``KXNFL:26NOV22PITPHI``. ``None`` when not parseable.
    """

    parts = str(ticker or "").split("-")
    if len(parts) < 3 or not parts[0] or not parts[1]:
        return None
    stem = parts[0]
    for suffix in ("GAME", "SPREAD", "TOTAL", "MATCH"):
        if stem.endswith(suffix) and len(stem) > len(suffix):
            stem = stem[: -len(suffix)]
            break
    return f"{stem}:{parts[1]}"


def _trade_ticker(session, trade: DemoTradeRow) -> str | None:
    market = session.get(MarketRow, trade.market_id)
    return market.venue_ticker if market is not None else None


def paper_key(row: Mapping[str, Any]) -> str:
    """Stable one-entry key independent of polling time and opportunity creation time."""

    raw = "|".join(
        [
            str(row.get("kalshi_ticker") or ""),
            str(row.get("side") or "").upper(),
            PAPER_STRATEGY_ID,
            PAPER_STRATEGY_VERSION,
        ]
    )
    return "paper:" + sha256(raw.encode()).hexdigest()[:48]


def expected_profit_per_contract(row: Mapping[str, Any]) -> Decimal | None:
    """Expected profit of one $1-payout contract: robust fair - drift - ask - fee."""

    fair = _decimal(row.get("robust_fair_probability"))
    ask = _decimal(row.get("ask"))
    fee = _decimal(row.get("fee_per_contract"))
    if fair is None or ask is None or fee is None:
        return None
    return fair - PAPER_ADVERSE_DRIFT - ask - fee


@dataclass(frozen=True)
class PaperDecision:
    qualified: bool
    reason: str
    ask: Decimal | None = None
    quantity: Decimal | None = None
    fee: Decimal | None = None
    net_edge: Decimal | None = None
    available_liquidity: Decimal | None = None
    source_age_seconds: Decimal | None = None
    observed_at: datetime | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            key: str(value) if isinstance(value, Decimal) else value
            for key, value in asdict(self).items()
        }


def market_eligibility(row: Mapping[str, Any]) -> str | None:
    """Why a scan row's market cannot enter any paper strategy, or None (no storage, no clock).

    Shared by the taker strategy (``assess_row``) and the maker strategy
    (``nfr.paper_maker``): scoring version, live data, a reviewed settlement lifecycle and a
    half-point line.
    """

    market_type = str(row.get("market_type") or "").upper()
    policy, lifecycle_gap = settlement_policy(row.get("league"), row.get("market_type"))
    if row.get("scoring_version") != REQUIRED_SCORING_VERSION:
        return (
            f"row was scored under {row.get('scoring_version') or 'v1'}; the strategy needs "
            f"{REQUIRED_SCORING_VERSION} (real-size fee, robust de-vig)"
        )
    if str(row.get("data_environment") or "live") != "live":
        return "synthetic observations cannot enter the live paper record"
    if row.get("settlement_supported") is False or policy is None:
        return (
            f"paper settlement unsupported: "
            f"{row.get('settlement_gap') or lifecycle_gap or 'unreviewed lifecycle'}"
        )
    if str(row.get("period") or "FULL_GAME").upper() != policy["period"]:
        return f"period is unsupported for {row.get('league')} paper settlement"
    if row.get("event_rules") and str(row["event_rules"]) != policy["rules"]:
        return f"event rules {row['event_rules']} do not match paper policy {policy['rules']}"
    if market_type in {"SPREAD", "TOTAL"}:
        strike = _decimal(row.get("strike"))
        if strike is None or abs(strike) % 1 != Decimal("0.5"):
            return "integer/quarter or missing line has unsupported push/split lifecycle"
    return None


def reference_eligibility(row: Mapping[str, Any], now: datetime) -> str | None:
    """Why a scan row's reference cannot be traded on at ``now``, or None.

    Pregame and starting within ``PAPER_MAX_TIME_TO_START``, a valid fresh two-sided Pinnacle reference scored after receipt, and a source age
    within ``PAPER_MAX_SOURCE_AGE_SECONDS``.
    """

    scheduled_start = _aware(row.get("scheduled_start"))
    observed_at = _aware(row.get("latest_quote_received_at") or row.get("received_at"))
    source_age = _decimal(row.get("source_age_seconds"))
    if scheduled_start is None or scheduled_start <= now:
        return "event start is missing, naive or not in the future"
    if scheduled_start - now > PAPER_MAX_TIME_TO_START:
        return f"event starts more than {PAPER_MAX_TIME_TO_START.days} days ahead"
    if bool(row.get("is_live", False)):
        return "in-play markets are excluded by the paper strategy"
    if row.get("fair_valid") is not True:
        return f"source reference is not valid: {row.get('fair_reason') or 'unknown'}"
    if row.get("scored_after_receipt") is not True:
        return "reference was not scored after receipt"
    if observed_at is None or observed_at > now:
        return "quote observation time is missing or in the future"
    if source_age is None or source_age < 0 or source_age > PAPER_MAX_SOURCE_AGE_SECONDS:
        return f"source age {source_age} exceeds {PAPER_MAX_SOURCE_AGE_SECONDS}s or is unavailable"
    return None


def assess_row(
    row: Mapping[str, Any],
    *,
    now: datetime | None = None,
    open_positions: int = 0,
    event_open_positions: int = 0,
) -> PaperDecision:
    """Apply the frozen paper strategy rules without touching storage or the network."""

    now = now or datetime.now(UTC)
    ask = _decimal(row.get("ask"))
    fee = _decimal(row.get("fee_per_contract"))
    net_edge = expected_profit_per_contract(row)
    liquidity = _decimal(row.get("ask_size_contracts"))
    source_age = _decimal(row.get("source_age_seconds"))
    observed_at = _aware(row.get("latest_quote_received_at") or row.get("received_at"))
    quantity = PAPER_STAKE / ask if ask is not None and 0 < ask < 1 else None

    def rejection(reason: str) -> PaperDecision:
        return PaperDecision(
            qualified=False,
            reason=reason,
            ask=ask,
            quantity=quantity,
            fee=fee,
            net_edge=net_edge,
            available_liquidity=liquidity,
            source_age_seconds=source_age,
            observed_at=observed_at,
        )

    static = market_eligibility(row)
    if static is not None:
        return rejection(static)
    if open_positions >= PAPER_MAX_OPEN:
        return rejection(f"paper strategy already has {PAPER_MAX_OPEN} open positions")
    if event_open_positions >= PAPER_MAX_OPEN_PER_EVENT:
        return rejection(
            f"correlated exposure: the paper strategy already holds "
            f"{event_open_positions} open position(s) on this event "
            f"(limit {PAPER_MAX_OPEN_PER_EVENT})"
        )
    fresh = reference_eligibility(row, now)
    if fresh is not None:
        return rejection(fresh)
    if ask is None or not 0 < ask < 1 or quantity is None:
        return rejection("no executable ask was observed")
    if liquidity is None or liquidity < quantity:
        return rejection("displayed ask size does not cover the fixed-stake quantity")
    if fee is None or fee < 0:
        return rejection("fee evidence is unavailable or invalid")
    if net_edge is None or net_edge <= 0:
        return rejection(
            f"expected profit {net_edge} per contract after the fee and the "
            "adverse-drift haircut is not above zero under the least favourable de-vig"
        )
    if net_edge < PAPER_MIN_NET_EDGE:
        return rejection(
            f"expected profit {net_edge} per contract after the fee and the adverse-drift "
            f"haircut is below the {(PAPER_MIN_NET_EDGE * 100).normalize()}c minimum"
        )
    return PaperDecision(
        qualified=True,
        reason=(
            "fresh, future, liquid observed ask has positive expected profit after the fee; "
            "entry is an assumed taker fill, not a confirmed execution"
        ),
        ask=ask,
        quantity=quantity,
        fee=fee,
        net_edge=net_edge,
        available_liquidity=liquidity,
        source_age_seconds=source_age,
        observed_at=observed_at,
    )


def process_scan_rows(
    rows: list[Mapping[str, Any]],
    *,
    scan_summary: Mapping[str, Any] | None = None,
    database_url: str | None = None,
    now: datetime | None = None,
    session=None,
) -> dict[str, Any]:
    """Record one bounded scan and open at most its qualifying paper entries.

    The store's own idempotent scan outcome is the source of opportunity ids. The paper key is
    independent of ``opened_at`` and is protected by a partial unique index, so repeated polls,
    retries and process restarts converge on the same position.
    """

    now = now or datetime.now(UTC)
    materialized = [dict(row) for row in rows]

    def run(scoped) -> dict[str, Any]:
        summary = dict(scan_summary) if scan_summary is not None else None
        if summary is None:
            recorded = record.record_scan(materialized, session=scoped)
            summary = recorded.model_dump(mode="json")
        outcomes = summary.get("outcomes") or []
        if len(outcomes) != len(materialized):
            raise ValueError("scan summary outcomes do not align with the supplied rows")

        trades = TradeRepository(scoped)
        opened = duplicates = rejected = 0
        decisions: list[dict[str, Any]] = []
        # Best expected profit first, so when several lines on one event qualify in a scan the
        # per-event cap keeps the most valuable one rather than whichever was listed first.
        order = sorted(
            range(len(materialized)),
            key=lambda i: expected_profit_per_contract(materialized[i]) or Decimal(-1),
            reverse=True,
        )
        for index in order:
            row = materialized[index]
            outcome = outcomes[index]
            opportunity_id = outcome.get("opportunity_id")
            if not opportunity_id:
                rejected += 1
                decisions.append(
                    {
                        "row": index,
                        "qualified": False,
                        "outcome": "rejected",
                        "reason": "no positive raw-edge opportunity",
                        "sport": row.get("sport"),
                        "league": row.get("league"),
                        "market_type": row.get("market_type"),
                    }
                )
                continue
            key = paper_key(row)
            existing = trades.by_paper_key(key)
            # A trade whose market never finalized (marked unresolved) is not exposure the
            # strategy can manage; it must not hold the open-position cap forever.
            open_trades = [
                trade
                for trade in trades.open_for_strategy(PAPER_STRATEGY_ID)
                if trade.settlement_status != "unresolved"
            ]
            opportunity = scoped.get(OpportunityRow, opportunity_id)
            event_id = opportunity.event_id if opportunity is not None else None
            row_game = venue_game_key(row.get("kalshi_ticker"))
            # A re-observation of the position already held is a duplicate, not new exposure;
            # the cap counts every open position of the strategy, whatever its version. The
            # event is matched by stored event *or* by the venue game: a provider start-time
            # change mints a new event identity for the same game.
            event_open = sum(
                1
                for trade in open_trades
                if (
                    trade.event_id == event_id
                    or (
                        row_game is not None
                        and venue_game_key(_trade_ticker(scoped, trade)) == row_game
                    )
                )
                and (existing is None or trade.demo_trade_id != existing.demo_trade_id)
            )
            decision = assess_row(
                row,
                now=now,
                open_positions=sum(
                    1
                    for trade in open_trades
                    if existing is None or trade.demo_trade_id != existing.demo_trade_id
                ),
                event_open_positions=event_open,
            )
            if not decision.qualified:
                rejected += 1
                decisions.append(
                    {
                        "row": index,
                        "paper_key": key,
                        "outcome": "rejected",
                        "sport": row.get("sport"),
                        "league": row.get("league"),
                        "market_type": row.get("market_type"),
                        **decision.as_dict(),
                    }
                )
                continue
            trade = trading.open_demo_trade(
                opportunity_id,
                observation_id=outcome.get("observation_id"),
                stake=PAPER_STAKE,
                strategy_id=PAPER_STRATEGY_ID,
                strategy_version=PAPER_STRATEGY_VERSION,
                opened_at=now,
                paper_key=key,
                entry_source=str(row.get("source") or "owls_insight"),
                execution_assumption=PAPER_EXECUTION_ASSUMPTION,
                entry_observed_at=decision.observed_at,
                entry_quote_age_seconds=decision.source_age_seconds,
                entry_available_liquidity=decision.available_liquidity,
                entry_line_source=row.get("line_source"),
                entry_expected_return=decision.net_edge,
                session=scoped,
            )
            if existing is None:
                opened += 1
            else:
                duplicates += 1
            decisions.append(
                {
                    "row": index,
                    "paper_key": key,
                    "opportunity_id": opportunity_id,
                    "trade_id": trade.demo_trade_id,
                    "sport": row.get("sport"),
                    "league": row.get("league"),
                    "market_type": row.get("market_type"),
                    "outcome": "duplicate" if existing is not None else "opened",
                    **decision.as_dict(),
                }
            )
        decisions.sort(key=lambda decision: decision["row"])
        return {
            "strategy_id": PAPER_STRATEGY_ID,
            "strategy_version": PAPER_STRATEGY_VERSION,
            "rows": len(materialized),
            "opened": opened,
            "duplicates": duplicates,
            "rejected": rejected,
            "decisions": decisions,
        }

    if session is not None:
        return run(session)
    if database_url:
        with db.session_scope(database_url) as scoped:
            return run(scoped)
    with db.session_scope() as scoped:
        return run(scoped)


def contract_side_for(selection: Any, yes_side: Any) -> str | None:
    """``"yes"`` or ``"no"``: which Kalshi contract a canonical selection holds, or ``None``.

    A reviewed binary market maps YES to its recorded canonical side. The other canonical side
    is NO: the other outcome of a two-way market, or NOT_<outcome> on a soccer result contract
    (nfr.three_way). If the mapping is absent, refuse to infer. Paper settlement and the live
    executor (``nfr.live.executor``) both use this, so they can never disagree.
    """

    yes = str(yes_side or "").upper()
    selection = str(selection or "").upper()
    no_selection = (
        three_way.no_side(yes)
        if yes in three_way.OUTCOMES and (yes == "DRAW" or selection.startswith(three_way.NEGATION))
        else _other_side(yes)
    )
    if not yes or not selection or selection not in {yes, no_selection}:
        return None
    return "yes" if selection == yes else "no"


def _market_payload(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    market = payload.get("market")
    return market if isinstance(market, Mapping) else payload


async def settle_open_paper_trades(
    client,
    *,
    budget=None,
    database_url: str | None = None,
    max_markets: int = 10,
    cursor_path=None,
    now: datetime | None = None,
    strategy_ids: tuple[str, ...] = (PAPER_STRATEGY_ID,),
) -> dict[str, Any]:
    """Poll a bounded set of started markets and settle only finalized yes/no results.

    ``strategy_ids`` share the same bounded read budget; one market read settles every open
    position on that ticker, whichever strategy holds it.
    """

    now = now or datetime.now(UTC)
    with db.session_scope(database_url) as scoped:
        repository = TradeRepository(scoped)
        rows = [trade for sid in strategy_ids for trade in repository.open_for_strategy(sid)]
        pending = []
        for trade in rows:
            event = scoped.get(EventRow, trade.event_id)
            market = scoped.get(MarketRow, trade.market_id)
            # Kalshi markets only: other venues settle from their own results
            # (nfr.paper_best). Every market before the best-venue strategy is Kalshi.
            if (
                event is not None
                and market is not None
                and (market.venue or "kalshi") == "kalshi"
                and event.scheduled_start <= now
            ):
                pending.append(
                    {
                        "trade_id": trade.demo_trade_id,
                        "ticker": market.venue_ticker,
                        "selection": trade.selection,
                        "yes_side": market.yes_side,
                        "started_at": event.scheduled_start,
                    }
                )

    # Earliest start first (most likely to be final), rotated by a durable cursor so a slate
    # larger than ``max_markets`` - or a postponed game that never finalizes - cannot starve
    # the remaining positions of settlement reads.
    ordered = sorted(
        (item for item in pending if item["ticker"]),
        key=lambda item: (item["started_at"], item["ticker"]),
    )
    all_tickers = list(dict.fromkeys(item["ticker"] for item in ordered))
    cursor = _read_cursor(cursor_path) % len(all_tickers) if all_tickers else 0
    tickers = (all_tickers[cursor:] + all_tickers[:cursor])[:max_markets]
    counts = {"settled": 0, "unresolved": 0, "pending": 0, "errors": 0}
    requests_used = attempted = 0
    details: list[dict[str, Any]] = []
    for ticker in tickers:
        if budget is not None:
            try:
                budget.reserve("kalshi_rest")
                requests_used += 1
            except BudgetExceeded as error:
                counts["errors"] += 1
                details.append({"ticker": ticker, "error": f"budget: {error}"})
                break
        # The cursor advances only past tickers actually read (bug hunt M2): with fewer reads
        # than open tickers, the next cycle resumes where this one stopped.
        attempted += 1
        try:
            response = _market_payload(await client.market(ticker))
        except Exception as error:  # noqa: BLE001 - a transient venue failure stays pending
            counts["errors"] += 1
            details.append({"ticker": ticker, "error": f"{type(error).__name__}: {error}"})
            continue
        items = [entry for entry in pending if entry["ticker"] == ticker]
        try:
            # One transaction per ticker: the trade and its event/opportunity finalize
            # together, in the store this pass reads (``database_url``; bug hunt M4).
            with db.session_scope(database_url) as scoped:
                outcome = _apply_market_result(scoped, ticker, response, items, now)
        except Exception as error:  # noqa: BLE001 - one bad ticker must not stop the pass
            counts["errors"] += 1
            details.append({"ticker": ticker, "error": f"{type(error).__name__}: {error}"})
            continue
        for key in ("settled", "unresolved", "pending"):
            counts[key] += outcome[key]
        details.extend(outcome["details"])
    if cursor_path is not None and all_tickers:
        _write_cursor(cursor_path, (cursor + attempted) % len(all_tickers))
    settled, unresolved = counts["settled"], counts["unresolved"]
    pending_count, errors = counts["pending"], counts["errors"]

    return {
        "strategy_id": PAPER_STRATEGY_ID,
        "strategy_ids": list(strategy_ids),
        "requests_used": requests_used,
        "settled": settled,
        "unresolved": unresolved,
        "pending": pending_count,
        "errors": errors,
        "details": details,
    }


def _apply_market_result(scoped, ticker, response, items, now) -> dict[str, Any]:
    """Settle or mark unresolved every open position on ``ticker`` inside ``scoped``."""

    out: dict[str, Any] = {"settled": 0, "unresolved": 0, "pending": 0, "details": []}
    venue_result = str(response.get("result") or "").lower()
    venue_status = str(response.get("status") or "").lower()
    settlement_at = _aware(response.get("settlement_ts"))
    yes_payout = _yes_payout(response, venue_result)
    if venue_status == "finalized" and yes_payout is not None and settlement_at:
        for item in items:
            side = contract_side_for(item["selection"], item["yes_side"])
            if side is None:
                trading.mark_demo_trade_unresolved(
                    item["trade_id"],
                    note="stored canonical selection does not map to the market YES/NO sides",
                    observed_at=now,
                    session=scoped,
                )
                out["unresolved"] += 1
                continue
            payout = yes_payout if side == "yes" else Decimal(1) - yes_payout
            # A scalar settlement (e.g. a tennis retirement) pays a fraction of $1; it is
            # an authoritative venue payout, recorded as "closed" at that price.
            outcome = "won" if payout == 1 else "lost" if payout == 0 else "closed"
            trading.settle_demo_trade(
                item["trade_id"],
                result=outcome,
                settlement_price=payout,
                closed_at=settlement_at,
                settlement_source="kalshi_market_result",
                settlement_observed_at=now,
                settlement_note=(
                    f"Kalshi finalized result={venue_result}"
                    + (f" yes_payout={yes_payout}" if venue_result == "scalar" else "")
                ),
                session=scoped,
            )
            trade = scoped.get(DemoTradeRow, item["trade_id"])
            if trade is not None:
                event = scoped.get(EventRow, trade.event_id)
                opportunity = scoped.get(OpportunityRow, trade.opportunity_id)
                if event is not None:
                    event.state = "final"
                    event.result = venue_result
                if opportunity is not None:
                    opportunity.current_status = "settled"
                    opportunity.last_detected_at = max(opportunity.last_detected_at, settlement_at)
            out["settled"] += 1
            out["details"].append(
                {"ticker": ticker, "trade_id": item["trade_id"], "status": outcome}
            )
        return out
    event_started = min(item["started_at"] for item in items)
    if venue_status in {"closed", "finalized"} and now - event_started > PAPER_UNRESOLVED_AFTER:
        note = (
            "venue market is closed without an authoritative finalized yes/no result "
            "and settlement timestamp"
        )
        for item in items:
            trading.mark_demo_trade_unresolved(
                item["trade_id"], note=note, observed_at=now, session=scoped
            )
            out["unresolved"] += 1
        out["details"].append({"ticker": ticker, "status": "unresolved", "reason": note})
    else:
        out["pending"] += len(items)
    return out


def _yes_payout(market: Mapping[str, Any], result: str) -> Decimal | None:
    """Dollar payout of one YES contract from a finalized venue record, or ``None``.

    ``yes``/``no`` pay 1/0. ``scalar`` pays the recorded settlement value, which must be a
    dollar price in [0, 1]; anything else is left unresolved rather than guessed.
    """

    if result == "yes":
        return Decimal(1)
    if result == "no":
        return Decimal(0)
    if result != "scalar":
        return None
    for key in ("settlement_value_dollars", "settlement_value"):
        value = _decimal(market.get(key))
        if value is not None:
            return value if 0 <= value <= 1 else None
    return None


def _read_cursor(path) -> int:
    if path is None:
        return 0
    try:
        return int(json.loads(Path(path).read_text()).get("cursor") or 0)
    except (OSError, TypeError, ValueError):
        return 0


def _write_cursor(path, cursor: int) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps({"cursor": cursor}) + "\n")


def _other_side(side: str) -> str:
    if side == "OVER":
        return "UNDER"
    if side == "UNDER":
        return "OVER"
    if side == "HOME":
        return "AWAY"
    if side == "AWAY":
        return "HOME"
    if side == "YES":
        return "NO"
    if side == "NO":
        return "YES"
    return "UNKNOWN"
