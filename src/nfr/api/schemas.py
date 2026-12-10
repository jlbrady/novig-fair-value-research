"""Public DTOs. Storage rows never cross this boundary.

Units are the research system's, unchanged (``docs/PERSISTENCE_AND_API_SPEC.md`` section 4):
probabilities and edges are normalised decimals in ``[0, 1]``, contract prices are dollar
prices in ``(0, 1)``, money is a JSON number with at most eight decimal places, and every
timestamp is timezone-aware UTC rendered as ISO-8601 with ``Z``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer


def _iso_z(value: datetime) -> str:
    moment = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _number(value: Decimal | None) -> float | None:
    if value is None:
        return None
    quantised = Decimal(value).quantize(Decimal("0.00000001"))
    return float(quantised)


Timestamp = Annotated[datetime, PlainSerializer(_iso_z, return_type=str, when_used="json")]
Number = Annotated[Decimal, PlainSerializer(_number, return_type=float, when_used="json")]
OptionalNumber = Annotated[
    Decimal | None, PlainSerializer(_number, return_type=float | None, when_used="json")
]


class DTO(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)


Environment = Literal["live", "synthetic", "mixed", "none"]
MarketType = Literal["MONEY", "SPREAD", "TOTAL"]
OpportunityStatus = Literal["active", "expired", "event_started", "settled", "invalidated"]
TradeStatus = Literal["open", "won", "lost", "push", "void", "closed"]
Selection = Literal[
    "HOME",
    "AWAY",
    "OVER",
    "UNDER",
    "YES",
    "NO",
    # Soccer result contracts (nfr.three_way): YES on the draw, and NO on each outcome.
    "DRAW",
    "NOT_HOME",
    "NOT_AWAY",
    "NOT_DRAW",
]


class EventSummary(DTO):
    event_id: str
    sport: str
    league: str
    home_participant: str
    away_participant: str
    display_name: str
    scheduled_start: Timestamp
    state: str
    result: str | None = None


class MarketSummary(DTO):
    market_id: str
    market_type: MarketType
    period: str
    strike: str | None = None
    is_live: bool
    venue: str
    venue_ticker: str | None = None
    yes_side: str | None = None


class ObservationDTO(DTO):
    observation_id: str
    opportunity_id: str | None = None
    market_id: str
    selection: Selection
    observed_at: Timestamp
    ingested_at: Timestamp
    source: str
    market_price: Number
    market_odds_decimal: OptionalNumber = None
    market_implied_probability: Number
    fair_price: OptionalNumber = None
    fair_probability: OptionalNumber = None
    probability_edge: OptionalNumber = None
    expected_return: OptionalNumber = None
    raw_edge: OptionalNumber = None
    net_edge: OptionalNumber = None
    fee_per_contract: OptionalNumber = None
    available_liquidity: OptionalNumber = None
    evaluated_quantity: OptionalNumber = None
    decision: Literal["NO_TRADE", "TRADE_CANDIDATE", "DIAGNOSTIC_ONLY"] | None = None
    research_decision: (
        Literal["NO_RESEARCH_CANDIDATE", "CONDITIONAL_RESEARCH_CANDIDATE", "NOT_ENABLED"] | None
    ) = None
    settlement_basis: str | None = None
    quote_age_seconds: OptionalNumber = None
    book_state: str | None = None
    allowances: dict
    data_environment: Environment


class ObservationListItem(ObservationDTO):
    """A census/rejection row enriched with the event and market it belongs to."""

    event: EventSummary
    market: MarketSummary


class ObservationListPage(DTO):
    items: list[ObservationListItem]
    total: int
    limit: int
    offset: int


class OpportunityDTO(DTO):
    opportunity_id: str
    status: OpportunityStatus
    selection: Selection
    model_id: str
    model_version: str
    first_detected_at: Timestamp
    last_detected_at: Timestamp
    last_qualifying_at: Timestamp | None = None
    data_environment: Environment
    event: EventSummary
    market: MarketSummary
    latest_observation: ObservationDTO | None = None
    observation_count: int = 0
    trade_count: int = 0
    best_probability_edge: OptionalNumber = None
    best_expected_return: OptionalNumber = None
    # R-3: timestamp of the strongest observation; the frontend shows "peak edge at ...".
    best_observed_at: Timestamp | None = None
    # R-4: short backend-authored explanation of the current lifecycle state.
    status_reason: str | None = None
    # R-7: display-ready label for the selection (participant name or Over/Under + strike).
    selection_label: str | None = None
    # Spread line from the selected side's point of view (AWAY = -strike); null otherwise.
    selection_line: OptionalNumber = None


class TradeDTO(DTO):
    demo_trade_id: str
    opportunity_id: str
    event_id: str
    market_id: str
    selection: Selection
    strategy_id: str
    strategy_version: str
    status: TradeStatus
    opened_at: Timestamp
    closed_at: Timestamp | None = None
    stake: Number
    quantity: Number
    entry_price: Number
    entry_fair_probability: OptionalNumber = None
    entry_probability_edge: OptionalNumber = None
    entry_expected_return: OptionalNumber = None
    entry_fee_per_contract: OptionalNumber = None
    entry_source: str | None = None
    entry_observed_at: Timestamp | None = None
    entry_quote_age_seconds: OptionalNumber = None
    entry_available_liquidity: OptionalNumber = None
    entry_fees_total: OptionalNumber = None
    execution_assumption: str | None = None
    # "main" or "alternate" Pinnacle reference line; null for trades before v1.2.
    entry_line_source: str | None = None
    entry_observation_id: str | None = None
    # Post-hoc data-quality flag ("withdrawn_reference_line"); null when the entry is clean.
    entry_audit: str | None = None
    settlement_price: OptionalNumber = None
    payout: OptionalNumber = None
    gross_pnl: OptionalNumber = None
    net_pnl: OptionalNumber = None
    return_fraction: OptionalNumber = None
    settlement_status: Literal["pending", "resolved", "unresolved"] = "pending"
    settlement_source: str | None = None
    settlement_observed_at: Timestamp | None = None
    settlement_note: str | None = None
    is_simulated: bool
    data_environment: Environment
    # One event shape for the whole contract: trades embed the same EventSummary as
    # opportunities (contract conformance found the previous twin type drifting).
    event: EventSummary | None = None
    market: MarketSummary | None = None
    # Display-ready selection, as on opportunities (spreads carry the side's signed line).
    selection_label: str | None = None
    selection_line: OptionalNumber = None
    # Best-venue paper strategy (ssd-paper-ev-best): the book traded, how its fee was priced,
    # the venue identifiers and the other books' candidates at entry. Null on earlier trades.
    venue: str | None = None
    fee_basis: str | None = None
    venue_ref: dict[str, Any] | None = None
    entry_alternatives: list[dict[str, Any]] | None = None


class OpportunityPage(DTO):
    items: list[OpportunityDTO]
    total: int
    limit: int
    offset: int


class ObservationPage(DTO):
    items: list[ObservationDTO]
    total: int
    limit: int
    offset: int


class TradePage(DTO):
    items: list[TradeDTO]
    total: int
    limit: int
    offset: int


class LeaguePerformanceDTO(DTO):
    sport: str
    league: str
    total_trades: int
    open_trades: int
    closed_trades: int
    wins: int
    losses: int
    pushes: int
    voids: int
    total_staked: Number
    realized_net_pnl: Number
    realized_return_fraction: Number


class LineSourcePerformanceDTO(DTO):
    line_source: str
    total_trades: int
    open_trades: int
    closed_trades: int
    wins: int
    losses: int
    pushes: int
    voids: int
    total_staked: Number
    realized_net_pnl: Number
    realized_return_fraction: Number


class EntryAuditPerformanceDTO(DTO):
    entry_audit: str
    total_trades: int
    open_trades: int
    closed_trades: int
    wins: int
    losses: int
    pushes: int
    voids: int
    total_staked: Number
    realized_net_pnl: Number
    realized_return_fraction: Number


class StrategyVersionPerformanceDTO(DTO):
    strategy_version: str
    total_trades: int
    open_trades: int
    closed_trades: int
    wins: int
    losses: int
    pushes: int
    voids: int
    total_staked: Number
    realized_net_pnl: Number
    realized_return_fraction: Number


class StrategyPerformanceDTO(DTO):
    strategy_id: str
    total_trades: int
    open_trades: int
    closed_trades: int
    wins: int
    losses: int
    pushes: int
    voids: int
    total_staked: Number
    realized_net_pnl: Number
    realized_return_fraction: Number


class PerformanceSummaryDTO(DTO):
    environment: str
    strategy_id: str | None = None
    total_trades: int
    open_trades: int
    closed_trades: int
    wins: int
    losses: int
    pushes: int
    voids: int
    total_staked: Number
    total_payout: Number
    realized_gross_pnl: Number
    realized_net_pnl: Number
    realized_return_fraction: Number
    average_entry_probability_edge: OptionalNumber = None
    average_entry_expected_return: OptionalNumber = None
    first_opened_at: str | None = None
    last_closed_at: str | None = None
    # R-6: the window the aggregates cover.
    since: str | None = None
    until: str | None = None
    breakdown_by_league: list[LeaguePerformanceDTO] = Field(default_factory=list)
    breakdown_by_line_source: list[LineSourcePerformanceDTO] = Field(default_factory=list)
    # "clean" vs flagged entries (see TradeDTO.entry_audit), so results can exclude bad data.
    breakdown_by_entry_audit: list[EntryAuditPerformanceDTO] = Field(default_factory=list)
    breakdown_by_strategy_version: list[StrategyVersionPerformanceDTO] = Field(default_factory=list)
    breakdown_by_strategy: list[StrategyPerformanceDTO] = Field(default_factory=list)
    # Estimates (quantity x entry expected profit per contract), never realized results.
    open_staked: Number = Decimal(0)
    open_expected_net_pnl: OptionalNumber = None
    settled_expected_net_pnl: OptionalNumber = None


class PerformancePointDTO(DTO):
    bucket_start: str
    bucket_end: str
    trades_closed: int
    realized_net_pnl: Number
    incremental_net_pnl: Number
    cumulative_realized_net_pnl: Number
    cumulative_return_fraction: Number


class MarketViewDTO(DTO):
    market: MarketSummary
    event: EventSummary
    observation_count: int
    latest_observation: ObservationDTO | None = None


class HealthDTO(DTO):
    status: Literal["ok", "degraded"]
    service: str
    version: str
    database: str
    opportunities: int
    observations: int
    trades: int
    # R-5: schema/version and ingest freshness so the UI can tell fixtures from live data.
    # Always present: "unknown" when the schema_migrations row cannot be read.
    schema_version: str = "unknown"
    data_environment: Environment = "live"
    last_ingest_at: dict[str, str] = {}
    # Freshness (bug hunt M8): "degraded" also when the newest ingest is older than
    # ``max_ingest_age_seconds`` or the runner is stale; the reasons say which.
    ingest_age_seconds: OptionalNumber = None
    max_ingest_age_seconds: int = 600
    runner_status: str | None = None
    runner_stale: bool = False
    degraded_reasons: list[str] = []


ClosingLineStatus = Literal["closed", "awaiting_close", "censored"]


class ClosingLineCohortDTO(DTO):
    """Aggregates for one cohort. Means are null until a candidate has closed."""

    candidates: int
    awaiting_close: int
    censored: int
    closed: int
    closed_events: int
    mean_net_clv_by_event: OptionalNumber = None
    standard_error_by_event: OptionalNumber = None
    mean_net_clv: OptionalNumber = None
    median_net_clv: OptionalNumber = None
    positive_share: OptionalNumber = None
    mean_entry_raw_edge: OptionalNumber = None
    mean_fair_move: OptionalNumber = None
    sample_sufficient: bool
    # clv-v2 secondary column: the same closed set scored on the proportional de-vig.
    mean_net_clv_by_event_proportional: OptionalNumber = None
    # Closes censored by the data-error screen (closing fair > 15c from the entry fair).
    close_outliers: int = 0
    # Unscored spread/total closes by which way the line moved ("against" / "for").
    unscored_line_moved: dict[str, int] = Field(default_factory=dict)


class ClosingLineItemDTO(DTO):
    opportunity_id: str
    event_id: str
    market_id: str
    event_name: str
    sport: str
    league: str
    market_type: str
    strike: OptionalNumber = None
    selection: str
    venue_ticker: str | None = None
    scheduled_start: str
    data_environment: str
    line_source: str
    status: ClosingLineStatus
    entry_observation_id: str
    entry_observed_at: str
    entry_ask: Number
    entry_fee_per_contract: Number
    entry_fair_probability: Number
    entry_raw_edge: Number
    entry_net_edge: OptionalNumber = None
    close_observation_id: str | None = None
    close_observed_at: str | None = None
    close_minutes_before_start: OptionalNumber = None
    close_fair_probability: OptionalNumber = None
    close_ask: OptionalNumber = None
    gross_clv: OptionalNumber = None
    net_clv: OptionalNumber = None
    fair_move: OptionalNumber = None
    venue_move: OptionalNumber = None
    entry_fair_probability_proportional: OptionalNumber = None
    net_clv_proportional: OptionalNumber = None


class PaperOrderDTO(DTO):
    order_id: str
    strategy_id: str
    strategy_version: str
    status: str
    venue_ticker: str
    contract_side: str
    selection: str
    event_id: str
    scheduled_start: Timestamp
    line_source: str | None = None
    price: Number
    quantity: Number
    fee_per_contract: Number
    placed_at: Timestamp
    placed_ask: Number
    placed_robust_fair: Number
    placed_expected_profit: Number
    last_confirmed_at: Timestamp
    last_robust_fair: Number
    max_unconfirmed_seconds: Number
    closed_at: Timestamp | None = None
    close_reason: str | None = None
    fill_evidence: str | None = None
    fill_volume_delta: OptionalNumber = None
    fill_last_price: OptionalNumber = None
    fill_ask: OptionalNumber = None
    fill_ask_size: OptionalNumber = None
    demo_trade_id: str | None = None


class PaperOrderReportDTO(DTO):
    """Simulated resting orders of the maker paper strategy. Never sent to a venue."""

    strategy_id: str
    strategy_version: str
    margin: Number
    counts_by_status: dict[str, int]
    # Filled / (filled + cancelled + expired): the realised fill rate of decided orders.
    fill_rate: OptionalNumber = None
    # False once the strategy is retired: it places nothing and checks no fills.
    active: bool = True
    retirement_reason: str | None = None
    # Resting orders cancelled by the retirement itself (excluded from fill_rate).
    retired_cancelled: int = 0
    items: list[PaperOrderDTO]


class TradeClosingLineItemDTO(DTO):
    demo_trade_id: str
    strategy_id: str
    strategy_version: str
    entry_audit: str
    line_source: str
    trade_status: str
    realized_net_pnl: OptionalNumber = None
    venue: str = "kalshi"
    entry_edge: str = "unknown"
    # Would each research strategy have kept this trade? kept, refused or unknown (re-cut).
    research_filters: dict[str, str] | None = None
    event_id: str
    event_name: str
    league: str
    market_type: str
    selection: str
    venue_ticker: str | None = None
    scheduled_start: str
    status: ClosingLineStatus
    entry_observed_at: str
    entry_ask: Number
    entry_fee_per_contract: Number
    entry_fair_probability: OptionalNumber = None
    entry_raw_edge: OptionalNumber = None
    close_observation_id: str | None = None
    close_observed_at: str | None = None
    close_minutes_before_start: OptionalNumber = None
    close_fair_probability: OptionalNumber = None
    close_ask: OptionalNumber = None
    gross_clv: OptionalNumber = None
    net_clv: OptionalNumber = None
    fair_move: OptionalNumber = None
    venue_move: OptionalNumber = None
    entry_fair_probability_proportional: OptionalNumber = None
    net_clv_proportional: OptionalNumber = None
    # clv-trades-v3 (nfr.trade_close): where the close came from and the line move.
    entry_lead_minutes: OptionalNumber = None
    entry_lead: str | None = None
    close_source: str | None = None
    close_method: str | None = None
    close_reason: str | None = None
    conversion_points: OptionalNumber = None
    conversion_version: str | None = None
    entry_main_line: OptionalNumber = None
    close_main_line: OptionalNumber = None
    line_move: OptionalNumber = None
    # Why a close was censored by the data-error screen (``implausible_close_move``).
    close_excluded: str | None = None
    # For an unscored spread/total close: which way Pinnacle's line moved ("against"/"for").
    unscored_line_moved: str | None = None


class ResearchReplayStrategyDTO(DTO):
    """One strategy replayed over the saved scans. Money values are per contract, dollars."""

    trades: int
    closed: int
    censored: int
    awaiting_close: int
    closed_events: int
    mean_net_clv_by_event: OptionalNumber = None
    standard_error_by_event: OptionalNumber = None
    median_net_clv: OptionalNumber = None
    positive_share: OptionalNumber = None
    mean_fair_move: OptionalNumber = None
    mean_net_clv_by_event_proportional: OptionalNumber = None
    # Sensitivity: unscorable closes included at their bound (conversion range edge).
    mean_net_clv_by_event_with_bounds: OptionalNumber = None
    censored_line_moved: dict[str, int] = Field(default_factory=dict)
    mean_entry_price: OptionalNumber = None
    sample_sufficient: bool = False
    # Replayed entries left out, by reason (integrity flags, implausible close moves).
    excluded: dict[str, int] = Field(default_factory=dict)
    blocked_by_open_cap: int = 0
    close_sources: dict[str, int] = Field(default_factory=dict)


class ResearchReplayDTO(DTO):
    """Every best-venue paper strategy replayed scan by scan over the saved scan rows
    (``research/replay_research_strategies.py``). Simulated from saved data, not trades."""

    methodology_version: str | None = None
    generated_at: str | None = None
    scored_before: str | None = None
    coverage: dict[str, Any] = Field(default_factory=dict)
    rules: dict[str, Any] = Field(default_factory=dict)
    # How closely the replayed ssd-paper-ev-best matches the entries it really made.
    check_against_live_best: dict[str, Any] | None = None
    by_strategy: dict[str, ResearchReplayStrategyDTO] = Field(default_factory=dict)


class ResearchExplorerDTO(DTO):
    """Every scored bet of every strategy as compact rows (``nfr.services.research_explorer``):
    own paper bets and the replayed backfill, never mixed, for re-cutting the reports by league,
    market type, book and price on the website. ``columns`` names each row's fields."""

    methodology_version: str
    clv_methodology_version: str
    generated_at: str
    environment: str
    replay_generated_at: str | None = None
    replay_coverage: dict[str, Any] = Field(default_factory=dict)
    min_events_for_evidence: int
    columns: list[str]
    events: int
    rows: list[list[str | int | float | None]]
    # Per strategy and source: closed, awaiting_close, censored and excluded bet counts.
    counts: dict[str, dict[str, dict[str, int]]] = Field(default_factory=dict)


