"""SQLAlchemy 2.0 models. Decimals are stored as text to stay exact on SQLite and portable.

See docs/PERSISTENCE_AND_API_SPEC.md §3 for the column contract.
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    ForeignKey,
    Index,
    String,
    Text,
    TypeDecorator,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    return datetime.now(UTC)


class DecimalText(TypeDecorator):
    """Exact decimal storage as text; no float round-trip on SQLite."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return str(Decimal(str(value)))

    def process_result_value(self, value, dialect):
        return None if value is None else Decimal(str(value))


class JSONText(TypeDecorator):
    """Small JSON payloads without a dialect-specific JSON type."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        import json

        return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        import json

        return json.loads(value)


class UtcDateTime(TypeDecorator):
    """Timezone-aware UTC storage as ISO text, so reads stay aware on SQLite too."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime refused")
        return value.astimezone(UTC).isoformat()

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        parsed = datetime.fromisoformat(value)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now, onupdate=utc_now)


class EventRow(TimestampMixin, Base):
    __tablename__ = "events"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    identity_key: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    sport: Mapped[str] = mapped_column(String(48))
    league: Mapped[str] = mapped_column(String(48))
    home_participant: Mapped[str] = mapped_column(String(120))
    away_participant: Mapped[str] = mapped_column(String(120))
    display_name: Mapped[str] = mapped_column(String(240), default="")
    scheduled_start: Mapped[datetime] = mapped_column(UtcDateTime, index=True)
    state: Mapped[str] = mapped_column(String(24), default="scheduled")
    result: Mapped[str | None] = mapped_column(String(48), nullable=True)
    provider_refs: Mapped[dict[str, Any]] = mapped_column(JSONText, default=dict)
    data_environment: Mapped[str] = mapped_column(String(16), default="live", index=True)

    __table_args__ = (Index("ix_events_sport_league", "sport", "league"),)


class MarketRow(TimestampMixin, Base):
    __tablename__ = "markets"

    market_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    identity_key: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    event_id: Mapped[str] = mapped_column(ForeignKey("events.event_id"), index=True)
    market_type: Mapped[str] = mapped_column(String(24))
    period: Mapped[str] = mapped_column(String(32), default="FULL_GAME")
    strike: Mapped[str | None] = mapped_column(String(24), nullable=True)
    is_live: Mapped[bool] = mapped_column(Boolean, default=False)
    venue: Mapped[str] = mapped_column(String(24), default="kalshi")
    venue_ticker: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    venue_event_ticker: Mapped[str | None] = mapped_column(String(96), nullable=True)
    yes_side: Mapped[str | None] = mapped_column(String(16), nullable=True)
    data_environment: Mapped[str] = mapped_column(String(16), default="live", index=True)

    __table_args__ = (Index("ix_markets_type_period", "market_type", "period"),)


class OpportunityRow(TimestampMixin, Base):
    __tablename__ = "opportunities"

    opportunity_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    identity_key: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    event_id: Mapped[str] = mapped_column(ForeignKey("events.event_id"), index=True)
    market_id: Mapped[str] = mapped_column(ForeignKey("markets.market_id"), index=True)
    selection: Mapped[str] = mapped_column(String(16))
    model_id: Mapped[str] = mapped_column(String(64))
    model_version: Mapped[str] = mapped_column(String(64))
    first_detected_at: Mapped[datetime] = mapped_column(UtcDateTime)
    last_detected_at: Mapped[datetime] = mapped_column(UtcDateTime, index=True)
    last_qualifying_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    current_status: Mapped[str] = mapped_column(String(24), default="active", index=True)
    data_environment: Mapped[str] = mapped_column(String(16), default="live", index=True)

    __table_args__ = (Index("ix_opportunities_market_selection", "market_id", "selection"),)


