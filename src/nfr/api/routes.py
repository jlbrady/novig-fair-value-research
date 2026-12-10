"""Read-only API v1 routes (see the spec's section 6 for the frozen surface)."""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import OrderedDict
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from nfr.api.monitoring import MonitoringDTO, monitoring_state
from nfr.api.schemas import (
    ClosingLineReportDTO,
    EventSummary,
    HealthDTO,
    MarketSummary,
    MarketViewDTO,
    ObservationDTO,
    ObservationListItem,
    ObservationListPage,
    ObservationPage,
    OpportunityDTO,
    OpportunityPage,
    PaperOrderDTO,
    PaperOrderReportDTO,
    PerformancePointDTO,
    PerformanceSummaryDTO,
    ResearchExplorerDTO,
    Selection,
    TradeClosingLineReportDTO,
    TradeDTO,
    TradePage,
)
from nfr.api.system import (
    SystemHealthDTO,
    infra_degraded_reasons,
    process_state,
    system_health,
)
from nfr.config import Settings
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
from nfr.services import closing_line, performance, research_explorer

logger = logging.getLogger(__name__)
router = APIRouter()
API_VERSION = "1.0.0"
SERVICE_NAME = "nfr-fair-value-research"
MAX_LIMIT = 200


def session_dependency():
    with db.session_scope(read_only=True) as session:
        yield session


SessionDep = Annotated[Session, Depends(session_dependency)]
Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]
Offset = Annotated[int, Query(ge=0)]


def _environment(value: str) -> str:
    if value not in {"live", "synthetic", "all"}:
        raise HTTPException(status_code=422, detail="environment must be live, synthetic or all")
    return value


def _status_filter(values: list[str] | None) -> list[str]:
    """Accept repeated params and the comma-separated form the frontend client sends.

    SillySportsDash calls ``?status=expired,event_started,settled,invalidated``; FastAPI
    would otherwise treat that as one unknown status and silently return an empty page.
    """
    if not values:
        return []
    return [token.strip() for value in values for token in value.split(",") if token.strip()]


def default_environment() -> str:
    """Demo servers may default to the synthetic dataset; production stays ``live``."""
    configured = os.environ.get("API_DEFAULT_ENVIRONMENT", "live").strip().lower()
    return configured if configured in {"live", "synthetic", "all"} else "live"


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


def _observation_list_item(
    observation: ObservationRow, market: MarketRow, event: EventRow
) -> ObservationListItem:
    return ObservationListItem(
        **ObservationDTO.model_validate(observation).model_dump(),
        event=_event_dto(event),
        market=_market_dto(market),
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
        best_observed_at=metrics.get("best_observed_at"),
        status_reason=_status_reason(opportunity, observation),
        selection_label=_selection_label(event, market, opportunity.selection),
        selection_line=selection_line(market, opportunity.selection),
    )


STATUS_REASONS = {
    "active": "latest observation still shows a positive raw edge",
    "expired": "the market stopped showing a positive raw edge",
    "event_started": "the scheduled start has passed",
    "settled": "the event settled",
    "invalidated": "the mapping or its validation failed",
}


def _status_reason(opportunity: OpportunityRow, observation: ObservationRow | None) -> str:
    """Short backend-authored explanation; the enum stays authoritative."""
    if observation is not None and opportunity.current_status == "expired":
        edge = observation.raw_edge
        if edge is not None and Decimal(edge) <= 0:
            return "latest observation shows no positive raw edge"
    return STATUS_REASONS.get(opportunity.current_status, opportunity.current_status)


def selection_line(market: MarketRow, selection: str) -> Decimal | None:
    """The line from the selected side's point of view, or ``None`` for non-spreads.

    Spread strikes are stored home-anchored (``nfr.providers``): HOME holds the strike and
    AWAY holds its negation, so "away -1.5" is stored as strike +1.5 (bug hunt H10).
    """

    if (market.market_type or "").upper() != "SPREAD" or market.strike in (None, ""):
        return None
    strike = Decimal(str(market.strike))
    token = (selection or "").upper()
    return strike if token == "HOME" else -strike if token == "AWAY" else None


