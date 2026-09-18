"""Effective fee regime for a matched event at a point in time.

Precedence, highest first: the event object's current override fields, a scheduled
event fee change already in force, then the parent series. Only the empirical
resolution lives here; callers decide what to do with an unsupported model.
"""

from datetime import timedelta
from decimal import Decimal, InvalidOperation

from nfr.domain import utc

SUPPORTED_FEE_TYPES = {"quadratic", "quadratic_with_maker_fees"}


def _decimal(value):
    result = Decimal(str(value))
    if not result.is_finite():
        raise InvalidOperation("nonfinite fee multiplier")
    return result


def in_force(change, at):
    """A scheduled change is in force once its effective timestamp has passed."""
    return utc(change["scheduled_ts"]) <= at


def pending_changes(changes, at, horizon_seconds):
    return [
        change
        for change in changes
        if at < utc(change["scheduled_ts"]) <= at + timedelta(seconds=horizon_seconds)
    ]


def resolve_fee_regime(series, event, changes, at):
    """Return ``(fee_type, multiplier)`` for an event at ``at``.

    ``series`` is a ``GET /series/{ticker}`` payload, ``event`` is a
    ``GET /events/{ticker}`` payload or ``None`` when unavailable, and ``changes``
    is the ``event_fee_changes`` list from ``GET /events/fee_changes``.
    ``GET /events/fee_changes`` only lists *scheduled* changes, so a started event
    answers from its own override fields; both paths are applied here because the
    venue moves an MLB-style discount multiplier back to 1 exactly at game start.
    """
    fee_type = series["fee_type"]
    multiplier = _decimal(series["fee_multiplier"])
    applied = sorted(
        (change for change in changes if in_force(change, at)),
        key=lambda change: utc(change["scheduled_ts"]),
    )
    if applied:
        fee_type = applied[-1].get("fee_type_override") or fee_type
        override = applied[-1].get("fee_multiplier_override")
        if override is not None:
            multiplier = _decimal(override)
    if event is not None:
        override = event.get("fee_multiplier_override")
        if override is not None:
            multiplier = _decimal(override)
            fee_type = event.get("fee_type_override") or fee_type
    return fee_type, multiplier


def unsupported_reason(fee_type, multiplier):
    if fee_type not in SUPPORTED_FEE_TYPES:
        return "UNSUPPORTED_FEE_TYPE"
    if not multiplier.is_finite() or multiplier < 0:
        return "UNSUPPORTED_FEE_MULTIPLIER"
    return None
