import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from nfr.domain import Mapping, Quote, utc
from nfr.kalshi import Book
from nfr.storage import dumps
from research import longer_window
from research.longer_window import rank_candidates, triggers_scoring


def candidate(ticker, league, start, market_type="MONEY", strike=None):
    return Mapping.model_validate(
        {
            "kalshi_event_ticker": ticker.rsplit("-", 1)[0],
            "kalshi_market_ticker": ticker,
            "kalshi_series_ticker": "KXTEST",
            "market": {
                "event": {
                    "sport": "baseball",
                    "league": league,
                    "home_team": "Home",
                    "away_team": "Away",
                    "scheduled_start": start,
                    "period": "FULL_GAME",
                    "rules": "INCLUDING_EXTRA_INNINGS",
                },
                "market_type": market_type,
                "participant_id": None,
                "period": "FULL_GAME",
                "strike": strike,
            },
            "yes_side": "HOME",
            "version": "kalshi-reviewed-v2",
            "semantics_validated": True,
            "validated": False,
            "rules_hash": "0" * 64,
            "reason": "test fixture",
        }
    )


def quote(mapping, refresh_age_seconds, received, side="HOME"):
    return Quote.model_validate(
        {
            "provider": "owls_insight",
            "source": "pinnacle",
            "provider_event_id": "event",
            "provider_market_id": "moneyline",
            "market": mapping.market.model_dump(mode="json"),
            "side": side,
            "odds_decimal": "2.0",
            "raw_odds": "100",
            "odds_format": "american",
            "status": "OPEN",
            "is_live": False,
            "source_timestamp": received,
            "received_timestamp": received,
            "processed_timestamp": received,
            "raw_payload_id": "payload",
            "freshness_basis": "provider_event_refresh",
            "observed_refresh_timestamp": (
                utc(received) - __import__("datetime").timedelta(seconds=refresh_age_seconds)
            ).isoformat(),
        }
    )


def test_rank_candidates_orders_by_pair_then_time_to_start():
    stale = candidate("KXTEST-26SEP17AAA", "MLB", "2026-09-18T01:00:00Z")
    fresh = candidate("KXTEST-26SEP17BBB", "MLB", "2026-09-18T02:00:00Z")
    missing = candidate("KXTEST-26SEP17CCC", "MLB", "2026-09-18T03:00:00Z")
    received = "2026-09-17T23:00:00Z"
    quotes = {
        "MLB": [quote(stale, 400, received), quote(fresh, 20, received)],
    }
    ranked = rank_candidates([stale, fresh, missing], quotes, utc(received), max_markets=2)
    assert [entry["mapping"].kalshi_market_ticker for entry in ranked] == [
        stale.kalshi_market_ticker,
        fresh.kalshi_market_ticker,
        missing.kalshi_market_ticker,
    ]
    assert [entry["selected"] for entry in ranked] == [True, True, False]
    assert ranked[0]["refresh_age_seconds"] == 400
    assert ranked[2]["refresh_age_seconds"] is None
    assert ranked[2]["selection_reason"] == "MISSING_SOURCE_PAIR"


def test_rank_candidates_applies_selection_policy_when_supplied():
    fresh = candidate("KXTEST-26SEP17AAA", "MLB", "2026-09-18T01:00:00Z")
    stale = candidate("KXTEST-26SEP17BBB", "MLB", "2026-09-18T02:00:00Z")
    received = "2026-09-17T23:00:00Z"
    quotes = {"MLB": [quote(fresh, 20, received), quote(stale, 4000, received)]}
    ranked = rank_candidates([stale, fresh], quotes, utc(received), 2, max_refresh_age=120)
    assert ranked[0]["selected"] is True
    assert ranked[0]["selection_reason"] == "INSIDE_SELECTION_POLICY"
    assert ranked[1]["selected"] is False
    assert ranked[1]["selection_reason"] == "OUTSIDE_SELECTION_POLICY"