def _signed(value: Decimal) -> str:
    return f"+{value}" if value > 0 else str(value)


def _selection_label(event: EventRow, market: MarketRow, selection: str) -> str:
    """Display-ready selection: the participant (with its own spread line) for HOME/AWAY,
    Over/Under plus strike."""
    token = (selection or "").upper()
    line = selection_line(market, token)
    if line is not None:
        team = event.home_participant if token == "HOME" else event.away_participant
        return f"{team} {_signed(line)}"
    if token == "HOME":
        return event.home_participant
    if token == "AWAY":
        return event.away_participant
    if token == "OVER":
        return f"Over {market.strike}" if market.strike else "Over"
    if token == "UNDER":
        return f"Under {market.strike}" if market.strike else "Under"
    # Soccer result contracts (nfr.three_way): NO on one outcome is either of the other two.
    if token == "DRAW":
        return "Draw"
    if token == "NOT_HOME":
        return f"{event.away_participant} or draw"
    if token == "NOT_AWAY":
        return f"{event.home_participant} or draw"
    if token == "NOT_DRAW":
        return "No draw (either team wins)"
    if token == "YES":
        return f"{event.home_participant} YES" if market.yes_side == "HOME" else "YES"
    if token == "NO":
        return f"{event.home_participant} NO" if market.yes_side == "HOME" else "NO"
    return token or "UNKNOWN"


@router.get("/health", response_model=HealthDTO)
def health(session: SessionDep) -> HealthDTO:
    try:
        return _health(session)
    except SQLAlchemyError:  # pragma: no cover - only on a broken database
        return HealthDTO(
            status="degraded",
            service=SERVICE_NAME,
            version=API_VERSION,
            database="unavailable",
            opportunities=0,
            observations=0,
            trades=0,
            degraded_reasons=["database unavailable"],
        )


# The runner ingests every minute; ten minutes without a new observation means it stopped
# recording (or every provider read failed), whatever the runner's own status says.
HEALTH_MAX_INGEST_AGE_SECONDS = 600


def health_clock() -> datetime:
    """Reference instant for health freshness; replaced only by deterministic exports."""

    return datetime.now(UTC)


# Table counts and the environment/source sets are full scans of a store larger than the
# server's memory (20 s per health check on 2026-11-18). They only describe the store, so
# they are cached for HEALTH_AGGREGATE_TTL_SECONDS and refreshed by one background thread
# while the cached copy is served. Ingest freshness, what health is for, stays exact: the
# newest ingest of each known source is an index seek on every call.
#
# 2026-12-05: even cached, the refresh re-scanned the whole observations table once a minute
# while the site was open (5.8 s CPU and ~33 s of disk reads on the 12.9 GB store, evicting
# the runner's pages). On SQLite the refresh now reads only rows added since the last one
# (``rowid`` is an index seek; rows are append-only, so rowids only grow) and adds them in. A
# full recount still runs every HEALTH_FULL_RECOUNT_SECONDS and whenever the newest rowid
# went down, so a deletion (a future retention job) is reflected within that period.
HEALTH_AGGREGATE_TTL_SECONDS = 60.0
HEALTH_FULL_RECOUNT_SECONDS = 6 * 3600.0
_health_aggregates: dict[str, dict] = {}
_health_lock = threading.Lock()
_health_refreshing: set[str] = set()


def _small_counts(session) -> dict:
    return {
        "opportunities": session.scalar(select(func.count()).select_from(OpportunityRow)) or 0,
        "trades": session.scalar(select(func.count()).select_from(DemoTradeRow)) or 0,
    }


