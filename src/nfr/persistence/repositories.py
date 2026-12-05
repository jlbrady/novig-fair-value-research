"""Repositories: the only place that talks SQLAlchemy. Services and API stay storage-free."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import Numeric, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from nfr.persistence import identity
from nfr.persistence.models import (
    DemoTradeRow,
    EventRow,
    MarketRow,
    ObservationRow,
    OpportunityRow,
)
from nfr.persistence.records import (
    DemoTradeRecord,
    EventRecord,
    MarketRecord,
    ObservationRecord,
    OpportunityFilters,
    OpportunityRecord,
    TradeFilters,
    TradeSettlement,
)
from nfr.venues.filters import market_venue_clause, trade_strategy_clause


def _get_by_identity(session: Session, row_class, identity_key: str):
    return session.scalar(select(row_class).where(row_class.identity_key == identity_key))


def _get_or_create(session: Session, row_class, identity_key: str, build, update=None):
    """Insert-or-get that survives losing a race to a concurrent writer.

    The unique identity key is what actually prevents duplicate records; catching the
    integrity error and re-reading is what turns a lost race into the idempotent outcome the
    spec promises instead of an exception. A SAVEPOINT keeps the caller's transaction (and any
    work already done in it) usable after the failed insert.
    """
    row = _get_by_identity(session, row_class, identity_key)
    if row is not None:
        if update is not None:
            update(row)
        session.flush()
        return row, False
    try:
        with session.begin_nested():
            row = build()
            session.add(row)
            session.flush()
        return row, True
    except IntegrityError:
        row = _get_by_identity(session, row_class, identity_key)
        if row is None:
            raise
        if update is not None:
            update(row)
        session.flush()
        return row, False


class EventRepository:
    def __init__(self, session: Session):
        self.session = session

    def upsert(self, record: EventRecord) -> EventRow:
        key = identity.event_identity_key(
            record.sport,
            record.league,
            record.scheduled_start,
            record.home_participant,
            record.away_participant,
        )

        def build() -> EventRow:
            return EventRow(
                event_id=identity.public_id(key),
                identity_key=key,
                sport=record.sport,
                league=record.league,
                home_participant=record.home_participant,
                away_participant=record.away_participant,
                display_name=record.display_name
                or f"{record.away_participant} @ {record.home_participant}",
                scheduled_start=record.scheduled_start,
                state=record.state,
                result=record.result,
                provider_refs=dict(record.provider_refs),
                data_environment=record.data_environment,
            )

        def update(row: EventRow) -> None:
            row.display_name = record.display_name or row.display_name
            row.state = record.state
            row.result = record.result if record.result is not None else row.result
            row.provider_refs = {**(row.provider_refs or {}), **record.provider_refs}

        row, _created = _get_or_create(self.session, EventRow, key, build, update)
        return row

    def get(self, event_id: str) -> EventRow | None:
        return self.session.get(EventRow, event_id)


class MarketRepository:
    def __init__(self, session: Session):
        self.session = session

    def upsert(self, record: MarketRecord) -> MarketRow:
        key = identity.market_identity_key(
            record.event_id,
            record.market_type,
            record.period,
            record.strike,
            record.venue,
            record.outcome,
        )

        def build() -> MarketRow:
            return MarketRow(
                market_id=identity.public_id(key),
                identity_key=key,
                event_id=record.event_id,
                market_type=record.market_type.upper(),
                period=record.period,
                strike=record.strike,
                is_live=record.is_live,
                venue=record.venue,
                venue_ticker=record.venue_ticker,
                venue_event_ticker=record.venue_event_ticker,
                yes_side=record.yes_side,
                data_environment=record.data_environment,
            )

        def update(row: MarketRow) -> None:
            row.is_live = record.is_live
            row.venue_ticker = record.venue_ticker or row.venue_ticker
            row.venue_event_ticker = record.venue_event_ticker or row.venue_event_ticker
            row.yes_side = record.yes_side or row.yes_side

        row, _created = _get_or_create(self.session, MarketRow, key, build, update)
        return row

    def get(self, market_id: str) -> MarketRow | None:
        return self.session.get(MarketRow, market_id)


# A stored observation is written within one runner cycle of its ``observed_at``.
METRICS_RESCAN_OVERLAP = timedelta(minutes=10)
METRICS_MEMO_MAX = 20_000


class OpportunityRepository:
    def __init__(self, session: Session):
        self.session = session

    def upsert(self, record: OpportunityRecord) -> tuple[OpportunityRow, bool]:
        key = identity.opportunity_identity_key(record.market_id, record.selection, record.model_id)

        def build() -> OpportunityRow:
            return OpportunityRow(
                opportunity_id=identity.public_id(key),
                identity_key=key,
                event_id=record.event_id,
                market_id=record.market_id,
                selection=record.selection.upper(),
                model_id=record.model_id,
                model_version=record.model_version,
                first_detected_at=record.first_detected_at,
                last_detected_at=record.last_detected_at,
                last_qualifying_at=record.last_qualifying_at,
                current_status=record.current_status,
                data_environment=record.data_environment,
            )

        def update(row: OpportunityRow) -> None:
            row.model_version = record.model_version
            row.last_detected_at = max(row.last_detected_at, record.last_detected_at)
            if record.last_qualifying_at is not None:
                candidates = [c for c in (row.last_qualifying_at, record.last_qualifying_at) if c]
                row.last_qualifying_at = max(candidates)
            row.current_status = record.current_status

        return _get_or_create(self.session, OpportunityRow, key, build, update)

    def get(self, opportunity_id: str) -> OpportunityRow | None:
        return self.session.get(OpportunityRow, opportunity_id)

    def find(self, market_id: str, selection: str, model_id: str) -> OpportunityRow | None:
        """The logical opportunity for a market/selection/model, if it exists.

        Used to attach an observation whose row no longer shows a positive edge to the
        opportunity it belongs to, so the observation history stays complete instead of
        splitting at the first sub-threshold poll.
        """
        key = identity.opportunity_identity_key(market_id, selection, model_id)
        return _get_by_identity(self.session, OpportunityRow, key)

    def set_status(self, opportunity_id, status: str, at: datetime) -> OpportunityRow | None:
        row = self.get(opportunity_id)
        if row is None:
            return None
        row.current_status = status
        row.last_detected_at = max(row.last_detected_at, at)
        self.session.flush()
        return row

    @staticmethod
    def _latest_observation_id():
        """Correlated: the opportunity's most recent observation id.

        Served by ``ix_observations_opportunity_observed``, so each opportunity costs one
        index seek instead of ranking every observation in the table on every request.
        """
        return (
            select(ObservationRow.observation_id)
            .where(ObservationRow.opportunity_id == OpportunityRow.opportunity_id)
            .order_by(ObservationRow.observed_at.desc(), ObservationRow.observation_id.desc())
            .limit(1)
            .correlate(OpportunityRow)
            .scalar_subquery()
        )

    def list(self, filters: OpportunityFilters, limit: int, offset: int):
        statement = (
            select(OpportunityRow, ObservationRow)
            .join(
                ObservationRow,
                ObservationRow.observation_id == self._latest_observation_id(),
            )
            .join(MarketRow, MarketRow.market_id == OpportunityRow.market_id)
            .join(EventRow, EventRow.event_id == OpportunityRow.event_id)
        )
        if filters.environment != "all":
            statement = statement.where(OpportunityRow.data_environment == filters.environment)
        if filters.status:
            statement = statement.where(OpportunityRow.current_status.in_(filters.status))
        if filters.sport:
            statement = statement.where(EventRow.sport == filters.sport)
        if filters.league:
            statement = statement.where(EventRow.league == filters.league)
        if filters.market_type:
            statement = statement.where(MarketRow.market_type == filters.market_type.upper())
        if filters.is_live is not None:
            statement = statement.where(MarketRow.is_live == filters.is_live)
        if filters.min_expected_value is not None:
            statement = statement.where(
                func.cast(ObservationRow.expected_return, Numeric(18, 8))
                >= Decimal(filters.min_expected_value)
            )
        if filters.detected_after:
            statement = statement.where(OpportunityRow.first_detected_at >= filters.detected_after)
        if filters.detected_before:
            statement = statement.where(OpportunityRow.first_detected_at <= filters.detected_before)
        venue_clause = market_venue_clause(self.session, filters.venue)
        if venue_clause is not None:
            statement = statement.where(venue_clause)
        total = self.session.scalar(select(func.count()).select_from(statement.subquery()))
        rows = self.session.execute(
            # Immutable sort key with a unique tiebreaker (bug hunt H9): last_detected_at
            # changes every cycle, so offset pages taken a cycle apart duplicated and dropped
            # rows. Only a newly created opportunity can now shift the pages.
            statement.order_by(
                OpportunityRow.first_detected_at.desc(), OpportunityRow.opportunity_id.desc()
            )
            .limit(limit)
            .offset(offset)
        ).all()
        return [(opportunity, observation) for opportunity, observation in rows], int(total or 0)

    def metrics(self, opportunity_ids: list[str], memo: dict | None = None) -> dict[str, dict]:
        if not opportunity_ids:
            return {}
        result: dict[str, dict] = {
            opportunity_id: {
                "observation_count": 0,
                "trade_count": 0,
                "best_probability_edge": None,
                "best_expected_return": None,
                "best_observed_at": None,
                "latest_observation_at": None,
            }
            for opportunity_id in opportunity_ids
        }
        for opportunity_id, observations, latest in self.session.execute(
            select(
                ObservationRow.opportunity_id,
                func.count(),
                func.max(ObservationRow.observed_at),
            )
            .where(ObservationRow.opportunity_id.in_(opportunity_ids))
            .group_by(ObservationRow.opportunity_id)
        ):
            result[opportunity_id]["observation_count"] = int(observations)
            result[opportunity_id]["latest_observation_at"] = latest
        # Best edge/return and its time, from one narrow pass that resumes where the previous
        # call stopped when the caller keeps a ``memo`` (the API does). Re-reading every
        # observation of 200 opportunities, three times, cost 60-90 s per page on the
        # production store once it outgrew memory (2026-11-18).
        state = memo if memo is not None else {}
        bind_key = str(self.session.get_bind().url)
        for opportunity_id in opportunity_ids:
            key = (bind_key, opportunity_id)
            best_edge, best_return, best_at, scanned = state.get(key, (None, None, None, None))
            statement = select(
                ObservationRow.observed_at,
                ObservationRow.probability_edge,
                ObservationRow.expected_return,
                ObservationRow.allowances,
            ).where(ObservationRow.opportunity_id == opportunity_id)
            if scanned is not None:
                statement = statement.where(
                    ObservationRow.observed_at >= scanned - METRICS_RESCAN_OVERLAP
                )
            for observed_at, edge, expected, allowances in self.session.execute(statement):
                scanned = observed_at if scanned is None else max(scanned, observed_at)
                # An invalid reference (e.g. a Pinnacle pair without a provider timestamp) is
                # priced at estimate()'s placeholder 0.5, so its "edge" is 0.5 - ask: up to
                # +40c on a longshot. It still counts as an observation, never as the best.
                if (allowances or {}).get("fair_valid") is False:
                    continue
                if edge is not None and (best_edge is None or edge > best_edge):
                    best_edge = edge
                if expected is not None and (
                    best_return is None
                    or expected > best_return
                    or (expected == best_return and observed_at < best_at)
                ):
                    best_return, best_at = expected, observed_at
            state[key] = (best_edge, best_return, best_at, scanned)
            if memo is not None and len(memo) > METRICS_MEMO_MAX:
                memo.pop(next(iter(memo)))
            result[opportunity_id]["best_probability_edge"] = best_edge
            result[opportunity_id]["best_expected_return"] = best_return
            result[opportunity_id]["best_observed_at"] = best_at
        for opportunity_id, trades in self.session.execute(
            select(DemoTradeRow.opportunity_id, func.count())
            .where(
                DemoTradeRow.opportunity_id.in_(opportunity_ids),
                # Default views exclude opt-in strategies (nfr.venues.filters).
                trade_strategy_clause(None),
            )
            .group_by(DemoTradeRow.opportunity_id)
        ):
            result[opportunity_id]["trade_count"] = int(trades)
        return result


class ObservationRepository:
    def __init__(self, session: Session):
        self.session = session

    def insert(self, record: ObservationRecord) -> tuple[ObservationRow, bool]:
        key = identity.observation_identity_key(
            record.opportunity_id,
            record.observed_at,
            record.source,
            record.raw_record_id,
            record.market_id,
            record.selection,
        )

        def build() -> ObservationRow:
            return ObservationRow(
                observation_id=identity.public_id(key),
                identity_key=key,
                market_id=record.market_id,
                selection=record.selection.upper(),
                opportunity_id=record.opportunity_id,
                observed_at=record.observed_at,
                ingested_at=record.ingested_at,
                source=record.source,
                source_market_id=record.source_market_id,
                market_price=Decimal(record.market_price),
                market_odds_decimal=record.market_odds_decimal,
                market_implied_probability=Decimal(record.market_implied_probability),
                fair_price=record.fair_price,
                fair_probability=record.fair_probability,
                probability_edge=record.probability_edge,
                expected_return=record.expected_return,
                raw_edge=record.raw_edge,
                net_edge=record.net_edge,
                fee_per_contract=record.fee_per_contract,
                allowances=dict(record.allowances),
                available_liquidity=record.available_liquidity,
                evaluated_quantity=record.evaluated_quantity,
                decision=record.decision,
                research_decision=record.research_decision,
                settlement_basis=record.settlement_basis,
                quote_age_seconds=record.quote_age_seconds,
                book_state=record.book_state,
                raw_record_id=record.raw_record_id,
                data_environment=record.data_environment,
            )

        return _get_or_create(self.session, ObservationRow, key, build)

    def get(self, observation_id: str) -> ObservationRow | None:
        return self.session.get(ObservationRow, observation_id)

    def latest_for_side(self, market_id: str, selection: str) -> ObservationRow | None:
        """The newest stored observation of one market side (ix_observations_market_selection_observed)."""
        return self.session.scalars(
            select(ObservationRow)
            .where(
                ObservationRow.market_id == market_id,
                ObservationRow.selection == selection.upper(),
            )
            .order_by(ObservationRow.observed_at.desc())
            .limit(1)
        ).first()

    def latest(self, opportunity_id: str) -> ObservationRow | None:
        return self.session.scalars(
            select(ObservationRow)
            .where(ObservationRow.opportunity_id == opportunity_id)
            .order_by(ObservationRow.observed_at.desc())
            .limit(1)
        ).first()

    def list_for_opportunity(self, opportunity_id: str, limit: int, offset: int):
        base = select(ObservationRow).where(ObservationRow.opportunity_id == opportunity_id)
        total = self.session.scalar(
            select(func.count()).select_from(
                select(ObservationRow.observation_id)
                .where(ObservationRow.opportunity_id == opportunity_id)
                .subquery()
            )
        )
        rows = self.session.scalars(
            base.order_by(ObservationRow.observed_at.desc(), ObservationRow.observation_id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        return list(rows), int(total or 0)

    def list_for_market(self, market_id: str, selection: str | None, limit: int, offset: int):
        """Census view: every observation for a market/selection, with or without an edge."""
        filters = [ObservationRow.market_id == market_id]
        if selection:
            filters.append(ObservationRow.selection == selection.upper())
        base = select(ObservationRow).where(*filters)
        total = self.session.scalar(
            select(func.count()).select_from(
                select(ObservationRow.observation_id).where(*filters).subquery()
            )
        )
        rows = self.session.scalars(
            base.order_by(ObservationRow.observed_at.desc(), ObservationRow.observation_id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        return list(rows), int(total or 0)

    def list_all(
        self,
        *,
        scope: str = "all",
        decision: str | None = None,
        research_decision: str | None = None,
        source: str | None = None,
        selection: str | None = None,
        sport: str | None = None,
        league: str | None = None,
        environment: str = "live",
        observed_after: datetime | None = None,
        observed_before: datetime | None = None,
        venue: str | None = None,
        limit: int,
        offset: int,
    ):
        """Every stored observation, including unattached census/rejection rows."""

        filters = []
        if scope == "attached":
            filters.append(ObservationRow.opportunity_id.is_not(None))
        elif scope == "census":
            filters.append(ObservationRow.opportunity_id.is_(None))
        if decision:
            filters.append(ObservationRow.decision == decision)
        if research_decision:
            filters.append(ObservationRow.research_decision == research_decision)
        if source:
            filters.append(ObservationRow.source == source)
        if selection:
            filters.append(ObservationRow.selection == selection.upper())
        if environment != "all":
            filters.append(ObservationRow.data_environment == environment)
        if observed_after:
            filters.append(ObservationRow.observed_at >= observed_after)
        if observed_before:
            filters.append(ObservationRow.observed_at <= observed_before)
        event_filters = []
        if sport:
            event_filters.append(EventRow.sport == sport)
        if league:
            event_filters.append(EventRow.league == league)
        venue_clause = market_venue_clause(self.session, venue)

        statement = (
            select(ObservationRow, MarketRow, EventRow)
            .join(MarketRow, MarketRow.market_id == ObservationRow.market_id)
            .join(EventRow, EventRow.event_id == MarketRow.event_id)
            .where(*filters, *event_filters)
        )
        if venue_clause is not None:
            statement = statement.where(venue_clause)
        if event_filters:
            total = self.session.scalar(select(func.count()).select_from(statement.subquery()))
        else:
            # Market and event rows always exist (foreign keys), so without a sport/league
            # filter the joins cannot drop rows: count the observations alone (the 2026-11-18
            # latency fix). A venue filter keeps that cost: it narrows by the few market ids
            # of the venue (or excludes the few non-Kalshi ones) through the market_id index.
            count = select(ObservationRow.observation_id).where(*filters)
            if venue_clause is not None:
                count = count.where(
                    ObservationRow.market_id.in_(select(MarketRow.market_id).where(venue_clause))
                    if (venue or "kalshi").lower() != "kalshi"
                    else ObservationRow.market_id.not_in(
                        select(MarketRow.market_id).where(MarketRow.venue != "kalshi")
                    )
                )
            total = self.session.scalar(select(func.count()).select_from(count.subquery()))
        rows = self.session.execute(
            statement.order_by(
                ObservationRow.observed_at.desc(), ObservationRow.observation_id.desc()
            )
            .limit(limit)
            .offset(offset)
        ).all()
        return [(observation, market, event) for observation, market, event in rows], int(
            total or 0
        )


class TradeRepository:
    def __init__(self, session: Session):
        self.session = session

    def upsert(self, record: DemoTradeRecord) -> tuple[DemoTradeRow, bool]:
        key = (
            identity.paper_trade_identity_key(record.paper_key)
            if record.paper_key
            else identity.trade_identity_key(
                record.opportunity_id, record.opened_at, record.strategy_id
            )
        )

        def build() -> DemoTradeRow:
            return DemoTradeRow(
                demo_trade_id=identity.public_id(key),
                identity_key=key,
                paper_key=record.paper_key,
                opportunity_id=record.opportunity_id,
                event_id=record.event_id,
                market_id=record.market_id,
                selection=record.selection.upper(),
                strategy_id=record.strategy_id,
                strategy_version=record.strategy_version,
                status=record.status,
                opened_at=record.opened_at,
                closed_at=record.closed_at,
                stake=Decimal(record.stake),
                quantity=Decimal(record.quantity),
                entry_price=Decimal(record.entry_price),
                entry_fair_probability=record.entry_fair_probability,
                entry_probability_edge=record.entry_probability_edge,
                entry_expected_return=record.entry_expected_return,
                entry_fee_per_contract=record.entry_fee_per_contract,
                entry_source=record.entry_source,
                entry_observed_at=record.entry_observed_at,
                entry_quote_age_seconds=record.entry_quote_age_seconds,
                entry_available_liquidity=record.entry_available_liquidity,
                entry_fees_total=record.entry_fees_total,
                execution_assumption=record.execution_assumption,
                entry_line_source=record.entry_line_source,
                entry_observation_id=record.entry_observation_id,
                entry_audit=record.entry_audit,
                settlement_status=record.settlement_status,
                venue=record.venue,
                fee_basis=record.fee_basis,
                venue_ref=record.venue_ref,
                entry_alternatives=record.entry_alternatives,
                is_simulated=True,
                data_environment=record.data_environment,
            )

        return _get_or_create(self.session, DemoTradeRow, key, build)

    def get(self, demo_trade_id: str) -> DemoTradeRow | None:
        return self.session.get(DemoTradeRow, demo_trade_id)

    def by_paper_key(self, paper_key: str) -> DemoTradeRow | None:
        return self.session.scalar(select(DemoTradeRow).where(DemoTradeRow.paper_key == paper_key))

    def open_for_strategy(self, strategy_id: str) -> list[DemoTradeRow]:
        return list(
            self.session.scalars(
                select(DemoTradeRow)
                .where(
                    DemoTradeRow.strategy_id == strategy_id,
                    DemoTradeRow.status == "open",
                )
                .order_by(DemoTradeRow.opened_at)
            ).all()
        )

    def list(self, filters: TradeFilters, limit: int, offset: int):
        statement = (
            select(DemoTradeRow)
            .join(EventRow, EventRow.event_id == DemoTradeRow.event_id)
            .join(MarketRow, MarketRow.market_id == DemoTradeRow.market_id)
        )
        if filters.environment != "all":
            statement = statement.where(DemoTradeRow.data_environment == filters.environment)
        if filters.status:
            statement = statement.where(DemoTradeRow.status.in_(filters.status))
        if filters.sport:
            statement = statement.where(EventRow.sport == filters.sport)
        if filters.event_id:
            statement = statement.where(DemoTradeRow.event_id == filters.event_id)
        statement = statement.where(trade_strategy_clause(filters.strategy_id, filters.venue))
        if filters.venue and filters.venue != "all":
            statement = statement.where(MarketRow.venue == filters.venue.lower())
        if filters.opened_after:
            statement = statement.where(DemoTradeRow.opened_at >= filters.opened_after)
        if filters.opened_before:
            statement = statement.where(DemoTradeRow.opened_at <= filters.opened_before)
        total = self.session.scalar(
            select(func.count()).select_from(statement.order_by(None).subquery())
        )
        rows = self.session.scalars(
            statement.order_by(DemoTradeRow.opened_at.desc(), DemoTradeRow.demo_trade_id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        return list(rows), int(total or 0)

    def apply_settlement(self, demo_trade_id: str, settlement: TradeSettlement) -> DemoTradeRow:
        row = self.get(demo_trade_id)
        if row is None:
            raise KeyError(demo_trade_id)
        row.status = settlement.result
        row.settlement_price = settlement.settlement_price
        row.payout = settlement.payout
        row.gross_pnl = settlement.gross_pnl
        row.net_pnl = settlement.net_pnl
        row.return_fraction = settlement.return_fraction
        row.closed_at = settlement.closed_at
        row.settlement_status = settlement.settlement_status
        row.settlement_source = settlement.settlement_source
        row.settlement_observed_at = settlement.settlement_observed_at
        row.settlement_note = settlement.settlement_note
        self.session.flush()
        return row
