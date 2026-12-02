"""Input records for the durable store. Frozen pydantic models; see the spec."""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field, field_validator

from nfr.domain import Model

Environment = Literal["live", "synthetic"]
OpportunityStatus = Literal["active", "expired", "event_started", "settled", "invalidated"]
TradeStatus = Literal["open", "won", "lost", "push", "void", "closed"]


class EventRecord(Model):
    sport: str
    league: str
    home_participant: str
    away_participant: str
    scheduled_start: datetime
    display_name: str = ""
    state: str = "scheduled"
    result: str | None = None
    provider_refs: dict = Field(default_factory=dict)
    data_environment: Environment = "live"

    @field_validator("scheduled_start")
    @classmethod
    def aware(cls, value):
        if value.tzinfo is None:
            raise ValueError("scheduled_start must be timezone-aware")
        return value


class MarketRecord(Model):
    event_id: str
    market_type: str
    period: str = "FULL_GAME"
    strike: str | None = None
    is_live: bool = False
    venue: str = "kalshi"
    venue_ticker: str | None = None
    venue_event_ticker: str | None = None
    yes_side: str | None = None
    # Three-way result contracts only: the outcome this contract's YES pays on.
    outcome: str | None = None
    data_environment: Environment = "live"


class OpportunityRecord(Model):
    event_id: str
    market_id: str
    selection: str
    model_id: str
    model_version: str
    first_detected_at: datetime
    last_detected_at: datetime
    last_qualifying_at: datetime | None = None
    current_status: OpportunityStatus = "active"
    data_environment: Environment = "live"


class ObservationRecord(Model):
    market_id: str
    selection: str
    opportunity_id: str | None = None
    observed_at: datetime
    ingested_at: datetime
    source: str
    market_price: Decimal
    market_implied_probability: Decimal
    market_odds_decimal: Decimal | None = None
    fair_price: Decimal | None = None
    fair_probability: Decimal | None = None
    probability_edge: Decimal | None = None
    expected_return: Decimal | None = None
    raw_edge: Decimal | None = None
    net_edge: Decimal | None = None
    fee_per_contract: Decimal | None = None
    allowances: dict = Field(default_factory=dict)
    available_liquidity: Decimal | None = None
    evaluated_quantity: Decimal | None = None
    decision: str | None = None
    research_decision: str | None = None
    settlement_basis: str | None = None
    quote_age_seconds: Decimal | None = None
    book_state: str | None = None
    source_market_id: str | None = None
    raw_record_id: str | None = None
    data_environment: Environment = "live"

    @field_validator("observed_at", "ingested_at")
    @classmethod
    def aware(cls, value):
        if value.tzinfo is None:
            raise ValueError("timestamps must be timezone-aware")
        return value


class DemoTradeRecord(Model):
    opportunity_id: str
    event_id: str
    market_id: str
    selection: str
    strategy_id: str
    strategy_version: str = "unversioned"
    status: TradeStatus = "open"
    opened_at: datetime
    closed_at: datetime | None = None
    stake: Decimal
    quantity: Decimal
    entry_price: Decimal
    entry_fair_probability: Decimal | None = None
    entry_probability_edge: Decimal | None = None
    entry_expected_return: Decimal | None = None
    entry_fee_per_contract: Decimal | None = None
    paper_key: str | None = None
    entry_source: str | None = None
    entry_observed_at: datetime | None = None
    entry_quote_age_seconds: Decimal | None = None
    entry_available_liquidity: Decimal | None = None
    entry_fees_total: Decimal | None = None
    execution_assumption: str | None = None
    entry_line_source: str | None = None
    entry_observation_id: str | None = None
    entry_audit: str | None = None
    venue: str | None = None
    fee_basis: str | None = None
    venue_ref: dict | None = None
    entry_alternatives: list | None = None
    settlement_status: Literal["pending", "resolved", "unresolved"] = "pending"
    data_environment: Environment = "live"

    @field_validator("opened_at")
    @classmethod
    def aware(cls, value):
        if value.tzinfo is None:
            raise ValueError("opened_at must be timezone-aware")
        return value


class TradeSettlement(Model):
    result: TradeStatus
    settlement_price: Decimal | None = None
    payout: Decimal
    gross_pnl: Decimal
    net_pnl: Decimal
    return_fraction: Decimal
    closed_at: datetime
    settlement_status: Literal["pending", "resolved", "unresolved"] = "resolved"
    settlement_source: str | None = None
    settlement_observed_at: datetime | None = None
    settlement_note: str | None = None


class OpportunityFilters(Model):
    status: list[str] = Field(default_factory=list)
    sport: str | None = None
    league: str | None = None
    market_type: str | None = None
    is_live: bool | None = None
    min_expected_value: Decimal | None = None
    detected_after: datetime | None = None
    detected_before: datetime | None = None
    environment: Environment | Literal["all"] = "live"
    # Paper-only venues (nfr.venues.filters): Kalshi unless asked.
    venue: str = "kalshi"


class TradeFilters(Model):
    status: list[str] = Field(default_factory=list)
    sport: str | None = None
    event_id: str | None = None
    opened_after: datetime | None = None
    opened_before: datetime | None = None
    strategy_id: str | None = None
    environment: Environment | Literal["all"] = "live"
    venue: str | None = None