class ObservationRow(Base):
    __tablename__ = "observations"

    observation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    identity_key: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    # Nullable so the store can hold a census: a row the system saw for a market/selection
    # that never had a positive edge still persists its observation, unattached to any
    # opportunity (docs/PERSISTENCE_AND_API_SPEC.md §4a).
    opportunity_id: Mapped[str | None] = mapped_column(
        ForeignKey("opportunities.opportunity_id"), nullable=True, index=True
    )
    market_id: Mapped[str] = mapped_column(ForeignKey("markets.market_id"), index=True)
    selection: Mapped[str] = mapped_column(String(16))
    observed_at: Mapped[datetime] = mapped_column(UtcDateTime)
    ingested_at: Mapped[datetime] = mapped_column(UtcDateTime)
    source: Mapped[str] = mapped_column(String(32))
    source_market_id: Mapped[str | None] = mapped_column(String(96), nullable=True)
    market_price: Mapped[Decimal] = mapped_column(DecimalText)
    market_odds_decimal: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    market_implied_probability: Mapped[Decimal] = mapped_column(DecimalText)
    fair_price: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    fair_probability: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    probability_edge: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    expected_return: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    raw_edge: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    net_edge: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    fee_per_contract: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    allowances: Mapped[dict[str, Any]] = mapped_column(JSONText, default=dict)
    available_liquidity: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    evaluated_quantity: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    decision: Mapped[str | None] = mapped_column(String(48), nullable=True)
    research_decision: Mapped[str | None] = mapped_column(String(48), nullable=True)
    settlement_basis: Mapped[str | None] = mapped_column(String(48), nullable=True)
    quote_age_seconds: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    book_state: Mapped[str | None] = mapped_column(String(24), nullable=True)
    raw_record_id: Mapped[str | None] = mapped_column(String(96), nullable=True)
    data_environment: Mapped[str] = mapped_column(String(16), default="live", index=True)

    __table_args__ = (
        Index("ix_observations_opportunity_observed", "opportunity_id", "observed_at"),
        Index("ix_observations_observed_at", "observed_at"),
        Index("ix_observations_market_selection_observed", "market_id", "selection", "observed_at"),
        Index("ix_observations_environment_observed", "data_environment", "observed_at"),
        Index("ix_observations_source_ingested", "source", "ingested_at"),
    )


class DemoTradeRow(TimestampMixin, Base):
    __tablename__ = "demo_trades"

    demo_trade_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    identity_key: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    # Stable identity for an automated paper strategy. Nullable for explicit/legacy demo
    # trades; the partial unique index still makes automated retries idempotent.
    paper_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    opportunity_id: Mapped[str] = mapped_column(
        ForeignKey("opportunities.opportunity_id"), index=True
    )
    event_id: Mapped[str] = mapped_column(ForeignKey("events.event_id"), index=True)
    market_id: Mapped[str] = mapped_column(ForeignKey("markets.market_id"), index=True)
    selection: Mapped[str] = mapped_column(String(16))
    strategy_id: Mapped[str] = mapped_column(String(64))
    strategy_version: Mapped[str] = mapped_column(String(64), default="unversioned")
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    opened_at: Mapped[datetime] = mapped_column(UtcDateTime, index=True)
    closed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    stake: Mapped[Decimal] = mapped_column(DecimalText)
    quantity: Mapped[Decimal] = mapped_column(DecimalText)
    entry_price: Mapped[Decimal] = mapped_column(DecimalText)
    entry_fair_probability: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    entry_probability_edge: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    entry_expected_return: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    entry_fee_per_contract: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    entry_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    entry_observed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    entry_quote_age_seconds: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    entry_available_liquidity: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    entry_fees_total: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    execution_assumption: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # v1.2: Pinnacle main vs alternate reference line, and the observation the entry used.
    entry_line_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    entry_observation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Post-hoc data-quality flag, e.g. "withdrawn_reference_line"; null when none applies.
    # It never changes the trade's own fields or its P&L.
    entry_audit: Mapped[str | None] = mapped_column(String(48), nullable=True)
    settlement_price: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    payout: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    gross_pnl: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    net_pnl: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    return_fraction: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    settlement_status: Mapped[str] = mapped_column(String(16), default="pending")
    settlement_source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    settlement_observed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    settlement_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True)
    data_environment: Mapped[str] = mapped_column(String(16), default="live", index=True)
    # Best-venue paper strategy (ssd-paper-ev-best). NULL on every earlier trade (Kalshi).
    venue: Mapped[str | None] = mapped_column(String(16), nullable=True)
    fee_basis: Mapped[str | None] = mapped_column(String(48), nullable=True)
    venue_ref: Mapped[dict[str, Any] | None] = mapped_column(JSONText, nullable=True)
    entry_alternatives: Mapped[list | None] = mapped_column(JSONText, nullable=True)


