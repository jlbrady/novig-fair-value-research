import json
from datetime import UTC, datetime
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


def test_rank_candidates_prefers_recent_event_refresh():
    stale = candidate("KXTEST-26SEP17AAA", "MLB", "2026-09-18T01:00:00Z")
    fresh = candidate("KXTEST-26SEP17BBB", "MLB", "2026-09-18T02:00:00Z")
    missing = candidate("KXTEST-26SEP17CCC", "MLB", "2026-09-18T03:00:00Z")
    received = "2026-09-17T23:00:00Z"
    quotes = {
        "MLB": [quote(stale, 400, received), quote(fresh, 20, received)],
    }
    ranked = rank_candidates([stale, fresh, missing], quotes, utc(received), max_markets=2)
    assert [entry["mapping"].kalshi_market_ticker for entry in ranked] == [
        fresh.kalshi_market_ticker,
        stale.kalshi_market_ticker,
        missing.kalshi_market_ticker,
    ]
    assert [entry["selected"] for entry in ranked] == [True, True, False]
    assert ranked[0]["refresh_age_seconds"] == 20
    assert ranked[2]["refresh_age_seconds"] is None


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
        r["reason"] == "CURRENT_EXACT_SOURCE_PAIR_MISSING" for r in summary["mapping_rejections"]
    )
