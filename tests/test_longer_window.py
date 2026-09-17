import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from research import longer_window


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
