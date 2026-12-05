"""Mid-cycle Kalshi re-scan against the same Pinnacle quotes (owner request 2026-12-05)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from nfr.domain import Event, Market, Quote
from research import board_census as bc


def pinnacle_quotes(now: datetime) -> list[Quote]:
    event = Event(
        league="NFL",
        scheduled_start=now + timedelta(hours=2),
        home_team="Buffalo Bills",
        away_team="Detroit Lions",
    )
    market = Market(event=event, market_type="MONEY")
    return [
        Quote(
            market=market,
            source="pinnacle",
            provider_event_id="ev-1",
            side=side,
            odds_decimal=Decimal(odds),
            source_timestamp=now,
            received_timestamp=now,
            processed_timestamp=now,
            raw_payload_id="raw-1",
        )
        for side, odds in (("HOME", "1.8"), ("AWAY", "2.1"))
    ]


@pytest.fixture
def cycle(tmp_path, monkeypatch):
    """Fake Owls + Kalshi; records every Kalshi listing read and every Owls read."""

    monkeypatch.chdir(tmp_path)
    reads = {"owls": 0, "kalshi": []}

    class FakeOwls:
        def __init__(self, *args, **kwargs):
            self.last_push_quotes, self.last_failures, self.last_meta = [], [], {}
            self.last_provider_events, self.last_rate_limit, self.last_usable = 1, None, True

        async def record_once(self):
            reads["owls"] += 1
            return pinnacle_quotes(datetime.now(UTC))

    class FakeKalshi:
        def __init__(self, *args, **kwargs):
            self.rate_limits: dict = {}

        async def markets(self, **params):
            reads["kalshi"].append((params["series_ticker"], datetime.now(UTC)))
            return {"markets": [], "cursor": ""}

    monkeypatch.setattr(bc, "OwlsInsight", FakeOwls)
    monkeypatch.setattr(bc, "KalshiClient", FakeKalshi)
    return reads


async def run_cycle(**kwargs):
    return await bc.run(
        leagues=["NFL"], owls_limit=1, rest_limit=80, persist=False, paper=False, **kwargs
    )


async def test_the_rescan_rereads_kalshi_but_not_pinnacle(cycle):
    summary = await run_cycle(kalshi_rescan_at=0.3)
    assert cycle["owls"] == 1
    series = [ticker for ticker, _ in cycle["kalshi"]]
    assert len(series) == 2 and series[0] == series[1]
    phases = summary["phase_seconds"][0]
    assert phases["rescan_kalshi"] >= 0.3
    assert phases["rescan_kalshi"] > phases["done"]
    assert "rescan_scored" in phases and "rescan_done" in phases
    assert summary["kalshi_rescans"] == [{"poll": 0, "kalshi_requests": 1}]


async def test_no_rescan_by_default(cycle):
    summary = await run_cycle()
    assert len(cycle["kalshi"]) == 1
    assert summary["kalshi_rescans"] == []
    assert not any(key.startswith("rescan_") for key in summary["phase_seconds"][0])


async def test_a_late_main_pass_skips_the_rescan(cycle, monkeypatch):
    monkeypatch.setattr(bc, "KALSHI_RESCAN_LATE_SECONDS", -1.0)
    summary = await run_cycle(kalshi_rescan_at=0.0)
    assert len(cycle["kalshi"]) == 1
    [skipped] = summary["kalshi_rescans"]
    assert skipped["poll"] == 0 and skipped["skipped"].startswith("main pass ended at")


def test_the_runner_ceiling_covers_two_kalshi_passes_a_cycle():
    from nfr.runner import AUTHORIZED_LIMITS, DEFAULT_KALSHI_REST_PER_CYCLE

    assert bc.DEFAULT_REST_LIMIT == DEFAULT_KALSHI_REST_PER_CYCLE == 80
    assert AUTHORIZED_LIMITS["kalshi_rest"] == 80 * 360