def test_rank_candidates_watches_frozen_refresh_inside_time_window():
    """A quiet near-term market must still be watched: its price moves only when the
    refresh clock reactivates, so a strict refresh-age selection misses the move."""
    near = candidate("KXTEST-26SEP17AAA", "MLB", "2026-09-17T23:30:00Z")
    far = candidate("KXTEST-26SEP19BBB", "MLB", "2026-09-19T11:30:00Z")
    received = "2026-09-17T23:00:00Z"
    quotes = {"MLB": [quote(near, 4000, received), quote(far, 5, received)]}
    ranked = rank_candidates(
        [far, near], quotes, utc(received), 1, None, max_time_to_start_seconds=10800
    )
    assert ranked[0]["mapping"].kalshi_market_ticker == near.kalshi_market_ticker
    assert ranked[0]["selected"] is True
    assert ranked[1]["selected"] is False
    assert ranked[1]["selection_reason"] == "OUTSIDE_SELECTION_WINDOW"


@pytest.mark.asyncio
async def test_stale_only_candidates_stop_without_opening_socket(tmp_path, monkeypatch):
    """A stale or absent source must not be replaced by watching a hopeless market."""

    class FixedTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 9, 17, 22, tzinfo=UTC)

    monkeypatch.setattr(longer_window, "datetime", FixedTime)
    settings = SimpleNamespace(
        data_dir=tmp_path, owls_insight_api_key=SimpleNamespace(get_secret_value=lambda: "test")
    )
    monkeypatch.setattr(longer_window, "Settings", lambda: settings)
    prior = json.loads((Path(__file__).parents[1] / "config/research_mappings.json").read_text())
    nfl = Mapping.model_validate(
        next(
            item["mapping"]
            for item in prior["mappings"]
            if item["mapping"]["kalshi_series_ticker"] == "KXNFLSPREAD"
        )
    )

    class StaleSource:
        def __init__(self, *args):
            pass

        async def record_once(self):
            return [
                quote(nfl, 4000, "2026-09-17T21:59:00Z", side="HOME"),
                quote(nfl, 4000, "2026-09-17T21:59:00Z", side="AWAY"),
            ]

    monkeypatch.setattr(longer_window, "OwlsInsight", StaleSource)

    class FakeClient:
        def __init__(self, http, *args):
            self.http = http

        async def get(self, route):
            assert route == "/series/fee_changes"
            for hook in self.http.event_hooks["request"]:
                await hook(SimpleNamespace(method="GET"))
            return {"series_fee_change_arr": []}

        async def stream(self, *args, **kwargs):
            pytest.fail("stale-only candidates must not open a socket")

    monkeypatch.setattr(longer_window, "KalshiClient", FakeClient)
    # A one-hour watch window excludes the 2.25h-out candidate entirely: the run stops
    # instead of falling back to a market that cannot produce a usable reference.
    await longer_window.record(
        prefer_fresh=True, selection_wait_seconds=0.0, max_time_to_start_seconds=3600
    )
    summary = json.loads((tmp_path / "derived/latest_longer_window.json").read_text())
    assert summary["stop_reason"] == "NO_CANDIDATE_INSIDE_SELECTION_POLICY"
    assert summary["decision_observations"] == 0
    assert all(not entry["selected"] for entry in summary["candidate_ranking"])
    reasons = {entry["selection_reason"] for entry in summary["candidate_ranking"]}
    assert reasons & {"OUTSIDE_SELECTION_WINDOW", "OUTSIDE_SELECTION_POLICY"}


