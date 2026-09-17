import json

import pytest

from nfr.config import Settings
from research import overlap_audit


@pytest.mark.asyncio
async def test_discovery_stops_at_page_budget_without_approvals(tmp_path, monkeypatch):
    monkeypatch.setattr(overlap_audit, "Settings", lambda: Settings(data_dir=tmp_path))
    calls = []

    async def markets(self, **filters):
        calls.append(filters)
        return {
            "markets": [{"ticker": str(len(calls)), "event_ticker": "KXNFLSPREAD-E"}],
            "cursor": "next-" + str(len(calls)),
        }

    monkeypatch.setattr(overlap_audit.KalshiClient, "markets", markets)
    await overlap_audit.audit()
    report = json.loads((tmp_path / "derived/latest_overlap_audit.json").read_text())
    assert len(calls) == report["kalshi_requests"] == 5
    assert report["owls_requests"] == 0
    assert not report["pagination_complete"]
    assert report["approved_mappings"] == 0


@pytest.mark.asyncio
async def test_repeated_cursor_stops_without_claiming_completion(tmp_path, monkeypatch):
    monkeypatch.setattr(overlap_audit, "Settings", lambda: Settings(data_dir=tmp_path))
    calls = []

    async def markets(self, **filters):
        calls.append(filters)
        return {"markets": [], "cursor": "same"}

    monkeypatch.setattr(overlap_audit.KalshiClient, "markets", markets)
    await overlap_audit.audit()
    report = json.loads((tmp_path / "derived/latest_overlap_audit.json").read_text())
    assert len(calls) == 2
    assert not report["pagination_complete"]
    assert "repeated cursor" in report["errors"]
