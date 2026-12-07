"""Prospective maker paper strategy ``ssd-paper-maker`` 1.0.0 (simulated resting bids).

Purpose: an out-of-sample test of the lead found offline by ``research/maker_simulation.py``
(``maker-sim-v0``, 2026-11-15: filled bids at a 0.5c margin, +1.04c +/- 0.35c net closing-line
value over 13 events). The rules below are frozen to that simulation so the live record
tests the same hypothesis; evaluation is pre-registered in ``docs/PAPER_DEMO_CONTRACT.md``.

Every order is simulated. Nothing is sent to Kalshi, and the strategy makes no provider
request of its own: it reads the census rows and the ``/markets`` pages the runner already
fetched this cycle.

Rules (``maker-sim-v0`` semantics):

* **One order per (ticker, contract side) for the strategy's life.** At the first eligible
  row of a side (the taker's market and reference eligibility checks), bid the highest cent
  strictly below the ask whose expected profit ``robust fair - bid - maker fee(bid)`` is above
  ``MAKER_MARGIN``. No bid clears it: no order, and the side may be tried again later.
* **Cancel** at the first later eligible row of that side where the expected profit at the
  order's price is no longer above the margin. Rows that are not eligible (stale reference,
  for example) neither confirm nor cancel. **Expire** at the scheduled start.
* **Fill (conservative)**: when this cycle's ``/markets`` snapshot of the ticker shows the
  volume increased since the order's baseline snapshot *and* the last trade on the side
  printed strictly below the bid, or the side's ask is strictly below the bid. A print *at*
  the bid is not a fill (queue position unknown). Fills are checked before cancels within a
  cycle, because the snapshot precedes this cycle's scoring.
* A fill opens a ``DemoTradeRow`` at the bid, with the maker fee per contract at the order's
  quantity, so settlement, closing-line value and performance reuse the paper ledger.

Evidence that the frozen rule does not use is recorded on each order for later analysis:
volume change against our quantity, ask size, and the longest gap between confirmations.

Maker fee: every series we trade is ``quadratic_with_maker_fees`` (public ``GET /series``,
2026-11-14): ``ceil_to_cent(0.0175 x multiplier x Q x P x (1 - P))`` per fill.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from hashlib import sha256
from typing import Any

from sqlalchemy import select

from nfr.paper_demo import market_eligibility, reference_eligibility
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow, PaperOrderRow
from nfr.persistence.records import DemoTradeRecord, OpportunityRecord
from nfr.persistence.repositories import OpportunityRepository, TradeRepository

MAKER_STRATEGY_ID = "ssd-paper-maker"
MAKER_STRATEGY_VERSION = "1.1.0"  # 1.1.0 (2026-12-07): no event over 3 days ahead
# Opportunity records that anchor maker fills; excluded from the opportunity listing.
MAKER_MODEL_ID = "ssd-paper-maker"
MAKER_MARGIN = Decimal("0.005")
MAKER_STAKE = Decimal("10.00")
MAKER_FEE_COEFFICIENT = Decimal("0.07") / 4  # 0.0175
# A paper safety cap, far above the open positions expected at a ~6% fill rate.
MAKER_MAX_OPEN_POSITIONS = 200
MAKER_EXECUTION_ASSUMPTION = "simulated_maker_fill_print_through_bid"
# Retired 2026-11-15 (see docs/PAPER_DEMO_CONTRACT.md, "ssd-paper-maker: retired"): 1.0.0 left
# bids resting on lines that had vanished from the feed, and those were the fills. With stale
# bids cancelled (maker-sim-v1 fresh_reference) the simulated edge is about zero. A retired
# strategy places nothing and checks no fills; its resting orders are cancelled with
# MAKER_RETIREMENT_REASON and its filled trades settle as recorded.
MAKER_ACTIVE = False
MAKER_RETIREMENT_REASON = "strategy retired: stale-reference defect (maker-sim-v1)"
CENT = Decimal("0.01")


def _decimal(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return result if result.is_finite() else None


def order_fee_per_contract(
    price: Decimal,
    multiplier: Decimal = Decimal(1),
    stake: Decimal = MAKER_STAKE,
    coefficient: Decimal = MAKER_FEE_COEFFICIENT,
) -> Decimal:
    """Maker fee per contract for a ``stake``-dollar order at ``price``, rounded up a cent."""

    quantity = stake / price
    total = (coefficient * multiplier * quantity * price * (1 - price) / CENT).to_integral_value(
        rounding=ROUND_CEILING
    ) * CENT
    return total / quantity


def choose_bid(
    robust_fair: Decimal,
    ask: Decimal,
    margin: Decimal = MAKER_MARGIN,
    multiplier: Decimal = Decimal(1),
) -> Decimal | None:
    """Highest cent strictly below ``ask`` with ``robust_fair - bid - fee > margin``."""

    bid = (ask - CENT).quantize(CENT)
    while bid >= CENT:
        if robust_fair - bid - order_fee_per_contract(bid, multiplier) > margin:
            return bid
        bid -= CENT
    return None


def contract_side(row: Mapping[str, Any]) -> str:
    """``yes`` when the row's selection is the market's YES side, else ``no``."""

    return "yes" if str(row.get("side")).upper() == str(row.get("yes_side")).upper() else "no"


def side_snapshot(market: Mapping[str, Any], side: str) -> dict[str, Decimal | None]:
    """Venue state of one contract side from a ``/markets`` entry.

    The NO ask rests opposite the YES bid, so its size is ``yes_bid_size_fp``. The last trade
    price is published for YES; NO's is ``1 - last``. A zero last price means no trade yet.
    """

    last_yes = _decimal(market.get("last_price_dollars"))
    if last_yes is not None and last_yes <= 0:
        last_yes = None
    if side == "yes":
        ask = _decimal(market.get("yes_ask_dollars"))
        ask_size = _decimal(market.get("yes_ask_size_fp"))
        last = last_yes
    else:
        ask = _decimal(market.get("no_ask_dollars"))
        ask_size = _decimal(market.get("yes_bid_size_fp"))
        last = None if last_yes is None else 1 - last_yes
    return {
        "volume": _decimal(market.get("volume_fp")) or Decimal(0),
        "last": last,
        "ask": ask if ask is not None and ask > 0 else None,
        "ask_size": ask_size,
    }


def fill_evidence(price: Decimal, baseline_volume: Decimal, snap: Mapping[str, Any]) -> str | None:
    """The frozen fill rule: ``print_below_bid``, ``ask_through_bid`` or None."""

    traded = snap["volume"] > baseline_volume
    if traded and snap["last"] is not None and snap["last"] < price:
        return "print_below_bid"
    if snap["ask"] is not None and snap["ask"] < price:
        return "ask_through_bid"
    return None


def order_key(ticker: str, side: str) -> str:
    return f"{MAKER_STRATEGY_ID}:{ticker}:{side}"


def _public_id(prefix: str, key: str) -> str:
    return f"{prefix}_{sha256(key.encode()).hexdigest()[:32]}"


def _aware(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        moment = value
    else:
        try:
            moment = datetime.fromisoformat(str(value))
        except (TypeError, ValueError):
            return None
    return moment.astimezone(UTC) if moment.tzinfo is not None else None


_TABLE_READY: set[str] = set()


def _ensure_table(scoped) -> None:
    """The runner never runs ``init_db``; create the order table on first use."""

    bind = scoped.get_bind()
    key = str(bind.url)
    if key not in _TABLE_READY:
        PaperOrderRow.__table__.create(bind, checkfirst=True)
        _TABLE_READY.add(key)


def _open_fill(scoped, order: PaperOrderRow, now: datetime) -> DemoTradeRow:
    """Open the paper position for a filled order at the order's own price and maker fee."""

    opportunity, _ = OpportunityRepository(scoped).upsert(
        OpportunityRecord(
            event_id=order.event_id,
            market_id=order.market_id,
            selection=order.selection,
            model_id=MAKER_MODEL_ID,
            model_version=MAKER_STRATEGY_VERSION,
            first_detected_at=order.placed_at,
            last_detected_at=now,
            last_qualifying_at=now,
            # A bookkeeping anchor for the trade, never an advertised opportunity.
            current_status="expired",
            data_environment=order.data_environment,
        )
    )
    fair = order.last_fair_probability
    trade, _ = TradeRepository(scoped).upsert(
        DemoTradeRecord(
            opportunity_id=opportunity.opportunity_id,
            event_id=order.event_id,
            market_id=order.market_id,
            selection=order.selection,
            strategy_id=MAKER_STRATEGY_ID,
            strategy_version=MAKER_STRATEGY_VERSION,
            status="open",
            opened_at=now,
            paper_key="maker:" + sha256(order.order_key.encode()).hexdigest()[:48],
            stake=MAKER_STAKE,
            quantity=order.quantity,
            entry_price=order.price,
            entry_fair_probability=fair,
            entry_probability_edge=(fair - order.price) if fair is not None else None,
            entry_expected_return=order.last_robust_fair - order.price - order.fee_per_contract,
            entry_fee_per_contract=order.fee_per_contract,
            entry_source="kalshi_markets_snapshot",
            entry_observed_at=now,
            entry_quote_age_seconds=None,
            entry_available_liquidity=order.fill_ask_size,
            entry_fees_total=order.fee_per_contract * order.quantity,
            execution_assumption=MAKER_EXECUTION_ASSUMPTION,
            entry_line_source=order.line_source,
            entry_observation_id=order.last_confirmed_observation_id,
            settlement_status="pending",
            data_environment=order.data_environment,
        )
    )
    return trade