def test_recorder_summary_shape_serializes_with_models_and_datetimes():
    """Guards the post-capture persistence failure that required manual recovery."""
    mapping = candidate("KXTEST-26SEP17AAA", "MLB", "2026-09-18T01:00:00Z")
    received = "2026-09-17T23:00:00Z"
    summary = {
        "mappings": [mapping.model_dump(mode="json")],
        "started_at": utc(received),
        "completed_at": utc(received),
        "frames": {"orderbook_delta": 1},
        "source_observations": [
            {
                "received_at": utc(received).isoformat(),
                "ticker": mapping.kalshi_market_ticker,
                "quotes": [quote(mapping, 5, received).model_dump(mode="json")],
                "exact_market_present": True,
            }
        ],
    }
    assert json.loads(dumps(summary))["mappings"][0]["kalshi_market_ticker"] == (
        mapping.kalshi_market_ticker
    )


def test_book_records_is_a_property_not_a_callable():
    assert isinstance(Book.records, property)


def test_global_lifecycle_stream_does_not_trigger_scoring():
    """market_lifecycle_v2 is exchange-wide; unrelated markets must not create rows."""
    selected = {"KXMLBGAME-26SEP171915PHINYM-NYM"}
    events = {"KXMLBGAME-26SEP171915PHINYM"}
    unrelated = {
        "type": "market_lifecycle_v2",
        "sid": 2,
        "seq": 7,
        "msg": {"market_ticker": "KXBTCD-26SEP1719-T66099.99"},
    }
    relevant_market = {
        "type": "market_lifecycle_v2",
        "sid": 2,
        "seq": 8,
        "msg": {"market_ticker": "KXMLBGAME-26SEP171915PHINYM-NYM"},
    }
    relevant_event = {
        "type": "event_lifecycle",
        "sid": 2,
        "seq": 9,
        "msg": {"event_ticker": "KXMLBGAME-26SEP171915PHINYM"},
    }
    delta = {
        "type": "orderbook_delta",
        "sid": 1,
        "seq": 4,
        "msg": {"market_ticker": "KXMLBGAME-26SEP171915PHINYM-NYM"},
    }
    assert not triggers_scoring(unrelated, selected, events)
    assert not triggers_scoring({"type": "subscribed", "id": 2}, selected, events)
    assert triggers_scoring(relevant_market, selected, events)
    assert triggers_scoring(relevant_event, selected, events)
    assert triggers_scoring(delta, selected, events)


@pytest.mark.asyncio
async def test_missing_current_pairs_persist_rejections_without_opening_socket(
    tmp_path, monkeypatch
):
    class FixedTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 9, 17, 22, tzinfo=UTC)

    monkeypatch.setattr(longer_window, "datetime", FixedTime)
    settings = SimpleNamespace(
        data_dir=tmp_path, owls_insight_api_key=SimpleNamespace(get_secret_value=lambda: "test")
    )
    monkeypatch.setattr(longer_window, "Settings", lambda: settings)

    class EmptySource:
        def __init__(self, *args):
            pass

        async def record_once(self):
            return []

    monkeypatch.setattr(longer_window, "OwlsInsight", EmptySource)

    class FakeClient:
        def __init__(self, http, *args):
            self.http = http

        async def get(self, route):
            assert route == "/series/fee_changes"
            for hook in self.http.event_hooks["request"]:
                await hook(SimpleNamespace(method="GET"))
            return {"series_fee_change_arr": []}

        async def stream(self, *args, **kwargs):
            pytest.fail("no exact current pairs must mean no socket")

    monkeypatch.setattr(longer_window, "KalshiClient", FakeClient)
    await longer_window.record()
    summary = json.loads((tmp_path / "derived/latest_longer_window.json").read_text())
    assert summary["stop_reason"] == "NO_REVALIDATED_EXACT_MAPPINGS"
    assert summary["decision_observations"] == 0
    assert summary["request_attempts"]["owls"] <= 4
    assert summary["request_attempts"]["kalshi_rest"] == 1
    assert summary["mapping_rejections"]
    assert all(
        r["reason"] in {"MISSING_SOURCE_PAIR", "CURRENT_EXACT_SOURCE_PAIR_MISSING"}
        for r in summary["mapping_rejections"]
    )