class PaperOrderRow(TimestampMixin, Base):
    """A simulated resting (maker) order of a paper strategy; see ``nfr.paper_maker``.

    Never sent to a venue. Lifecycle: ``resting`` -> ``filled`` (a ``DemoTradeRow`` is
    opened at the order's price) | ``cancelled`` (no longer profitable) | ``expired`` (the
    event started). The ``fill_*`` and ``max_unconfirmed_seconds`` columns record evidence
    that the frozen fill rule does not use, so stricter rules can be evaluated later.
    """

    __tablename__ = "paper_orders"

    order_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # One order per strategy, ticker and contract side for the strategy's life (maker-sim-v0).
    order_key: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    strategy_id: Mapped[str] = mapped_column(String(64), index=True)
    strategy_version: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), index=True)
    venue_ticker: Mapped[str] = mapped_column(String(96), index=True)
    contract_side: Mapped[str] = mapped_column(String(8))  # "yes" or "no"
    selection: Mapped[str] = mapped_column(String(16))
    market_id: Mapped[str] = mapped_column(ForeignKey("markets.market_id"), index=True)
    event_id: Mapped[str] = mapped_column(ForeignKey("events.event_id"), index=True)
    scheduled_start: Mapped[datetime] = mapped_column(UtcDateTime)
    line_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    price: Mapped[Decimal] = mapped_column(DecimalText)
    quantity: Mapped[Decimal] = mapped_column(DecimalText)
    fee_per_contract: Mapped[Decimal] = mapped_column(DecimalText)
    fee_multiplier: Mapped[Decimal] = mapped_column(DecimalText)
    placed_at: Mapped[datetime] = mapped_column(UtcDateTime)
    placed_observation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    placed_ask: Mapped[Decimal] = mapped_column(DecimalText)
    placed_fair_probability: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    placed_robust_fair: Mapped[Decimal] = mapped_column(DecimalText)
    placed_expected_profit: Mapped[Decimal] = mapped_column(DecimalText)
    # Latest valid reference for this side and its expected profit at the order's price.
    last_confirmed_at: Mapped[datetime] = mapped_column(UtcDateTime)
    last_confirmed_observation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_fair_probability: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    last_robust_fair: Mapped[Decimal] = mapped_column(DecimalText)
    max_unconfirmed_seconds: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(0))
    # Venue state at the last snapshot of this ticker: the fill rule's baseline.
    baseline_at: Mapped[datetime] = mapped_column(UtcDateTime)
    baseline_volume: Mapped[Decimal] = mapped_column(DecimalText)
    closed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    close_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    fill_evidence: Mapped[str | None] = mapped_column(String(32), nullable=True)
    fill_volume_delta: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    fill_last_price: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    fill_ask: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    fill_ask_size: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    demo_trade_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    data_environment: Mapped[str] = mapped_column(String(16), index=True)


class LiveOrderRow(TimestampMixin, Base):
    """A real-money Kalshi order mirrored from one paper signal (``nfr.live.executor``).

    One row per paper trade (``demo_trade_id`` is unique), written *before* the order is sent,
    so a crash or retry can never send the same signal twice. Lifecycle of ``status``:
    ``pending_submit`` -> ``filled`` | ``partial`` | ``no_fill`` | ``rejected`` | ``error``
    | ``unknown`` (sent, outcome not confirmed: the executor disarms and the owner reviews).
    ``position_status``: ``none`` (nothing held) | ``open`` | ``settled`` | ``unresolved``.
    Money fields are dollars; counts are contracts.
    """

    __tablename__ = "live_orders"

    live_order_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    client_order_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    demo_trade_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    strategy_id: Mapped[str] = mapped_column(String(64))
    strategy_version: Mapped[str] = mapped_column(String(64))
    venue_ticker: Mapped[str] = mapped_column(String(96), index=True)
    game_key: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    event_id: Mapped[str] = mapped_column(String(64), index=True)
    market_id: Mapped[str] = mapped_column(String(64), index=True)
    selection: Mapped[str] = mapped_column(String(16))
    contract_side: Mapped[str] = mapped_column(String(8))  # "yes" | "no": what we buy
    book_side: Mapped[str] = mapped_column(String(8))  # "bid" | "ask" on the YES leg
    order_price: Mapped[Decimal] = mapped_column(DecimalText)  # YES price sent to the venue
    contract_price: Mapped[Decimal] = mapped_column(DecimalText)  # limit for our contract
    requested_count: Mapped[Decimal] = mapped_column(DecimalText)
    max_cost: Mapped[Decimal] = mapped_column(DecimalText)  # requested_count * contract_price
    expected_profit_per_contract: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    scheduled_start: Mapped[datetime] = mapped_column(UtcDateTime)
    signal_opened_at: Mapped[datetime] = mapped_column(UtcDateTime)
    signal_age_seconds: Mapped[Decimal] = mapped_column(DecimalText)
    status: Mapped[str] = mapped_column(String(16), index=True)
    venue_order_id: Mapped[str | None] = mapped_column(String(96), nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(UtcDateTime, index=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    filled_count: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(0))
    fill_cost: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(0))
    fees: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(0))
    # False until the fills endpoint confirmed cost, fees and outcome side; until then the
    # cost is the conservative upper bound filled_count * contract_price.
    fills_reconciled: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    venue_response: Mapped[dict[str, Any] | None] = mapped_column(JSONText, nullable=True)
    position_status: Mapped[str] = mapped_column(String(16), default="none", index=True)
    market_result: Mapped[str | None] = mapped_column(String(16), nullable=True)
    payout: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    net_pnl: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    settled_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True, index=True)
    # Multi-venue live trading (docs/LIVE_MULTI_VENUE.md; additive). NULL = Kalshi, as every
    # order before it. ``venue_outcome_id``: Novig outcomeId / ProphetX strike_id.
    venue: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    venue_outcome_id: Mapped[str | None] = mapped_column(String(96), nullable=True)