def _compute_health_aggregates(session, previous: dict | None = None) -> dict:
    """Store-wide counts and sets; incremental from ``previous`` where that is exact."""

    now = time.monotonic()
    sqlite = session.get_bind().dialect.name == "sqlite"
    newest = session.scalar(text("SELECT MAX(rowid) FROM observations")) if sqlite else None
    if (
        previous is not None
        and newest is not None
        and previous.get("max_rowid") is not None
        and newest >= previous["max_rowid"]
        and now - previous.get("full_at", 0.0) < HEALTH_FULL_RECOUNT_SECONDS
    ):
        # Bounded above by the rowid just read: a row committed after it has a larger rowid
        # (one writer at a time) and is counted by the next refresh, never twice or never.
        added, sources, environments = session.execute(
            text(
                "SELECT COUNT(*), GROUP_CONCAT(DISTINCT source),"
                " GROUP_CONCAT(DISTINCT data_environment)"
                " FROM observations WHERE rowid > :low AND rowid <= :high"
            ),
            {"low": previous["max_rowid"], "high": newest},
        ).one()
        return {
            "at": now,
            "full_at": previous["full_at"],
            "max_rowid": newest,
            "counts": {
                **_small_counts(session),
                "observations": previous["counts"]["observations"] + int(added or 0),
            },
            "environments": set(previous["environments"])
            | set((environments or "").split(",")) - {""},
            "sources": sorted(set(previous["sources"]) | set((sources or "").split(",")) - {""}),
        }
    sources = sorted(
        value for (value,) in session.execute(select(ObservationRow.source).distinct()).all()
    )
    return {
        "at": now,
        "full_at": now,
        "max_rowid": newest,
        "counts": {
            **_small_counts(session),
            "observations": session.scalar(select(func.count()).select_from(ObservationRow)) or 0,
        },
        "environments": {
            value
            for (value,) in session.execute(
                select(ObservationRow.data_environment).distinct()
            ).all()
        },
        "sources": sources,
    }


def _refresh_health_aggregates(key: str) -> None:
    try:
        with _health_lock:
            previous = _health_aggregates.get(key)
        with db.session_scope(read_only=True) as session:
            value = _compute_health_aggregates(session, previous)
        with _health_lock:
            _health_aggregates[key] = value
    except Exception:  # the cached copy stays; the next health call retries
        logger.exception("health aggregates failed to refresh")
    finally:
        with _health_lock:
            _health_refreshing.discard(key)


def _aggregates(session) -> dict:
    key = str(session.get_bind().url)
    with _health_lock:
        cached = _health_aggregates.get(key)
        if cached is not None:
            if time.monotonic() - cached["at"] >= HEALTH_AGGREGATE_TTL_SECONDS and (
                key not in _health_refreshing
            ):
                _health_refreshing.add(key)
                threading.Thread(
                    target=_refresh_health_aggregates, args=(key,), daemon=True
                ).start()
            return cached
    value = _compute_health_aggregates(session)  # first call in this process
    with _health_lock:
        _health_aggregates[key] = value
    return value


