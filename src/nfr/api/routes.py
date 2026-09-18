"""Read-only API v1 routes (see the spec's section 6 for the frozen surface)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from nfr.api.schemas import (
    EventSummary,
    HealthDTO,
    MarketSummary,
    MarketViewDTO,
    ObservationDTO,
    ObservationPage,
    OpportunityDTO,
    OpportunityPage,
    PerformancePointDTO,
    PerformanceSummaryDTO,
    TradeDTO,
    TradePage,
)
from nfr.persistence import db
from nfr.persistence.models import (
    DemoTradeRow,
    EventRow,
    MarketRow,
    ObservationRow,
    OpportunityRow,
)
from nfr.persistence.records import OpportunityFilters, TradeFilters
from nfr.persistence.repositories import (
    ObservationRepository,
    OpportunityRepository,
    TradeRepository,
)
from nfr.services import performance

router = APIRouter()
API_VERSION = "1.0.0"
SERVICE_NAME = "nfr-fair-value-research"
MAX_LIMIT = 200


def session_dependency():
    with db.session_scope() as session:
        yield session


SessionDep = Annotated[Session, Depends(session_dependency)]
Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]
Offset = Annotated[int, Query(ge=0)]


def _environment(value: str) -> str:
    if value not in {"live", "synthetic", "all"}:
        raise HTTPException(status_code=422, detail="environment must be live, synthetic or all")
    return value


def _decimal(value: str | None, field: str) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(value)
    except (InvalidOperation, ValueError) as error:
        raise HTTPException(status_code=422, detail=f"{field} must be a decimal") from error


def _market_dto(market: MarketRow) -> MarketSummary:
    return MarketSummary(
        market_id=market.market_id,
        market_type=market.market_type,
        period=market.period,
        strike=market.strike,
        is_live=market.is_live,
        venue=market.venue,
        venue_ticker=market.venue_ticker,
        yes_side=market.yes_side,
    )


def _event_dto(event: EventRow) -> EventSummary:
    return EventSummary(
        event_id=event.event_id,
        sport=event.sport,
        league=event.league,
        home_participant=event.home_participant,
        away_participant=event.away_participant,
        display_name=event.display_name,
        scheduled_start=event.scheduled_start,
        state=event.state,
        result=event.result,
    )


def _opportunity_dto(
    opportunity: OpportunityRow,
    observation: ObservationRow | None,
    metrics: dict,
    event: EventRow,
    market: MarketRow,
) -> OpportunityDTO:
    return OpportunityDTO(
        opportunity_id=opportunity.opportunity_id,
        status=opportunity.current_status,
        selection=opportunity.selection,
        model_id=opportunity.model_id,
        model_version=opportunity.model_version,
        first_detected_at=opportunity.first_detected_at,
        last_detected_at=opportunity.last_detected_at,
        last_qualifying_at=opportunity.last_qualifying_at,
        data_environment=opportunity.data_environment,
        event=_event_dto(event),
        market=_market_dto(market),
        latest_observation=ObservationDTO.model_validate(observation) if observation else None,
        observation_count=metrics.get("observation_count", 0),
        trade_count=metrics.get("trade_count", 0),
        best_probability_edge=metrics.get("best_probability_edge"),
        best_expected_return=metrics.get("best_expected_return"),
    )


@router.get("/health", response_model=HealthDTO)
def health(session: SessionDep) -> HealthDTO:
    try:
        session.execute(select(func.count()).select_from(OpportunityRow))
        database = "ok"
    except SQLAlchemyError:  # pragma: no cover - only on a broken database
        database = "unavailable"
    counts = {
        "opportunities": session.scalar(select(func.count()).select_from(OpportunityRow)) or 0,
        "observations": session.scalar(select(func.count()).select_from(ObservationRow)) or 0,
        "trades": session.scalar(select(func.count()).select_from(DemoTradeRow)) or 0,
    }
    return HealthDTO(
        status="ok" if database == "ok" else "degraded",
        service=SERVICE_NAME,
        version=API_VERSION,
        database=database,
        **counts,
    )


@router.get("/opportunities", response_model=OpportunityPage)
def list_opportunities(
    session: SessionDep,
    status: Annotated[list[str] | None, Query()] = None,
    sport: str | None = None,
    league: str | None = None,
    market_type: str | None = None,
    is_live: bool | None = None,
    min_expected_value: str | None = None,
    detected_after: datetime | None = None,
    detected_before: datetime | None = None,
    environment: str = "live",
    limit: Limit = 50,
    offset: Offset = 0,
) -> OpportunityPage:
    filters = OpportunityFilters(
        status=status or [],
        sport=sport,
        league=league,
        market_type=market_type,
        is_live=is_live,
        min_expected_value=_decimal(min_expected_value, "min_expected_value"),
        detected_after=detected_after,
        detected_before=detected_before,
        environment=_environment(environment),
    )
    repository = OpportunityRepository(session)
    pairs, total = repository.list(filters, limit, offset)
    metrics = repository.metrics([opportunity.opportunity_id for opportunity, _ in pairs])
    items = []
    for opportunity, observation in pairs:
        event = session.get(EventRow, opportunity.event_id)
        market = session.get(MarketRow, opportunity.market_id)
        if event is None or market is None:  # pragma: no cover - FK integrity guarantees this
            continue
        items.append(
            _opportunity_dto(
                opportunity,
                observation,
                metrics.get(opportunity.opportunity_id, {}),
                event,
                market,
            )
        )
    return OpportunityPage(items=items, total=total, limit=limit, offset=offset)


@router.get("/opportunities/{opportunity_id}", response_model=OpportunityDTO)
def get_opportunity(
    opportunity_id: str,
    session: SessionDep,
    observation_limit: Limit = 50,
    observation_offset: Offset = 0,
) -> OpportunityDTO:
    repository = OpportunityRepository(session)
    opportunity = repository.get(opportunity_id)
    if opportunity is None:
        raise HTTPException(status_code=404, detail="opportunity not found")
    event = session.get(EventRow, opportunity.event_id)
    market = session.get(MarketRow, opportunity.market_id)
    if event is None or market is None:  # pragma: no cover
        raise HTTPException(status_code=500, detail="opportunity is missing its event or market")
    metrics = repository.metrics([opportunity.opportunity_id]).get(opportunity.opportunity_id, {})
    latest = ObservationRepository(session).latest(opportunity.opportunity_id)
    return _opportunity_dto(opportunity, latest, metrics, event, market)


@router.get("/opportunities/{opportunity_id}/observations", response_model=ObservationPage)
def list_observations(
    opportunity_id: str,
    session: SessionDep,
    limit: Limit = 50,
    offset: Offset = 0,
) -> ObservationPage:
    if OpportunityRepository(session).get(opportunity_id) is None:
        raise HTTPException(status_code=404, detail="opportunity not found")
    rows, total = ObservationRepository(session).list_for_opportunity(opportunity_id, limit, offset)
    return ObservationPage(
        items=[ObservationDTO.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/markets/{market_id}", response_model=MarketViewDTO)
def get_market(
    market_id: str,
    session: SessionDep,
    limit: Limit = 20,
    offset: Offset = 0,
) -> MarketViewDTO:
    market = session.get(MarketRow, market_id)
    if market is None:
        raise HTTPException(status_code=404, detail="market not found")
    event = session.get(EventRow, market.event_id)
    if event is None:  # pragma: no cover
        raise HTTPException(status_code=500, detail="market is missing its event")
    observation_repository = ObservationRepository(session)
    rows, total = observation_repository.list_for_market(market_id, None, limit, offset)
    return MarketViewDTO(
        market=_market_dto(market),
        event=_event_dto(event),
        observation_count=total,
        latest_observation=ObservationDTO.model_validate(rows[0]) if rows else None,
    )


@router.get("/markets/{market_id}/observations", response_model=ObservationPage)
def list_market_observations(
    market_id: str,
    session: SessionDep,
    selection: str | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> ObservationPage:
    """Census view: every observation for a market, including rows with no opportunity."""
    if session.get(MarketRow, market_id) is None:
        raise HTTPException(status_code=404, detail="market not found")
    rows, total = ObservationRepository(session).list_for_market(
        market_id, selection, limit, offset
    )
    return ObservationPage(
        items=[ObservationDTO.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/trades", response_model=TradePage)
def list_trades(
    session: SessionDep,
    status: Annotated[list[str] | None, Query()] = None,
    sport: str | None = None,
    event_id: str | None = None,
    opened_after: datetime | None = None,
    opened_before: datetime | None = None,
    strategy_id: str | None = None,
    environment: str = "live",
    limit: Limit = 50,
    offset: Offset = 0,
) -> TradePage:
    filters = TradeFilters(
        status=status or [],
        sport=sport,
        event_id=event_id,
        opened_after=opened_after,
        opened_before=opened_before,
        strategy_id=strategy_id,
        environment=_environment(environment),
    )
    rows, total = TradeRepository(session).list(filters, limit, offset)
    items = []
    for row in rows:
        dto = TradeDTO.model_validate(row)
        event = session.get(EventRow, row.event_id)
        market = session.get(MarketRow, row.market_id)
        items.append(
            dto.model_copy(
                update={
                    "event": _trade_event(event) if event else None,
                    "market": _market_dto(market) if market else None,
                }
            )
        )
    return TradePage(items=items, total=total, limit=limit, offset=offset)


def _trade_event(event: EventRow):
    from nfr.api.schemas import DemoEventSummary

    return DemoEventSummary(
        event_id=event.event_id,
        sport=event.sport,
        league=event.league,
        home_participant=event.home_participant,
        away_participant=event.away_participant,
        scheduled_start=event.scheduled_start,
        state=event.state,
    )


@router.get("/trades/{demo_trade_id}", response_model=TradeDTO)
def get_trade(demo_trade_id: str, session: SessionDep) -> TradeDTO:
    row = TradeRepository(session).get(demo_trade_id)
    if row is None:
        raise HTTPException(status_code=404, detail="demo trade not found")
    dto = TradeDTO.model_validate(row)
    event = session.get(EventRow, row.event_id)
    market = session.get(MarketRow, row.market_id)
    return dto.model_copy(
        update={
            "event": _trade_event(event) if event else None,
            "market": _market_dto(market) if market else None,
        }
    )


@router.get("/performance/summary", response_model=PerformanceSummaryDTO)
def performance_summary(
    session: SessionDep,
    strategy_id: str | None = None,
    environment: str = "live",
) -> PerformanceSummaryDTO:
    return PerformanceSummaryDTO.model_validate(
        performance.summary(
            strategy_id=strategy_id, environment=_environment(environment), session=session
        )
    )


@router.get("/performance/series", response_model=list[PerformancePointDTO])
def performance_series(
    session: SessionDep,
    strategy_id: str | None = None,
    environment: str = "live",
    since: datetime | None = None,
    bucket: str = "day",
) -> list[PerformancePointDTO]:
    if bucket not in {"day", "hour"}:
        raise HTTPException(status_code=422, detail="bucket must be day or hour")
    return [
        PerformancePointDTO.model_validate(point)
        for point in performance.series(
            strategy_id=strategy_id,
            environment=_environment(environment),
            since=since,
            bucket=bucket,
            session=session,
        )
    ]