class LiveStateRow(Base):
    """Small keyed state shared by the API and the executor: ``control`` and ``heartbeat``."""

    __tablename__ = "live_state"

    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSONText, default=dict)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now, onupdate=utc_now)


class LiveControlEventRow(Base):
    """Append-only audit log of every arm, disarm and automatic disarm."""

    __tablename__ = "live_control_events"

    event_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now, index=True)
    action: Mapped[str] = mapped_column(String(24))  # arm | disarm | auto_disarm
    actor: Mapped[str] = mapped_column(String(64))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class ReferenceLadderRow(Base):
    """Pinnacle's latest pre-start ladder of one game's spread or total (``nfr.trade_close``).

    One row per event and market type, overwritten by each runner cycle that reads the league
    while the event starts within ``nfr.trade_close.LADDER_WINDOW``; never written after the
    start, so after it the row is the closing ladder. ``lines`` maps each strike (home-anchored
    point, or the total) to its line source, validity and the HOME / OVER probability under
    each de-vig method. ``game_total`` is the game's main total at the same read (it scales the
    points-to-probability conversion). Paper evidence only: nothing trades on it.
    """

    __tablename__ = "reference_ladders"

    ladder_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_id: Mapped[str] = mapped_column(ForeignKey("events.event_id"), index=True)
    market_type: Mapped[str] = mapped_column(String(24))
    observed_at: Mapped[datetime] = mapped_column(UtcDateTime)
    main_strike: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    game_total: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    lines: Mapped[dict[str, Any]] = mapped_column(JSONText, default=dict)
    data_environment: Mapped[str] = mapped_column(String(16), default="live", index=True)


class TradeCloseRow(Base):
    """The close of one paper trade (``nfr.trade_close``): written once, after its start.

    Kept beside the trade rather than on it, so a trade's own fields never change. ``method``:
    ``exact`` (Pinnacle quoted the trade's own line at the close), ``converted`` (the line was
    off Pinnacle's main line and unquoted, so its probability is converted from the closing
    main line, ``conversion_version``) or ``none`` (``reason`` says why). ``line_move`` is the
    move of Pinnacle's main line from entry to close in points, positive when it moved toward
    the trade's side.
    """

    __tablename__ = "trade_closes"

    demo_trade_id: Mapped[str] = mapped_column(
        ForeignKey("demo_trades.demo_trade_id"), primary_key=True
    )
    methodology_version: Mapped[str] = mapped_column(String(32))
    method: Mapped[str] = mapped_column(String(16), index=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    scored_at: Mapped[datetime] = mapped_column(UtcDateTime)
    close_observed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    close_fair_probability: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    close_fair_proportional: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    entry_fair_probability: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    net_clv: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    conversion_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    conversion_points: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    entry_main_line: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    close_main_line: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    line_move: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    source: Mapped[str] = mapped_column(String(24), default="runner")