def _health(session) -> HealthDTO:
    from nfr.runner import read_status

    session.execute(select(func.count()).select_from(OpportunityRow).limit(1))
    database = "ok"
    aggregates = _aggregates(session)
    counts = aggregates["counts"]
    schema_version = session.scalar(text("SELECT MAX(version) FROM schema_migrations"))
    environments = set(aggregates["environments"])
    data_environment = (
        "none" if not environments else environments.pop() if len(environments) == 1 else "mixed"
    )
    ingested_by_source = {}
    for source in aggregates["sources"]:
        ingested = session.scalar(
            select(func.max(ObservationRow.ingested_at)).where(ObservationRow.source == source)
        )
        if ingested is not None:
            ingested_by_source[source] = ingested.astimezone(UTC)
    last_ingest = {
        source: moment.isoformat().replace("+00:00", "Z")
        for source, moment in ingested_by_source.items()
    }
    newest = max(ingested_by_source.values(), default=None)
    ingest_age = (
        max(0.0, (health_clock() - newest.astimezone(UTC)).total_seconds())
        if newest is not None
        else None
    )
    runner = read_status(Path(Settings().data_dir))
    reasons = infra_degraded_reasons(Path(Settings().data_dir))
    if ingest_age is not None and ingest_age > HEALTH_MAX_INGEST_AGE_SECONDS:
        reasons.append(f"no new observation for {int(ingest_age)} s")
    if runner.get("stale"):
        reasons.append(f"runner is stale ({runner.get('status')})")
    return HealthDTO(
        status="ok" if not reasons else "degraded",
        service=SERVICE_NAME,
        version=API_VERSION,
        database=database,
        schema_version=schema_version,
        data_environment=data_environment,
        last_ingest_at=last_ingest,
        ingest_age_seconds=round(ingest_age, 1) if ingest_age is not None else None,
        max_ingest_age_seconds=HEALTH_MAX_INGEST_AGE_SECONDS,
        runner_status=runner.get("status"),
        runner_stale=bool(runner.get("stale")),
        degraded_reasons=reasons,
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
    detected_after: AwareDatetime | None = None,
    detected_before: AwareDatetime | None = None,
    environment: str | None = None,
    venue: Annotated[str | None, Query(pattern="^(kalshi|novig|prophetx|all)$")] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> OpportunityPage:
    filters = OpportunityFilters(
        status=_status_filter(status),
        sport=sport,
        league=league,
        market_type=market_type,
        is_live=is_live,
        min_expected_value=_decimal(min_expected_value, "min_expected_value"),
        detected_after=detected_after,
        detected_before=detected_before,
        environment=_environment(environment or default_environment()),
        venue=venue or "kalshi",
    )
    repository = OpportunityRepository(session)
    pairs, total = repository.list(filters, limit, offset)
    metrics = repository.metrics(
        [opportunity.opportunity_id for opportunity, _ in pairs], memo=_metrics_memo
    )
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


@router.get("/observations", response_model=ObservationListPage)
def list_all_observations(
    session: SessionDep,
    scope: Literal["all", "attached", "census"] = "all",
    decision: Literal["NO_TRADE", "TRADE_CANDIDATE", "DIAGNOSTIC_ONLY"] | None = None,
    research_decision: (
        Literal["NO_RESEARCH_CANDIDATE", "CONDITIONAL_RESEARCH_CANDIDATE", "NOT_ENABLED"] | None
    ) = None,
    source: str | None = None,
    selection: Selection | None = None,
    sport: str | None = None,
    league: str | None = None,
    observed_after: AwareDatetime | None = None,
    observed_before: AwareDatetime | None = None,
    environment: str | None = None,
    venue: Annotated[str | None, Query(pattern="^(kalshi|novig|prophetx|all)$")] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> ObservationListPage:
    """Every stored observation, including rejected and unattached census rows.

    This is the operator's answer to "what did the system see and why did it not trade?".
    It is read-only and uses the same environment separation as every other list endpoint.
    """

    rows, total = ObservationRepository(session).list_all(
        scope=scope,
        decision=decision,
        research_decision=research_decision,
        source=source,
        selection=selection,
        sport=sport,
        league=league,
        environment=_environment(environment or default_environment()),
        observed_after=observed_after,
        observed_before=observed_before,
        venue=venue or "kalshi",
        limit=limit,
        offset=offset,
    )
    return ObservationListPage(
        items=[
            _observation_list_item(observation, market, event)
            for observation, market, event in rows
        ],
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
    opened_after: AwareDatetime | None = None,
    opened_before: AwareDatetime | None = None,
    strategy_id: str | None = None,
    environment: str | None = None,
    venue: Annotated[str | None, Query(pattern="^(kalshi|novig|prophetx|all)$")] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> TradePage:
    filters = TradeFilters(
        status=_status_filter(status),
        sport=sport,
        event_id=event_id,
        opened_after=opened_after,
        opened_before=opened_before,
        strategy_id=strategy_id,
        environment=_environment(environment or default_environment()),
        venue=venue,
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
                    **_trade_selection(event, market, row.selection),
                }
            )
        )
    return TradePage(items=items, total=total, limit=limit, offset=offset)


def _trade_selection(event, market, selection) -> dict:
    if event is None or market is None:
        return {}
    return {
        "selection_label": _selection_label(event, market, selection),
        "selection_line": selection_line(market, selection),
    }


def _trade_event(event: EventRow):
    """Trades embed the same event summary shape as opportunities (contract conformance)."""
    return _event_dto(event)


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
            **_trade_selection(event, market, row.selection),
        }
    )


