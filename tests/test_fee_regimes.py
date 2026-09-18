"""Event-level fee overrides: the venue's discount multiplier ends at game start."""

from datetime import UTC, datetime
from decimal import Decimal as D

import pytest

from nfr.fees import pending_changes, resolve_fee_regime, unsupported_reason

SERIES = {"fee_type": "quadratic_with_maker_fees", "fee_multiplier": 0.5}
AT = datetime(2026, 9, 17, 23, 10, tzinfo=UTC)


def scheduled(ts, multiplier, fee_type="quadratic_with_maker_fees"):
    return {
        "event_ticker": "KXMLBGAME-26SEP172138MINLAA",
        "fee_multiplier_override": multiplier,
        "fee_type_override": fee_type,
        "scheduled_ts": ts,
    }


def test_series_applies_before_any_change_is_in_force():
    change = scheduled("2026-09-18T01:38:00Z", 1)
    assert resolve_fee_regime(SERIES, None, [change], AT) == (
        "quadratic_with_maker_fees",
        D("0.5"),
    )


def test_scheduled_change_applies_once_in_force():
    change = scheduled("2026-09-17T23:15:00Z", 1)
    after = datetime(2026, 9, 17, 23, 16, tzinfo=UTC)
    assert resolve_fee_regime(SERIES, None, [change], after) == (
        "quadratic_with_maker_fees",
        D(1),
    )


def test_started_event_override_is_authoritative_when_history_is_empty():
    """A started event's own fields carry the override; fee_changes no longer lists it."""
    event = {"fee_multiplier_override": 1, "fee_type_override": "quadratic_with_maker_fees"}
    assert resolve_fee_regime(SERIES, event, [], AT) == ("quadratic_with_maker_fees", D(1))


def test_latest_applied_change_wins():
    changes = [scheduled("2026-09-17T20:00:00Z", 0.75), scheduled("2026-09-17T23:00:00Z", 1)]
    assert resolve_fee_regime(SERIES, None, changes, AT)[1] == D(1)


def test_event_override_beats_a_later_but_already_applied_change():
    changes = [scheduled("2026-09-17T23:00:00Z", 0.5)]
    event = {"fee_multiplier_override": 1}
    assert resolve_fee_regime(SERIES, event, changes, AT)[1] == D(1)


def test_clearing_override_falls_back_to_the_series():
    event = {"fee_multiplier_override": None, "fee_type_override": None}
    assert resolve_fee_regime(SERIES, event, [], AT)[1] == D("0.5")


@pytest.mark.parametrize(
    ("fee_type", "multiplier", "reason"),
    [
        ("flat", D(1), "UNSUPPORTED_FEE_TYPE"),
        ("quadratic", D(-1), "UNSUPPORTED_FEE_MULTIPLIER"),
        ("quadratic", D(1), None),
    ],
)
def test_unsupported_reason_classifies_rejections(fee_type, multiplier, reason):
    assert unsupported_reason(fee_type, multiplier) == reason


def test_pending_changes_respect_the_horizon():
    soon = scheduled("2026-09-17T23:12:00Z", 1)
    later = scheduled("2026-09-18T01:38:00Z", 1)
    assert pending_changes([soon, later], AT, 240) == [soon]
    assert pending_changes([soon, later], AT, 60) == []
