import copy
import json
from decimal import Decimal as D
from pathlib import Path

import pytest

from nfr.config import Risk
from nfr.domain import BookState, utc
from nfr.fair_value import estimate
from nfr.kalshi import Book, SubscriptionBooks
from nfr.providers import normalize
from nfr.sports import profile, verify_start

T = utc("2026-09-17T18:00:00Z")


def event():
    return copy.deepcopy(
        json.loads(Path("tests/fixtures/owls_response.json").read_text())["data"][0]
    )


def test_half_point_totals_and_regulation_soccer():
    e = event()
    e.update(sport_key="soccer", league="England - Premier League")
    e["bookmakers"][0]["markets"] = [
        {
            "key": "totals",
            "last_update": T.isoformat(),
            "outcomes": [
                {"name": "Over", "point": 2.5, "price": -110},
                {"name": "Under", "point": 2.5, "price": -110},
            ],
        }
    ]
    qs, failures = normalize(
        [e], T, T, "raw", profile("EPL"), provider="owls_insight", odds_format="american"
    )
    assert not failures
    assert {q.side for q in qs} == {"OVER", "UNDER"}
    assert qs[0].market.event.rules == "REGULATION_ONLY"
    assert qs[0].market.event.sport == "soccer"
    # No refresh evidence is supplied: it must NOT default to the fresh price timestamp.
    assert not estimate(qs, "OVER", T, Risk()).valid
    e["league"] = "England - Premier League 2 U21"
    assert not normalize([e], T, T, "raw", profile("EPL"))[0]


def test_recent_event_reobservation_separate_from_old_price_change():
    e = event()
    e["freshness"] = {"refreshedAt": int(T.timestamp() * 1000), "stale": False}
    e["bookmakers"][0]["last_update"] = "2026-09-16T18:00:00Z"
    for m in e["bookmakers"][0]["markets"]:
        m["last_update"] = "2026-09-16T18:00:00Z"
    qs, _ = normalize(
        [e], T, T, "raw", profile("NFL"), provider="owls_insight", odds_format="american"
    )
    fair = estimate(qs, "HOME", T, Risk())
    assert fair.valid
    assert qs[0].source_timestamp < qs[0].observed_refresh_timestamp
    e["freshness"]["stale"] = True
    qs, _ = normalize(
        [e], T, T, "raw", profile("NFL"), provider="owls_insight", odds_format="american"
    )
    assert not estimate(qs, "HOME", T, Risk()).valid


@pytest.mark.parametrize("flag", [{"isLive": True}, {"status": "live"}, {"status": "suspended"}])
def test_actual_live_flags_exclude_market(flag):
    e = event()
    e.update(flag)
    assert not normalize([e], T, T, "raw", profile("NFL"))[0]


def snapshot(ticker, seq):
    f = json.loads(Path("tests/fixtures/kalshi_book.json").read_text())
    f["msg"]["market_ticker"] = ticker
    f["seq"] = seq
    return f


def test_subscription_sequence_spans_books_and_control_messages():
    a, b = Book("A"), Book("B")
    router = SubscriptionBooks([a, b])
    router.apply(snapshot("A", 1), T)
    router.apply({"type": "ok", "sid": 1, "seq": 2}, T)
    router.apply(snapshot("B", 3), T)
    delta = {
        "type": "orderbook_delta",
        "sid": 1,
        "seq": 4,
        "msg": {"market_ticker": "A", "side": "no", "price_dollars": ".48", "delta_fp": "-1"},
    }
    router.apply(delta, T)
    assert a.prices("yes")[2] == D(9)
    assert a.state == b.state == BookState.READY
    with pytest.raises(ValueError):
        router.apply(delta, T)
    assert a.state == b.state == BookState.INVALID


def test_gap_in_other_market_invalidates_all_books():
    a, b = Book("A"), Book("B")
    router = SubscriptionBooks([a, b])
    router.apply(snapshot("A", 1), T)
    with pytest.raises(ValueError):
        router.apply(snapshot("B", 3), T)
    assert a.state == b.state == BookState.INVALID


def test_milestone_start_must_match_exactly():
    p = {
        "event_ticker": "EVENT",
        "market": type("Market", (), {"event": type("Event", (), {"scheduled_start": T})}),
    }
    assert verify_start(
        p, {"milestones": [{"related_event_tickers": ["EVENT"], "start_date": T.isoformat()}]}
    )
    assert not verify_start(
        p,
        {
            "milestones": [
                {"related_event_tickers": ["EVENT"], "start_date": "2026-09-17T18:01:00Z"}
            ]
        },
    )


def test_recorded_decision_replay_retains_exact_inputs():
    from nfr.replay import replay, replay_decision
    from nfr.storage import dumps

    original = replay(Path("tests/fixtures/sharp_moves_first.json"))[0]
    encoded = json.loads(dumps(original))
    assert dumps(replay_decision(encoded)) == dumps(original)


def test_conditional_research_mode_cannot_bypass_stale_reference():
    from nfr.replay import replay, replay_decision
    from nfr.storage import dumps

    record = json.loads(dumps(replay(Path("tests/fixtures/stale_external.json"))[-2]))
    record["mapping"]["semantics_validated"] = True
    record["mapping"]["validated"] = False
    record["mapping"]["settlement_review"] = {}
    record["strategy_config"]["research_normal_settlement"] = True
    computed = replay_decision(record)
    assert computed["research_decision"] == "NO_RESEARCH_CANDIDATE"
    assert "STALE_OR_INVALID_REFERENCE_TIMING" in computed["research_reasons"]
    assert computed["decision"] == "NO_TRADE"


def test_normal_settlement_research_is_separate_from_trade_approval():
    from nfr.replay import replay, replay_decision
    from nfr.storage import dumps

    record = json.loads(dumps(replay(Path("tests/fixtures/sharp_moves_first.json"))[0]))
    record["mapping"]["semantics_validated"] = True
    record["mapping"]["validated"] = False
    record["mapping"]["settlement_review"] = {}
    record["strategy_config"]["research_normal_settlement"] = True
    computed = replay_decision(record)
    assert computed["research_decision"] == "CONDITIONAL_RESEARCH_CANDIDATE"
    assert computed["conditional_estimated_net_edge"] > D(".005")
    assert computed["estimated_net_edge"] is None
    assert computed["decision"] == "NO_TRADE"