@router.get("/performance/summary", response_model=PerformanceSummaryDTO)
def performance_summary(
    session: SessionDep,
    strategy_id: str | None = None,
    environment: str | None = None,
    venue: Annotated[str | None, Query(pattern="^(kalshi|novig|prophetx|all)$")] = None,
) -> PerformanceSummaryDTO:
    return PerformanceSummaryDTO.model_validate(
        performance.summary(
            strategy_id=strategy_id,
            environment=_environment(environment or default_environment()),
            venue=venue,
            session=session,
        )
    )


@router.get("/performance/series", response_model=list[PerformancePointDTO])
def performance_series(
    session: SessionDep,
    strategy_id: str | None = None,
    environment: str | None = None,
    since: AwareDatetime | None = None,
    bucket: str = "day",
    venue: Annotated[str | None, Query(pattern="^(kalshi|novig|prophetx|all)$")] = None,
) -> list[PerformancePointDTO]:
    if bucket not in {"day", "hour"}:
        raise HTTPException(status_code=422, detail="bucket must be day or hour")
    return [
        PerformancePointDTO.model_validate(point)
        for point in performance.series(
            strategy_id=strategy_id,
            environment=_environment(environment or default_environment()),
            since=since,
            bucket=bucket,
            venue=venue,
            session=session,
        )
    ]


@router.get("/paper/best/summary")
def best_venue_summary(session: SessionDep, environment: str | None = None) -> dict:
    """The $1 best-venue paper strategy (``ssd-paper-ev-best``), by venue.

    Per venue: entries won, open/settled counts, net P&L, and the average margin by which the
    chosen candidate's expected profit beat the best qualified alternative on another venue.
    Closing-line value by venue: ``/evaluation/closing-line/trades?strategy_id=ssd-paper-ev-best
    &venue=...``. Paper only; nothing here was ever sent to a venue.
    """

    from nfr.paper_best import BEST_STRATEGY_ID, BEST_STRATEGY_VERSION

    resolved = _environment(environment or default_environment())
    statement = select(DemoTradeRow).where(
        DemoTradeRow.strategy_id == BEST_STRATEGY_ID,
        DemoTradeRow.entry_audit.is_(None),  # valid trades only (owner, 2026-12-08)
    )
    if resolved != "all":
        statement = statement.where(DemoTradeRow.data_environment == resolved)
    by_venue: dict[str, dict] = {}
    for trade in session.scalars(statement):
        venue = trade.venue or "kalshi"
        row = by_venue.setdefault(
            venue,
            {"entries": 0, "open": 0, "settled": 0, "net_pnl": Decimal(0), "margins": []},
        )
        row["entries"] += 1
        row["open" if trade.status == "open" else "settled"] += 1
        row["net_pnl"] += Decimal(trade.net_pnl or 0)
        chosen = Decimal(str((trade.venue_ref or {}).get("expected_profit") or 0))
        rivals = [
            Decimal(str(alt["expected_profit"]))
            for alt in trade.entry_alternatives or []
            if alt.get("qualified") and alt.get("expected_profit") and alt.get("venue") != venue
        ]
        if rivals:
            row["margins"].append(chosen - max(rivals))
    venues = {
        venue: {
            "entries": row["entries"],
            "open": row["open"],
            "settled": row["settled"],
            "net_pnl": str(row["net_pnl"]),
            "contested_entries": len(row["margins"]),
            "mean_margin_over_next_best": (
                str(sum(row["margins"], Decimal(0)) / len(row["margins"]))
                if row["margins"]
                else None
            ),
        }
        for venue, row in sorted(by_venue.items())
    }
    return {
        "strategy_id": BEST_STRATEGY_ID,
        "strategy_version": BEST_STRATEGY_VERSION,
        "environment": resolved,
        "entries": sum(v["entries"] for v in venues.values()),
        "by_venue": venues,
    }