class TradeClosingLineReportDTO(DTO):
    """Closing-line value of the paper trades themselves (``clv-trades-v3``: robust fair).

    Scores each simulated fill against Pinnacle's close of its own line (``close_source``:
    exact, venue observation, or converted from the closing ladder). Evidence about the
    entries; not realised profit.
    """

    methodology_version: str
    fair_basis: str = "robust"
    generated_at: str
    environment: str
    close_window_minutes: int
    min_events_for_evidence: int
    entry_rule: str
    close_rule: str
    summary: ClosingLineCohortDTO
    clean_summary: ClosingLineCohortDTO
    by_strategy: dict[str, ClosingLineCohortDTO]
    by_strategy_version: dict[str, ClosingLineCohortDTO]
    by_entry_audit: dict[str, ClosingLineCohortDTO]
    by_line_source: dict[str, ClosingLineCohortDTO]
    by_close_source: dict[str, ClosingLineCohortDTO] = Field(default_factory=dict)
    by_entry_lead: dict[str, ClosingLineCohortDTO] = Field(default_factory=dict)
    by_venue: dict[str, ClosingLineCohortDTO] = Field(default_factory=dict)
    by_entry_edge: dict[str, ClosingLineCohortDTO] = Field(default_factory=dict)
    # Flagged (invalid) trades in the same scope: counted in no other figure.
    flagged_summary: ClosingLineCohortDTO | None = None
    # The research paper strategies' own trades (hidden from every other view).
    by_research_strategy: dict[str, ClosingLineCohortDTO] = Field(default_factory=dict)
    # Past valid entries re-cut by each research check; "baseline" = all checkable ones.
    by_research_filter: dict[str, ClosingLineCohortDTO] = Field(default_factory=dict)
    # The research strategies replayed over the saved scans (daily); null before its first run.
    research_replay: ResearchReplayDTO | None = None
    items: list[TradeClosingLineItemDTO]


class ClosingLineReportDTO(DTO):
    """Closing-line value of fee-clearing candidates (methodology ``clv-v2``: robust fair).

    Evidence about whether apparent edges are real, computed from stored observations
    only. It is not a trade record and not realised profit.
    """

    methodology_version: str
    fair_basis: str = "robust"
    generated_at: str
    environment: str
    lookback_days: int
    close_window_minutes: int
    min_events_for_evidence: int
    entry_rule: str
    close_rule: str
    summary: ClosingLineCohortDTO
    by_league: dict[str, ClosingLineCohortDTO]
    by_family: dict[str, ClosingLineCohortDTO]
    by_line_source: dict[str, ClosingLineCohortDTO]
    items: list[ClosingLineItemDTO]
