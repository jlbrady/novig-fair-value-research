"""Deterministic identity rules (docs/PERSISTENCE_AND_API_SPEC.md §3)."""

from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256


def _digest(*parts: str) -> str:
    return sha256("|".join(parts).encode()).hexdigest()[:32]


def _minute(stamp: datetime) -> str:
    if stamp.tzinfo is None:
        raise ValueError("naive datetime refused")
    return stamp.astimezone(UTC).replace(second=0, microsecond=0).isoformat()


def _decimal_text(value) -> str:
    if value in (None, ""):
        return "-"
    try:
        return str(Decimal(str(value)).normalize())
    except InvalidOperation:
        return str(value).strip()


def event_identity_key(sport, league, scheduled_start, home, away) -> str:
    return "evt:" + _digest(
        str(sport).lower(),
        str(league).upper(),
        _minute(scheduled_start),
        str(home).strip(),
        str(away).strip(),
    )


def market_identity_key(event_id, market_type, period, strike, venue, outcome=None) -> str:
    """``outcome`` separates the three result contracts of one soccer match (nfr.three_way),
    which share event, type, period and (no) strike. It is omitted everywhere else, so every
    existing market keeps its identity."""
    parts = [
        str(event_id),
        str(market_type).upper(),
        str(period).upper(),
        _decimal_text(strike),
        str(venue).lower(),
    ]
    if outcome:
        parts.append("outcome=" + str(outcome).upper())
    return "mkt:" + _digest(*parts)


def opportunity_identity_key(market_id, selection, model_id) -> str:
    return "opp:" + _digest(str(market_id), str(selection).upper(), str(model_id))


def observation_identity_key(
    opportunity_id, observed_at, source, raw_record_id, market_id=None, selection=None
) -> str:
    owner = str(opportunity_id) if opportunity_id else f"{market_id}|{str(selection).upper()}"
    return "obs:" + _digest(
        owner,
        _minute(observed_at)
        if observed_at.second == 0
        else observed_at.astimezone(UTC).isoformat(),
        str(source),
        str(raw_record_id or ""),
    )


def trade_identity_key(opportunity_id, opened_at, strategy_id) -> str:
    return "trd:" + _digest(
        str(opportunity_id), opened_at.astimezone(UTC).isoformat(), str(strategy_id)
    )


def paper_trade_identity_key(paper_key: str) -> str:
    """One automated paper position per explicit strategy key, across polls and restarts."""

    return "trd:" + _digest("paper", str(paper_key))


def public_id(identity_key: str) -> str:
    prefix = {"evt": "evt_", "mkt": "mkt_", "opp": "opp_", "obs": "obs_", "trd": "trd_"}
    return prefix[identity_key[:3]] + identity_key.split(":", 1)[1][:32]