# The report reads candidates' observation histories: minutes on the 1-CPU, 2 GB server
# once the store outgrew memory (2026-11-18), against a runner that adds data once a minute.
# So no request ever waits on a rebuild that is already answerable from cache:
#
# * a fresh cached report is returned as is;
# * a stale one is returned at once while one background thread rebuilds it
#   (stale-while-revalidate; ``generated_at`` in the payload says how old it is);
# * with nothing cached yet, the request waits at most CLOSING_LINE_FIRST_WAIT_SECONDS for
#   the first build and otherwise answers 503, instead of holding a worker thread for the
#   whole build (requests queued behind it starved every other endpoint).
#
# The rebuild opens its own read-only session: the request's session ends with the request.
CLOSING_LINE_TTL_SECONDS = 120.0
# A cold production build takes ~10 min; holding each request longer than this only stalls the
# page that asked (2026-12-01: the Opportunities page waited 10 s per render after a restart).
CLOSING_LINE_FIRST_WAIT_SECONDS = 1.0
_closing_line_cache: OrderedDict[tuple, tuple[float, object]] = OrderedDict()
# Guards the cache, the in-flight table and the last errors only; never held during a
# compute (bug hunt M14).
_closing_line_lock = threading.Lock()
_closing_line_inflight: dict[tuple, threading.Event] = {}
_closing_line_errors: dict[tuple, str] = {}
# How long each key's last successful build took (System page).
_closing_line_build_seconds: dict[tuple, float] = {}
# Distinct query parameters are public input: bound the number of cached reports.
CLOSING_LINE_CACHE_MAX = 32
# One incremental memo per report configuration (closing_line.ReportMemo), bounded likewise.
_closing_line_memos: OrderedDict[tuple, closing_line.ReportMemo] = OrderedDict()
# Opportunity metrics resume per opportunity (OpportunityRepository.metrics).
_metrics_memo: dict = {}


def _report_memo(key: tuple) -> closing_line.ReportMemo:
    with _closing_line_lock:
        memo = _closing_line_memos.get(key)
        if memo is None:
            memo = _closing_line_memos[key] = closing_line.ReportMemo()
        _closing_line_memos.move_to_end(key)
        while len(_closing_line_memos) > CLOSING_LINE_CACHE_MAX:
            _closing_line_memos.popitem(last=False)
        return memo


def _rebuild_report(
    key: tuple, compute, done: threading.Event, ttl: float = CLOSING_LINE_TTL_SECONDS
) -> None:
    started = time.monotonic()
    try:
        report = compute()
    except Exception as error:  # kept for the next request; any stale copy stays served
        logger.exception("closing-line report %r failed to build", key)
        with _closing_line_lock:
            _closing_line_errors[key] = f"{type(error).__name__}: {error}"
            _closing_line_inflight.pop(key, None)
        done.set()
        return
    with _closing_line_lock:
        now = time.monotonic()
        _closing_line_cache[key] = (now + ttl, report)
        _closing_line_cache.move_to_end(key)
        _closing_line_build_seconds[key] = round(now - started, 1)
        _closing_line_errors.pop(key, None)
        _closing_line_inflight.pop(key, None)
        while len(_closing_line_cache) > CLOSING_LINE_CACHE_MAX:
            _closing_line_cache.popitem(last=False)
    done.set()


def _cached_report(key: tuple, compute, ttl: float = CLOSING_LINE_TTL_SECONDS):
    """Serve the cached report; rebuild it in the background at most once per key."""

    with _closing_line_lock:
        hit = _closing_line_cache.get(key)
        if hit is not None:
            _closing_line_cache.move_to_end(key)
            if time.monotonic() < hit[0]:
                return hit[1]
        done = _closing_line_inflight.get(key)
        if done is None:
            done = _closing_line_inflight[key] = threading.Event()
            threading.Thread(
                target=_rebuild_report,
                args=(key, compute, done, ttl),
                name=f"closing-line-{key[0]}",
                daemon=True,
            ).start()
    if hit is not None:
        return hit[1]
    done.wait(CLOSING_LINE_FIRST_WAIT_SECONDS)
    with _closing_line_lock:
        hit = _closing_line_cache.get(key)
        error = _closing_line_errors.get(key)
    if hit is not None:
        return hit[1]
    detail = (
        f"closing-line report failed to build ({error}); retried on the next request"
        if error
        else "closing-line report is still being built; retry shortly"
    )
    raise HTTPException(status_code=503, detail=detail, headers={"Retry-After": "30"})


