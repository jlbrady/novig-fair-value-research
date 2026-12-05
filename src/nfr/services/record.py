"""Record finished scan rows as canonical events, markets, opportunities and observations.

This module is the single handoff from the quantitative layer to the durable store. It adds
no arithmetic that could change a decision: it maps a row that the scan already produced
(``docs/PERSISTENCE_AND_API_SPEC.md`` section 4a) onto the frozen records, and it fails closed
on anything it cannot identify.

Two rules matter more than anything else here:

* an **observation** is an immutable snapshot, appended once and never overwritten;
* an **opportunity** is a logical ``(market, selection, model)`` condition, created only when
  the row shows a positive *raw* edge. "Positive before costs" and "profitable after costs"
  are different questions, and the store has to be able to answer both, so a market that is
  never positive is still recorded as a census observation with no opportunity attached.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from typing import Any, Literal

from pydantic import Field

from nfr import three_way
from nfr.domain import Model
from nfr.persistence import db
from nfr.persistence.records import (
    EventRecord,
    MarketRecord,
    ObservationRecord,
    OpportunityRecord,
)
from nfr.persistence.repositories import (
    EventRepository,
    MarketRepository,
    ObservationRepository,
    OpportunityRepository,
)

DEFAULT_MODEL_ID = "kalshi-fair-value"
DEFAULT_MODEL_VERSION = "kalshi-baseline-v2"
DEFAULT_SOURCE = "owls_insight"
SELECTIONS = frozenset({"HOME", "AWAY", "OVER", "UNDER", "YES", "NO"}) | three_way.SIDES
MARKET_TYPES = frozenset({"MONEY", "SPREAD", "TOTAL"})


class RowOutcome(Model):
    """What happened to one scan row."""

    # "unchanged": an exact repeat of the side's last stored quote, not stored again
    # (``skip_unchanged``); ``observation_id`` is that stored quote's.
    status: Literal["recorded", "duplicate", "rejected", "unchanged"]
    reason: str | None = None
    event_id: str | None = None
    market_id: str | None = None
    opportunity_id: str | None = None
    observation_id: str | None = None
    created_opportunity: bool = False
    persisted: bool = True


class ScanSummary(Model):
    """JSON-safe summary of one recording pass (also what the API's run artifacts carry)."""

    rows: int = 0
    recorded: int = 0
    duplicates: int = 0
    rejected: int = 0
    unchanged: int = 0
    events: int = 0
    markets: int = 0
    opportunities: int = 0
    opportunities_created: int = 0
    observations: int = 0
    environment: str = "live"
    model_id: str = DEFAULT_MODEL_ID
    model_version: str | None = None
    rejections: list[dict] = Field(default_factory=list)
    outcomes: list[RowOutcome] = Field(default_factory=list)


def _text(row: Mapping[str, Any], key: str) -> str | None:
    value = row.get(key)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _decimal(row: Mapping[str, Any], key: str) -> Decimal | None:
    value = row.get(key)
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _aware(value: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp, refusing naive datetimes (they are not persisted)."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _raw_record_id(row: Mapping[str, Any]) -> str:
    payload = json.dumps(dict(row), sort_keys=True, default=str).encode()
    return sha256(payload).hexdigest()


# Unchanged repeats (owner decision 2026-12-05). The runner re-reads every quote once a minute;
# on a full slate ~half of the rows were byte-for-byte repeats of the previous minute, and they
# drove the database growth and much of the runner's CPU. With ``skip_unchanged`` a row is not
# stored again when its quote matches the side's last stored one, unless one of these holds:
# - it could open a paper position (robust fair above the ask: every paper strategy needs
#   robust fair - ask - fee > 0 with fee >= 0), so each entry keeps its own observation;
# - the game starts within CLOSE_WINDOW (closing-line value keeps per-minute resolution);
# - the side's last stored observation is HEARTBEAT old (proof the quote was still there).
# The gaps in between mean "unchanged", not "not quoted".
UNCHANGED_HEARTBEAT = timedelta(minutes=5)
UNCHANGED_CLOSE_WINDOW = timedelta(minutes=30)
# Everything a stored quote says except the clock (observed/ingested time, quote age) and the
# per-read raw record id; derived columns (implied probability, probability edge, expected
# return) follow from these.
_QUOTE_FIELDS = (
    "opportunity_id",
    "source",
    "source_market_id",
    "market_price",
    "market_odds_decimal",
    "fair_probability",
    "raw_edge",
    "net_edge",
    "fee_per_contract",
    "allowances",
    "available_liquidity",
    "evaluated_quantity",
    "decision",
    "research_decision",
    "book_state",
    "data_environment",
)


def unchanged_repeat(
    previous, record: ObservationRecord, *, robust_fair: Decimal | None, start: datetime
) -> bool:
    """True when ``record`` need not be stored: see the rules above (pure)."""

    if previous is None or previous.observed_at >= record.observed_at:
        return False  # first quote, or the same read again (the insert reports a duplicate)
    if robust_fair is not None and robust_fair > Decimal(record.market_price):
        return False
    if start - record.observed_at <= UNCHANGED_CLOSE_WINDOW:
        return False
    if record.observed_at - previous.observed_at >= UNCHANGED_HEARTBEAT:
        return False
    for field in _QUOTE_FIELDS:
        old, new = getattr(previous, field), getattr(record, field)
        if field == "allowances":
            old, new = dict(old or {}), dict(new or {})
        elif isinstance(new, (int, float)) and not isinstance(new, bool):
            new = Decimal(str(new))
        if old != new:
            return False
    return True


def record_row(
    row: Mapping[str, Any],
    *,
    session,
    model_id: str = DEFAULT_MODEL_ID,
    model_version: str | None = None,
    environment: str = "live",
    skip_unchanged: bool = False,
) -> RowOutcome:
    """Persist one finished scan row; return what happened to it."""
    version = model_version or DEFAULT_MODEL_VERSION
    # Kalshi rows (no "venue" key) take exactly the path they always have. Paper-only venues
    # (docs/VENUE_VERIFICATION_NOVIG_PROPHETX.md) carry "venue" and "venue_ticker".
    venue = (_text(row, "venue") or "kalshi").lower()
    is_kalshi = venue == "kalshi"
    ticker = _text(row, "kalshi_ticker") if is_kalshi else _text(row, "venue_ticker")
    home = _text(row, "home_team")
    away = _text(row, "away_team")
    start = _aware(row.get("scheduled_start"))
    selection = (_text(row, "side") or "").upper()

    # Fail closed on identity: an unidentifiable row is counted, never stored with invented
    # participants or a ticker-abbreviation guess.
    def reject(reason: str) -> RowOutcome:
        return RowOutcome(status="rejected", reason=reason, persisted=False)

    if ticker is None:
        return reject("MISSING_VENUE_TICKER")
    if home is None or away is None or home == away:
        return reject("MISSING_PARTICIPANTS")
    if start is None:
        return reject("MISSING_OR_NAIVE_SCHEDULED_START")
    if selection not in SELECTIONS:
        return reject("UNKNOWN_SELECTION")
    market_type = (_text(row, "market_type") or "MONEY").upper()
    if market_type not in MARKET_TYPES:
        return reject("UNKNOWN_MARKET_TYPE")
    market_price = _decimal(row, "ask")
    if market_price is None or not (0 < market_price < 1):
        return reject("NO_EXECUTABLE_PRICE")

    # A *missing* receipt time may default to now (some callers hand over a finished row), but
    # a present-and-naive (or unparseable) one is a caller defect: substituting "now" would
    # silently move the observation on the time axis, so the row fails closed instead.
    raw_received_at = row.get("received_at")
    if raw_received_at in (None, ""):
        observed_at = datetime.now(UTC)
    else:
        observed_at = _aware(raw_received_at)
        if observed_at is None:
            return reject("MISSING_OR_NAIVE_RECEIVED_AT")
    # An explicit ingestion time is honoured so a deterministic dataset (the integration
    # fixtures) can be byte-stable; a present-but-naive value still fails closed.
    raw_ingested_at = row.get("ingested_at")
    if raw_ingested_at in (None, ""):
        ingested_at = datetime.now(UTC)
    else:
        ingested_at = _aware(raw_ingested_at)
        if ingested_at is None:
            return reject("MISSING_OR_NAIVE_INGESTED_AT")
    environment = str(row.get("data_environment") or environment)
    raw_edge = _decimal(row, "raw_edge")
    net_edge = _decimal(row, "net_edge")
    fair_probability = _decimal(row, "fair_probability")
    period = _text(row, "period") or "FULL_GAME"
    strike = _text(row, "strike")
    sport = _text(row, "sport") or "americanfootball"
    league = _text(row, "league") or "UNKNOWN"

    event_row = EventRepository(session).upsert(
        EventRecord(
            sport=sport,
            league=league,
            home_participant=home,
            away_participant=away,
            scheduled_start=start,
            display_name=f"{away} at {home}",
            state="scheduled" if start > ingested_at else "live",
            provider_refs={
                key: value
                for key, value in (
                    {
                        "kalshi_event_ticker": _text(row, "kalshi_event_ticker"),
                        "kalshi_series_ticker": _text(row, "series_ticker"),
                        "event_rules": _text(row, "event_rules"),
                        "settlement_supported": row.get("settlement_supported"),
                        "settlement_policy": _text(row, "settlement_policy"),
                        "settlement_gap": _text(row, "settlement_gap"),
                    }
                    if is_kalshi
                    # A venue row shares the event with Kalshi; it only adds its own reference.
                    else {f"{venue}_event_id": _text(row, "venue_event_ticker")}
                ).items()
                if value is not None
            },
            data_environment=environment,
        )
    )
    market_row = MarketRepository(session).upsert(
        MarketRecord(
            event_id=event_row.event_id,
            market_type=market_type,
            period=period,
            strike=strike,
            is_live=bool(row.get("is_live", False)),
            venue=venue,
            venue_ticker=ticker,
            venue_event_ticker=_text(
                row, "kalshi_event_ticker" if is_kalshi else "venue_event_ticker"
            ),
            yes_side=_text(row, "yes_side"),
            outcome=(
                (_text(row, "yes_side") or "").upper() or None
                if market_type == "MONEY" and three_way.is_three_way_league(league)
                else None
            ),
            data_environment=environment,
        )
    )

    opportunities = OpportunityRepository(session)
    opportunity_id: str | None = None
    created_opportunity = False
    # An opportunity needs a usable reference: an invalid one (one-sided or incoherent
    # Pinnacle pair) prices the side at a placeholder 0.5 and would show a fake edge.
    qualifying = raw_edge is not None and raw_edge > 0 and row.get("fair_valid") is True
    if qualifying:
        status = "active" if start > ingested_at else "event_started"
        opportunity_row, created_opportunity = opportunities.upsert(
            OpportunityRecord(
                event_id=event_row.event_id,
                market_id=market_row.market_id,
                selection=selection,
                model_id=model_id,
                model_version=version,
                first_detected_at=observed_at,
                last_detected_at=observed_at,
                last_qualifying_at=observed_at,
                current_status=status,
                data_environment=environment,
            )
        )
        opportunity_id = opportunity_row.opportunity_id
    else:
        existing = opportunities.find(market_row.market_id, selection, model_id)
        opportunity_id = existing.opportunity_id if existing is not None else None
        # Spec section 1: current_status is active "while the latest observation's raw edge is
        # positive and the event has not started, otherwise expired / event_started". A row that
        # no longer shows a positive raw edge must therefore move an *active* opportunity out of
        # active instead of leaving it stranded there until the silence sweep runs. Terminal or
        # already-transitioned states are never rewritten.
        if existing is not None and existing.current_status == "active":
            opportunities.set_status(
                existing.opportunity_id,
                # Same clock convention as the qualifying branch above and the event state set
                # earlier in this function: compare the start against ingestion time.
                "event_started" if start <= ingested_at else "expired",
                observed_at,
            )

    probability_edge = fair_probability - market_price if fair_probability is not None else None
    allowances = {
        key: str(row[key])
        for key in (
            "allowance",
            "uncertainty",
            "fee_multiplier",
            "event_rules",
            "settlement_supported",
            "settlement_policy",
            "settlement_gap",
            # Scoring provenance (v2): which definition produced net_edge, whether the
            # reference was Pinnacle's main or an alternate line, and the allowance diagnostic.
            "scoring_version",
            "line_source",
            # Pinnacle's main line at the same read (nfr.trade_close line move).
            "main_line",
            "allowance_adjusted_edge",
            "robust_fair_probability",
        )
        if row.get(key) is not None
    }
    if row.get("fair_valid") is not None:
        allowances["fair_valid"] = bool(row.get("fair_valid"))
    if isinstance(row.get("devig_probabilities"), dict):
        allowances["devig_probabilities"] = {
            str(key): str(value) for key, value in row["devig_probabilities"].items()
        }
    if row.get("fair_reason"):
        allowances["fair_reason"] = str(row["fair_reason"])

    observations = ObservationRepository(session)
    record = ObservationRecord(
        market_id=market_row.market_id,
        selection=selection,
        opportunity_id=opportunity_id,
        observed_at=observed_at,
        ingested_at=ingested_at,
        source=_text(row, "source") or DEFAULT_SOURCE,
        market_price=market_price,
        market_implied_probability=market_price,
        market_odds_decimal=_decimal(row, "market_odds_decimal"),
        fair_price=fair_probability,
        fair_probability=fair_probability,
        probability_edge=probability_edge,
        expected_return=net_edge,
        raw_edge=raw_edge,
        net_edge=net_edge,
        fee_per_contract=_decimal(row, "fee_per_contract"),
        allowances=allowances,
        available_liquidity=_decimal(row, "ask_size_contracts"),
        evaluated_quantity=_decimal(row, "evaluated_quantity"),
        decision=_text(row, "decision"),
        research_decision=_text(row, "research_decision"),
        quote_age_seconds=_decimal(row, "source_age_seconds"),
        book_state=_text(row, "book_state"),
        source_market_id=ticker,
        raw_record_id=_raw_record_id(row),
        data_environment=environment,
    )
    if skip_unchanged:
        previous = observations.latest_for_side(market_row.market_id, selection)
        if unchanged_repeat(
            previous, record, robust_fair=_decimal(row, "robust_fair_probability"), start=start
        ):
            return RowOutcome(
                status="unchanged",
                event_id=event_row.event_id,
                market_id=market_row.market_id,
                opportunity_id=opportunity_id,
                observation_id=previous.observation_id,
                created_opportunity=created_opportunity,
            )
    observation_row, created = observations.insert(record)
    return RowOutcome(
        status="recorded" if created else "duplicate",
        event_id=event_row.event_id,
        market_id=market_row.market_id,
        opportunity_id=opportunity_id,
        observation_id=observation_row.observation_id,
        created_opportunity=created_opportunity,
    )


def _scan(
    rows: Iterable[Mapping[str, Any]],
    session,
    *,
    model_id: str,
    model_version: str | None,
    environment: str,
    skip_unchanged: bool = False,
) -> ScanSummary:
    outcomes: list[RowOutcome] = []
    rejections: list[dict] = []
    recorded = duplicates = rejected = unchanged = created_opportunities = 0
    events: set[str] = set()
    markets: set[str] = set()
    opportunities: set[str] = set()
    for row in rows:
        outcome = record_row(
            row,
            session=session,
            model_id=model_id,
            model_version=model_version,
            environment=environment,
            skip_unchanged=skip_unchanged,
        )
        outcomes.append(outcome)
        if outcome.status == "recorded":
            recorded += 1
        elif outcome.status == "duplicate":
            duplicates += 1
        elif outcome.status == "unchanged":
            unchanged += 1
        else:
            rejected += 1
            rejections.append({"reason": outcome.reason, "row": _row_label(row)})
        if outcome.event_id:
            events.add(outcome.event_id)
        if outcome.market_id:
            markets.add(outcome.market_id)
        if outcome.opportunity_id:
            opportunities.add(outcome.opportunity_id)
            if outcome.created_opportunity:
                created_opportunities += 1
    return ScanSummary(
        rows=len(outcomes),
        recorded=recorded,
        duplicates=duplicates,
        rejected=rejected,
        unchanged=unchanged,
        events=len(events),
        markets=len(markets),
        opportunities=len(opportunities),
        opportunities_created=created_opportunities,
        observations=recorded,
        environment=environment,
        model_id=model_id,
        model_version=model_version or DEFAULT_MODEL_VERSION,
        rejections=rejections,
        outcomes=outcomes,
    )


def _row_label(row: Mapping[str, Any]) -> dict:
    return {
        key: row.get(key)
        for key in ("kalshi_ticker", "side", "received_at", "raw_edge", "ask")
        if row.get(key) is not None
    }


def record_scan(
    rows: Iterable[Mapping[str, Any]],
    *,
    session=None,
    model_id: str = DEFAULT_MODEL_ID,
    model_version: str | None = None,
    environment: str = "live",
    skip_unchanged: bool = False,
) -> ScanSummary:
    """Record a whole finished scan; idempotent for identical rows. ``skip_unchanged``: see
    :func:`unchanged_repeat` (the runner sets it; every other caller stores every row)."""
    if session is not None:
        return _scan(
            rows,
            session,
            model_id=model_id,
            model_version=model_version,
            environment=environment,
            skip_unchanged=skip_unchanged,
        )
    with db.session_scope() as scoped:
        return _scan(
            rows,
            scoped,
            model_id=model_id,
            model_version=model_version,
            environment=environment,
            skip_unchanged=skip_unchanged,
        )


def expire_silent_opportunities(
    now: datetime,
    max_silence_seconds: int,
    *,
    session=None,
) -> int:
    """Mark opportunities that stopped being observed as ``expired`` (never deleted).

    An opportunity whose event has already started becomes ``event_started`` instead; the
    distinction is what lets the API answer "was this live when we stopped seeing it?".
    An active opportunity whose event has started is transitioned even if it was observed
    recently: the opportunities are pregame, so none can still be active after the start.
    """
    from sqlalchemy import or_, select

    from nfr.persistence.models import EventRow, OpportunityRow

    if now.tzinfo is None:
        raise ValueError("naive datetime refused")
    cutoff = now - timedelta(seconds=max_silence_seconds)

    def run(scoped) -> int:
        rows = scoped.scalars(
            select(OpportunityRow)
            .join(EventRow, EventRow.event_id == OpportunityRow.event_id)
            .where(
                OpportunityRow.current_status == "active",
                or_(OpportunityRow.last_detected_at < cutoff, EventRow.scheduled_start <= now),
            )
        ).all()
        changed = 0
        for row in rows:
            event = scoped.get(EventRow, row.event_id)
            row.current_status = (
                "event_started" if event is not None and event.scheduled_start <= now else "expired"
            )
            changed += 1
        scoped.flush()
        return changed

    if session is not None:
        return run(session)
    with db.session_scope() as scoped:
        return run(scoped)
