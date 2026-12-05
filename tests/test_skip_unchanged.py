"""Unchanged repeats are not stored again (owner decision 2026-12-05; nfr.services.record)."""

from __future__ import annotations

from sqlalchemy import select

from nfr.persistence import db
from nfr.persistence.models import ObservationRow
from nfr.services import record
from tests.test_services import scan_row, store  # noqa: F401 - fixture

T0 = "2026-09-18T12:00:00+00:00"


def quiet(minute: int = 0, **overrides) -> dict:
    """A side nobody would trade: robust fair below the ask, game weeks away."""
    row = scan_row(
        received_at=f"2026-09-18T12:{minute:02d}:00+00:00",
        ask="0.4500",
        fair_probability="0.4000",
        robust_fair_probability="0.3900",
        raw_edge="-0.0500",
        net_edge="-0.0700",
        source_age_seconds=str(10 + minute),  # the clock moves every read
    )
    row.update(overrides)
    return row


def stored() -> list[ObservationRow]:
    with db.session_scope() as session:
        return session.scalars(select(ObservationRow).order_by(ObservationRow.observed_at)).all()


def scan(row: dict, skip: bool = True):
    return record.record_scan([row], skip_unchanged=skip)


def test_an_exact_repeat_is_not_stored_and_points_at_the_stored_quote(store):  # noqa: F811
    first = scan(quiet(0))
    second = scan(quiet(1))
    assert first.recorded == 1
    assert second.recorded == 0 and second.unchanged == 1
    outcome = second.outcomes[0]
    assert outcome.status == "unchanged"
    assert outcome.observation_id == first.outcomes[0].observation_id
    assert outcome.market_id == first.outcomes[0].market_id
    assert len(stored()) == 1


def test_without_the_flag_every_row_is_stored_as_before(store):  # noqa: F811
    scan(quiet(0), skip=False)
    scan(quiet(1), skip=False)
    assert len(stored()) == 2


def test_any_change_in_the_quote_is_stored(store):  # noqa: F811
    scan(quiet(0))
    assert scan(quiet(1, ask="0.4600")).recorded == 1  # price
    assert scan(quiet(2, ask="0.4600", ask_size_contracts="400")).recorded == 1  # size
    changed_fair = quiet(3, ask="0.4600", ask_size_contracts="400", fair_probability="0.4100")
    assert scan(changed_fair).recorded == 1
    # Reference detail kept in allowances (here Pinnacle's main line) counts as a change too.
    moved = quiet(
        4,
        ask="0.4600",
        ask_size_contracts="400",
        fair_probability="0.4100",
        main_line="-1.5",
    )
    assert scan(moved).recorded == 1
    assert len(stored()) == 5


def test_a_heartbeat_is_stored_every_five_minutes_of_no_change(store):  # noqa: F811
    statuses = [scan(quiet(minute)).outcomes[0].status for minute in range(11)]
    assert statuses == ["recorded"] + ["unchanged"] * 4 + ["recorded"] + ["unchanged"] * 4 + [
        "recorded"
    ]


def test_a_side_that_could_open_a_paper_position_is_stored_every_read(store):  # noqa: F811
    # Robust fair above the ask: some fee could still leave a positive expected profit.
    tradeable = {"robust_fair_probability": "0.4600"}
    for minute in range(3):
        assert scan(quiet(minute, **tradeable)).recorded == 1
    assert len(stored()) == 3


def test_every_read_is_stored_in_the_last_half_hour_before_the_start(store):  # noqa: F811
    start = {"scheduled_start": "2026-09-18T12:30:00+00:00"}
    scan(quiet(0, **start))
    for minute in range(1, 4):
        assert scan(quiet(minute, **start)).recorded == 1


def test_the_same_read_twice_is_still_reported_as_a_duplicate(store):  # noqa: F811
    scan(quiet(0))
    again = scan(quiet(0))
    assert again.duplicates == 1 and again.unchanged == 0


def test_a_repeat_against_an_older_quote_after_a_change_compares_with_the_newest(store):  # noqa: F811
    scan(quiet(0))
    scan(quiet(1, ask="0.4600"))
    # Back to the first quote: different from the newest stored one, so stored.
    assert scan(quiet(2)).recorded == 1