def _retire(scoped, now: datetime) -> dict[str, Any]:
    """Cancel every resting order of the retired strategy; place and fill nothing."""

    resting = scoped.scalars(
        select(PaperOrderRow).where(
            PaperOrderRow.strategy_id == MAKER_STRATEGY_ID,
            PaperOrderRow.status == "resting",
        )
    ).all()
    for order in resting:
        order.status, order.closed_at = "cancelled", now
        order.close_reason = MAKER_RETIREMENT_REASON
    scoped.flush()
    return {
        "strategy_id": MAKER_STRATEGY_ID,
        "strategy_version": MAKER_STRATEGY_VERSION,
        "active": False,
        "retired_cancelled": len(resting),
        "resting": 0,
    }


def process_maker_cycle(
    rows: list[Mapping[str, Any]],
    markets: list[Mapping[str, Any]],
    *,
    scan_summary: Mapping[str, Any],
    now: datetime | None = None,
    database_url: str | None = None,
    session=None,
) -> dict[str, Any]:
    """One maker cycle: fills and expiries first, then confirmations, cancels and placements.

    ``rows`` and ``scan_summary`` are this cycle's census rows and their store outcomes;
    ``markets`` is the cycle's ``/markets`` snapshot, the only fill evidence.
    """

    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("naive datetime refused")
    materialized = [dict(row) for row in rows]
    outcomes = list(scan_summary.get("outcomes") or [])
    if len(outcomes) != len(materialized):
        raise ValueError("scan summary outcomes do not align with the supplied rows")
    snapshots = {str(m.get("ticker")): m for m in markets if m.get("ticker")}

    def run(scoped) -> dict[str, Any]:
        _ensure_table(scoped)
        counts = {
            "placed": 0,
            "confirmed": 0,
            "cancelled": 0,
            "filled": 0,
            "expired": 0,
            "no_profitable_bid": 0,
            "ineligible_rows": 0,
        }
        fills: list[dict[str, Any]] = []
        if not MAKER_ACTIVE:
            return _retire(scoped, now)
        resting = scoped.scalars(
            select(PaperOrderRow).where(
                PaperOrderRow.strategy_id == MAKER_STRATEGY_ID,
                PaperOrderRow.status == "resting",
            )
        ).all()

        # 1. Fills and expiries, from the snapshot taken before this cycle's scoring.
        open_positions = len(TradeRepository(scoped).open_for_strategy(MAKER_STRATEGY_ID))
        for order in resting:
            if now >= order.scheduled_start:
                order.status, order.closed_at = "expired", order.scheduled_start
                order.close_reason = "event started while resting"
                counts["expired"] += 1
                continue
            market = snapshots.get(order.venue_ticker)
            if market is None:
                continue
            snap = side_snapshot(market, order.contract_side)
            evidence = fill_evidence(order.price, order.baseline_volume, snap)
            if evidence and open_positions < MAKER_MAX_OPEN_POSITIONS:
                order.status, order.closed_at = "filled", now
                order.fill_evidence = evidence
                order.fill_volume_delta = snap["volume"] - order.baseline_volume
                order.fill_last_price, order.fill_ask = snap["last"], snap["ask"]
                order.fill_ask_size = snap["ask_size"]
                order.close_reason = f"simulated fill: {evidence}"
                trade = _open_fill(scoped, order, now)
                order.demo_trade_id = trade.demo_trade_id
                open_positions += 1
                counts["filled"] += 1
                fills.append(
                    {
                        "order_id": order.order_id,
                        "ticker": order.venue_ticker,
                        "side": order.contract_side,
                        "price": str(order.price),
                        "evidence": evidence,
                        "trade_id": trade.demo_trade_id,
                    }
                )
                continue
            order.baseline_volume, order.baseline_at = snap["volume"], now
        scoped.flush()

        # 2. Confirm, cancel or place from this cycle's eligible rows.
        for row, outcome in zip(materialized, outcomes, strict=True):
            ticker = row.get("kalshi_ticker")
            if not ticker or outcome.get("status") == "rejected":
                continue
            reason = market_eligibility(row) or reference_eligibility(row, now)
            robust = _decimal(row.get("robust_fair_probability"))
            ask = _decimal(row.get("ask"))
            if reason is not None or robust is None or ask is None or not 0 < ask < 1:
                counts["ineligible_rows"] += 1
                continue
            side = contract_side(row)
            key = order_key(str(ticker), side)
            order = scoped.scalars(
                select(PaperOrderRow).where(PaperOrderRow.order_key == key)
            ).first()
            fair = _decimal(row.get("fair_probability"))
            if order is not None:
                if order.status != "resting":
                    continue  # one order per side for the strategy's life
                gap = Decimal(str((now - order.last_confirmed_at).total_seconds()))
                order.max_unconfirmed_seconds = max(order.max_unconfirmed_seconds, gap)
                order.last_confirmed_at = now
                order.last_confirmed_observation_id = outcome.get("observation_id")
                order.last_fair_probability, order.last_robust_fair = fair, robust
                if robust - order.price - order.fee_per_contract <= MAKER_MARGIN:
                    order.status, order.closed_at = "cancelled", now
                    order.close_reason = "expected profit at the order price no longer above margin"
                    counts["cancelled"] += 1
                else:
                    counts["confirmed"] += 1
                continue
            multiplier = _decimal(row.get("fee_multiplier")) or Decimal(1)
            bid = choose_bid(robust, ask, MAKER_MARGIN, multiplier)
            market = snapshots.get(str(ticker))
            if bid is None or market is None:
                counts["no_profitable_bid"] += 1
                continue
            fee = order_fee_per_contract(bid, multiplier)
            snap = side_snapshot(market, side)
            scoped.add(
                PaperOrderRow(
                    order_id=_public_id("ord", key),
                    order_key=key,
                    strategy_id=MAKER_STRATEGY_ID,
                    strategy_version=MAKER_STRATEGY_VERSION,
                    status="resting",
                    venue_ticker=str(ticker),
                    contract_side=side,
                    selection=str(row.get("side")).upper(),
                    market_id=outcome["market_id"],
                    event_id=outcome["event_id"],
                    scheduled_start=_aware(row.get("scheduled_start")),
                    line_source=row.get("line_source"),
                    price=bid,
                    quantity=MAKER_STAKE / bid,
                    fee_per_contract=fee,
                    fee_multiplier=multiplier,
                    placed_at=now,
                    placed_observation_id=outcome.get("observation_id"),
                    placed_ask=ask,
                    placed_fair_probability=fair,
                    placed_robust_fair=robust,
                    placed_expected_profit=robust - bid - fee,
                    last_confirmed_at=now,
                    last_confirmed_observation_id=outcome.get("observation_id"),
                    last_fair_probability=fair,
                    last_robust_fair=robust,
                    max_unconfirmed_seconds=Decimal(0),
                    baseline_at=now,
                    baseline_volume=snap["volume"],
                    data_environment=str(row.get("data_environment") or "live"),
                )
            )
            scoped.flush()
            counts["placed"] += 1

        resting_now = scoped.scalars(
            select(PaperOrderRow.order_id).where(
                PaperOrderRow.strategy_id == MAKER_STRATEGY_ID,
                PaperOrderRow.status == "resting",
            )
        ).all()
        return {
            "strategy_id": MAKER_STRATEGY_ID,
            "strategy_version": MAKER_STRATEGY_VERSION,
            "margin": str(MAKER_MARGIN),
            "rows": len(materialized),
            "snapshot_tickers": len(snapshots),
            "resting": len(resting_now),
            **counts,
            "fills": fills,
        }

    if session is not None:
        return run(session)
    with db.session_scope(database_url) as scoped:
        return run(scoped)