def report_cache_state() -> list[dict]:
    """Each closing-line report this process has been asked for: ready, building or failing."""

    with _closing_line_lock:
        keys = set(_closing_line_cache) | set(_closing_line_inflight) | set(_closing_line_errors)
        now = time.monotonic()
        rows = []
        for key in keys:
            hit = _closing_line_cache.get(key)
            built_at = hit[0] - CLOSING_LINE_TTL_SECONDS if hit else None
            rows.append(
                {
                    "name": "trade closing line" if key[0] == "trades" else "closing line",
                    "key": repr(key),
                    "state": "ready"
                    if hit
                    else "building"
                    if key in _closing_line_inflight
                    else "failed",
                    "refreshing": hit is not None and key in _closing_line_inflight,
                    "age_seconds": round(now - built_at, 1) if built_at is not None else None,
                    "last_build_seconds": _closing_line_build_seconds.get(key),
                    "error": _closing_line_errors.get(key),
                }
            )
    return sorted(rows, key=lambda row: row["key"])


@router.get("/paper/maker/orders", response_model=PaperOrderReportDTO)
def maker_orders(
    session: SessionDep,
    status: str | None = None,
    environment: str | None = None,
    limit: Limit = 100,
) -> PaperOrderReportDTO:
    """Simulated resting orders of ``ssd-paper-maker``: counts, fill rate and recent orders."""

    from nfr.paper_maker import (
        MAKER_ACTIVE,
        MAKER_MARGIN,
        MAKER_RETIREMENT_REASON,
        MAKER_STRATEGY_ID,
        MAKER_STRATEGY_VERSION,
    )
    from nfr.persistence.models import PaperOrderRow

    resolved = _environment(environment or default_environment())
    PaperOrderRow.__table__.create(session.get_bind(), checkfirst=True)
    filters = [PaperOrderRow.strategy_id == MAKER_STRATEGY_ID]
    if resolved != "all":
        filters.append(PaperOrderRow.data_environment == resolved)
    counts = {
        str(state): int(n)
        for state, n in session.execute(
            select(PaperOrderRow.status, func.count())
            .where(*filters)
            .group_by(PaperOrderRow.status)
        ).all()
    }
    retired = int(
        session.scalar(
            select(func.count()).where(
                *filters, PaperOrderRow.close_reason == MAKER_RETIREMENT_REASON
            )
        )
        or 0
    )
    decided = sum(counts.get(key, 0) for key in ("filled", "cancelled", "expired")) - retired
    listing = select(PaperOrderRow).where(*filters)
    if status:
        listing = listing.where(PaperOrderRow.status == status)
    rows = session.scalars(listing.order_by(PaperOrderRow.placed_at.desc()).limit(limit)).all()
    return PaperOrderReportDTO(
        strategy_id=MAKER_STRATEGY_ID,
        strategy_version=MAKER_STRATEGY_VERSION,
        margin=MAKER_MARGIN,
        counts_by_status=counts,
        fill_rate=(Decimal(counts.get("filled", 0)) / Decimal(decided)) if decided else None,
        active=MAKER_ACTIVE,
        retirement_reason=None if MAKER_ACTIVE else MAKER_RETIREMENT_REASON,
        retired_cancelled=retired,
        items=[PaperOrderDTO.model_validate(row) for row in rows],
    )


@router.get("/evaluation/closing-line/trades", response_model=TradeClosingLineReportDTO)
def trade_closing_line_report(
    environment: str | None = None,
    close_window_minutes: Annotated[int, Query(ge=1, le=180)] = 30,
    strategy_id: str | None = None,
    venue: Annotated[str | None, Query(pattern="^(kalshi|novig|prophetx|all)$")] = None,
) -> TradeClosingLineReportDTO:
    """Closing-line value of the paper trades themselves (``clv-trades-v3``).

    Each simulated fill is scored against Pinnacle's close of its own line (exact, else the
    venue observation, else converted from the closing ladder: ``close_source``), split by
    strategy version, entry audit, line source, close source and entry lead. Evidence, not
    realised P&L.
    """

    resolved = _environment(environment or default_environment())
    key = ("trades", resolved, close_window_minutes, strategy_id, venue)
    return _cached_report(
        key,
        lambda: TradeClosingLineReportDTO.model_validate(
            closing_line.trade_report(
                environment=resolved,
                close_window=timedelta(minutes=close_window_minutes),
                strategy_id=strategy_id,
                venue=venue,
            )
        ),
    )


