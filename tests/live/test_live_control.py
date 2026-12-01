"""The arm switch: OFF by default, audited, fail-safe on bad records."""

from datetime import timedelta

from nfr.live import control
from nfr.persistence import db
from nfr.persistence.models import LiveStateRow
from tests.live.conftest import NOW


def test_a_fresh_store_is_disarmed(live_store):
    with db.session_scope(live_store) as session:
        state = control.read_control(session)
    assert state.armed is False
    assert state.armed_at is None
    assert "never been turned on" in state.reason


def test_arm_then_disarm_is_recorded_in_order(live_store):
    with db.session_scope(live_store) as session:
        armed = control.arm(session, actor="website", note="trial", now=NOW)
    assert armed.armed and armed.armed_at == NOW and armed.armed_by == "website"
    with db.session_scope(live_store) as session:
        assert control.read_control(session).armed
        control.disarm(session, actor="cli", reason="done", now=NOW + timedelta(hours=1))
    with db.session_scope(live_store) as session:
        state = control.read_control(session)
        events = control.recent_events(session)
    assert state.armed is False and state.changed_by == "cli" and state.reason == "done"
    assert [e["action"] for e in events] == ["disarm", "arm"]
    assert events[1]["actor"] == "website" and events[1]["note"] == "trial"


def test_arming_twice_keeps_the_original_arm_time(live_store):
    with db.session_scope(live_store) as session:
        control.arm(session, actor="website", now=NOW)
    with db.session_scope(live_store) as session:
        again = control.arm(session, actor="website", now=NOW + timedelta(minutes=9))
        events = control.recent_events(session)
    assert again.armed_at == NOW
    assert len(events) == 1  # a no-op arm is not a new arm


def test_disarm_is_always_allowed_and_always_audited(live_store):
    with db.session_scope(live_store) as session:
        control.disarm(session, actor="website", reason="belt", now=NOW)
        control.disarm(session, actor="website", reason="braces", now=NOW)
        assert len(control.recent_events(session)) == 2
        assert control.read_control(session).armed is False


def test_automatic_disarm_is_labelled(live_store):
    with db.session_scope(live_store) as session:
        control.arm(session, actor="website", now=NOW)
        control.disarm(session, actor="executor", reason="anomaly", automatic=True, now=NOW)
        assert control.recent_events(session)[0]["action"] == "auto_disarm"


def test_a_corrupt_arm_record_fails_safe(live_store):
    with db.session_scope(live_store) as session:
        session.add(LiveStateRow(key=control.CONTROL_KEY, value={"armed": True, "armed_at": "?"}))
    with db.session_scope(live_store) as session:
        assert control.read_control(session).armed is False


def test_only_a_literal_true_arms(live_store):
    with db.session_scope(live_store) as session:
        session.add(
            LiveStateRow(
                key=control.CONTROL_KEY,
                value={"armed": "true", "armed_at": NOW.isoformat()},
            )
        )
    with db.session_scope(live_store) as session:
        assert control.read_control(session).armed is False


def test_heartbeat_round_trip_and_age(live_store):
    with db.session_scope(live_store) as session:
        assert control.read_heartbeat(session) is None
        control.write_heartbeat(session, {"status": "disarmed"}, now=NOW)
    with db.session_scope(live_store) as session:
        beat = control.read_heartbeat(session)
    assert beat["status"] == "disarmed"
    assert control.heartbeat_age_seconds(beat, NOW + timedelta(seconds=7)) == 7
    assert control.heartbeat_age_seconds(None, NOW) is None
