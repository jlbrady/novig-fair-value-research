"""Paper-trading ledger: explicit demo decisions on top of recorded opportunities.

A demo trade is **never** created automatically from an opportunity. Detection and the
decision to take a position are different events, and the ledger keeps them separate so the
research record cannot be mistaken for a strategy result. Every row is labelled
``is_simulated`` by the store; nothing here touches a venue order path.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from nfr.persistence import db
from nfr.persistence.records import DemoTradeRecord, TradeSettlement
from nfr.persistence.repositories import (
    ObservationRepository,
    OpportunityRepository,
    TradeRepository,
)

SETTLEMENT_RESULTS = frozenset({"won", "lost", "push", "void", "closed"})


def _settle(
    row,
    *,
    result: str,
    settlement_price: Decimal | None,
    closed_at: datetime | None,
    settlement_status: str = "resolved",
    settlement_source: str | None = None,
    settlement_observed_at: datetime | None = None,
    settlement_note: str | None = None,
    fee_total: Decimal | None = None,
):
    if result not in SETTLEMENT_RESULTS:
        raise ValueError(f"unknown settlement result {result!r}")
    closed_at = closed_at or datetime.now(UTC)
    if closed_at.tzinfo is None:
        raise ValueError("naive datetime refused")
    entry_price = Decimal(row.entry_price)
    stake = Decimal(row.stake)
    quantity = Decimal(row.quantity)
    if settlement_price is None:
        settlement_price = {
            "won": Decimal(1),
            "lost": Decimal(0),
        }.get(result, entry_price)
    if not (0 <= settlement_price <= 1):
        raise ValueError("settlement price must be a contract price in [0, 1]")
    payout = quantity * settlement_price
    gross_pnl = payout - stake
    fee = Decimal(row.entry_fee_per_contract or 0)
    # A commission venue charges on realized net winnings, known only at settlement.
    net_pnl = gross_pnl - (Decimal(fee_total) if fee_total is not None else fee * quantity)
    return TradeSettlement(
        result=result,
        settlement_price=settlement_price,
        payout=payout,
        gross_pnl=gross_pnl,
        net_pnl=net_pnl,
        return_fraction=net_pnl / stake if stake else Decimal(0),
        closed_at=closed_at,
        settlement_status=settlement_status,
        settlement_source=settlement_source,
        settlement_observed_at=settlement_observed_at or closed_at,
        settlement_note=settlement_note,
    )


def open_demo_trade(
    opportunity_id: str,
    *,
    observation_id: str | None = None,
    stake: Decimal,
    strategy_id: str,
    strategy_version: str = "unversioned",
    opened_at: datetime | None = None,
    paper_key: str | None = None,
    entry_source: str | None = None,
    execution_assumption: str | None = None,
    entry_observed_at: datetime | None = None,
    entry_quote_age_seconds: Decimal | None = None,
    entry_available_liquidity: Decimal | None = None,
    entry_line_source: str | None = None,
    entry_expected_return: Decimal | None = None,
    entry_fee_per_contract: Decimal | None = None,
    venue: str | None = None,
    fee_basis: str | None = None,
    venue_ref: dict | None = None,
    entry_alternatives: list | None = None,
    session=None,
) -> object:
    """Open a simulated position at the opportunity's latest observed price.

    ``entry_fee_per_contract`` overrides the observation's fee when the strategy priced the
    fee at a different position size (the best-venue strategy, ``nfr.paper_best``); the other new keywords
    are recorded only for that strategy. Omitted, behaviour is exactly as before.
    """
    stake = Decimal(stake)
    if stake <= 0:
        raise ValueError("stake must be positive")
    opened_at = opened_at or datetime.now(UTC)
    if opened_at.tzinfo is None:
        raise ValueError("naive datetime refused")

    def run(scoped):
        opportunity = OpportunityRepository(scoped).get(opportunity_id)
        if opportunity is None:
            raise KeyError(opportunity_id)
        observation = (
            ObservationRepository(scoped).get(observation_id)
            if observation_id
            else ObservationRepository(scoped).latest(opportunity_id)
        )
        if observation is None or observation.market_price is None:
            raise ValueError("opportunity has no priced observation to trade against")
        if observation.opportunity_id != opportunity.opportunity_id:
            raise ValueError("the supplied observation does not belong to the opportunity")
        entry_price = Decimal(observation.market_price)
        if not (0 < entry_price < 1):
            raise ValueError("entry price must be a contract price in (0, 1)")
        row, _created = TradeRepository(scoped).upsert(
            DemoTradeRecord(
                opportunity_id=opportunity.opportunity_id,
                event_id=opportunity.event_id,
                market_id=opportunity.market_id,
                selection=opportunity.selection,
                strategy_id=strategy_id,
                strategy_version=strategy_version,
                status="open",
                opened_at=opened_at,
                paper_key=paper_key,
                stake=stake,
                quantity=stake / entry_price,
                entry_price=entry_price,
                entry_fair_probability=observation.fair_probability,
                entry_probability_edge=observation.probability_edge,
                # The strategy's own decision value wins over the stored observation figure.
                entry_expected_return=(
                    entry_expected_return
                    if entry_expected_return is not None
                    else observation.expected_return
                ),
                entry_fee_per_contract=(
                    entry_fee_per_contract
                    if entry_fee_per_contract is not None
                    else observation.fee_per_contract
                ),
                entry_source=entry_source or observation.source,
                entry_observed_at=entry_observed_at or observation.observed_at,
                entry_quote_age_seconds=(
                    entry_quote_age_seconds
                    if entry_quote_age_seconds is not None
                    else observation.quote_age_seconds
                ),
                entry_available_liquidity=(
                    entry_available_liquidity
                    if entry_available_liquidity is not None
                    else observation.available_liquidity
                ),
                entry_fees_total=(
                    Decimal(
                        entry_fee_per_contract
                        if entry_fee_per_contract is not None
                        else observation.fee_per_contract or 0
                    )
                    * (stake / entry_price)
                ),
                execution_assumption=execution_assumption,
                entry_line_source=entry_line_source
                or (observation.allowances or {}).get("line_source"),
                entry_observation_id=observation.observation_id,
                venue=venue,
                fee_basis=fee_basis,
                venue_ref=venue_ref,
                entry_alternatives=entry_alternatives,
                settlement_status="pending",
                data_environment=opportunity.data_environment,
            )
        )
        return row

    if session is not None:
        return run(session)
    with db.session_scope() as scoped:
        return run(scoped)


def settle_demo_trade(
    demo_trade_id: str,
    *,
    result: str,
    settlement_price: Decimal | None = None,
    closed_at: datetime | None = None,
    settlement_source: str | None = None,
    settlement_observed_at: datetime | None = None,
    settlement_note: str | None = None,
    fee_total: Decimal | None = None,
    session=None,
) -> object:
    """Settle a simulated position: ``won``/``lost``/``push``/``void``/``closed``.

    ``fee_total`` replaces ``entry fee × quantity`` for a venue that charges at settlement
    (a commission on net winnings); omitted, the entry fee applies as before.
    """

    def run(scoped):
        trades = TradeRepository(scoped)
        row = trades.get(demo_trade_id)
        if row is None:
            raise KeyError(demo_trade_id)
        if row.status != "open":
            raise ValueError(f"trade is already {row.status}")
        return trades.apply_settlement(
            demo_trade_id,
            _settle(
                row,
                result=result,
                settlement_price=settlement_price,
                closed_at=closed_at,
                settlement_source=settlement_source,
                settlement_observed_at=settlement_observed_at,
                settlement_note=settlement_note,
                fee_total=fee_total,
            ),
        )

    if session is not None:
        return run(session)
    with db.session_scope() as scoped:
        return run(scoped)


def mark_demo_trade_unresolved(
    demo_trade_id: str,
    *,
    note: str,
    observed_at: datetime | None = None,
    session=None,
) -> object:
    """Mark a still-open paper trade unresolved without fabricating an outcome."""

    observed_at = observed_at or datetime.now(UTC)
    if observed_at.tzinfo is None:
        raise ValueError("naive datetime refused")

    def run(scoped):
        row = TradeRepository(scoped).get(demo_trade_id)
        if row is None:
            raise KeyError(demo_trade_id)
        if row.status != "open":
            raise ValueError(f"trade is already {row.status}")
        row.settlement_status = "unresolved"
        row.settlement_observed_at = observed_at
        row.settlement_note = note
        scoped.flush()
        return row

    if session is not None:
        return run(session)
    with db.session_scope() as scoped:
        return run(scoped)


def close_demo_trade(
    demo_trade_id: str,
    *,
    exit_price: Decimal,
    closed_at: datetime | None = None,
    session=None,
) -> object:
    """Close a simulated position at an observed exit price (not a settlement)."""
    return settle_demo_trade(
        demo_trade_id,
        result="closed",
        settlement_price=Decimal(exit_price),
        closed_at=closed_at,
        session=session,
    )