# The explorer rebuilds the full trade report (~15 s on the server) and is read by the owner
# only: rebuild it at most every 10 minutes, and only while someone is looking.
EXPLORER_TTL_SECONDS = 600.0


@router.get("/research/explorer", response_model=ResearchExplorerDTO)
def research_explorer_rows(environment: str | None = None) -> ResearchExplorerDTO:
    """Every scored bet of every strategy, own bets and the replayed backfill, as compact rows,
    so the website can re-cut any report by league, market type, book and price (owner,
    2026-12-10). Evidence about entries, not realised P&L; paper only."""

    resolved = _environment(environment or default_environment())
    return _cached_report(
        ("explorer", resolved),
        lambda: ResearchExplorerDTO.model_validate(
            research_explorer.explorer(environment=resolved)
        ),
        ttl=EXPLORER_TTL_SECONDS,
    )


@router.get("/evaluation/closing-line", response_model=ClosingLineReportDTO)
def closing_line_report(
    environment: str | None = None,
    lookback_days: Annotated[int, Query(ge=1, le=90)] = 30,
    close_window_minutes: Annotated[int, Query(ge=1, le=180)] = 30,
    limit: Limit = 100,
    entered_after: AwareDatetime | None = None,
    venue: Annotated[str | None, Query(pattern="^(kalshi|novig|prophetx|all)$")] = None,
) -> ClosingLineReportDTO:
    """Closing-line value of fee-clearing candidates (``clv-v2``), from stored observations.

    ``entered_after`` (ISO-8601 with offset) restricts entries to observations at or after
    that instant, e.g. to exclude data recorded before a pricing fix.

    Answers whether apparent edges that beat the fee were confirmed by the reference price
    at the close. It reads no provider and is evidence about the method, not realised P&L.
    """

    resolved = _environment(environment or default_environment())
    if entered_after is not None:
        entered_after = entered_after.astimezone(UTC)  # one cache key per instant
    key = (resolved, lookback_days, close_window_minutes, limit, entered_after, venue)
    memo = _report_memo((resolved, close_window_minutes, entered_after, venue))
    return _cached_report(
        key,
        lambda: ClosingLineReportDTO.model_validate(
            closing_line.report(
                environment=resolved,
                lookback=timedelta(days=lookback_days),
                close_window=timedelta(minutes=close_window_minutes),
                limit=limit,
                entered_after=entered_after,
                memo=memo,
                venue=venue,
            )
        ),
    )


@router.get("/monitoring", response_model=MonitoringDTO)
def get_monitoring() -> MonitoringDTO:
    """Health and budget of the continuous runner plus the prospective paper record.

    Read-only and side-effect free: it never creates runner state, so polling it cannot
    disturb a cycle in flight.
    """

    return monitoring_state()


@router.get("/system/health", response_model=SystemHealthDTO)
def get_system_health(session: SessionDep) -> SystemHealthDTO:
    """End-to-end health: server, storage, data pipeline, request budget and this API.

    Every check is ``ok``, ``warn``, ``critical`` or ``unknown``; ``status`` is the worst.
    Server measurements come from ``scripts/host_agent.py`` (cron, every minute). Reads small
    files and the cached health aggregates only; it never scans the research store.
    """

    from nfr.runner import read_status

    try:
        health = _health(session).model_dump(mode="json")
    except SQLAlchemyError as error:  # pragma: no cover - only on a broken database
        health = {"database": f"unavailable ({type(error).__name__})"}
    data_dir = Path(Settings().data_dir)
    api_state = process_state(API_VERSION) | {"reports": report_cache_state()}
    try:
        from nfr.api.live import live_status

        live = live_status(session)
    except SQLAlchemyError:  # pragma: no cover - live tables missing on an old store
        live = None
    return system_health(data_dir, health, read_status(data_dir), api_state, live=live)
