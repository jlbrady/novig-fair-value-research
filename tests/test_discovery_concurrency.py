"""Kalshi series listings are read concurrently, paced, and still complete (2026-12-05)."""

from __future__ import annotations

import asyncio
import time
from itertools import pairwise

from nfr.budget import RequestBudget
from research import board_census as bc


class FakeKalshi:
    """``pages[ticker]`` = number of pages; each page lists two markets, one inactive."""

    def __init__(self, pages: dict[str, int], delay: float = 0.05):
        self.pages, self.delay = pages, delay
        self.calls: list[tuple[str, str | None, float]] = []
        self.in_flight = self.max_in_flight = 0

    async def markets(self, **params):
        ticker, cursor = params["series_ticker"], params.get("cursor")
        self.calls.append((ticker, cursor, time.monotonic()))
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            await asyncio.sleep(self.delay)
        finally:
            self.in_flight -= 1
        page = int(cursor or 0)
        more = page + 1 < self.pages[ticker]
        return {
            "markets": [
                {"ticker": f"{ticker}-{page}", "status": "active"},
                {"ticker": f"{ticker}-{page}-x", "status": "closed"},
            ],
            "cursor": str(page + 1) if more else "",
        }


def budget(limit: int = 40) -> RequestBudget:
    return RequestBudget({"kalshi_rest": limit}, 600)


async def test_series_are_read_concurrently_but_capped_and_paced():
    fake = FakeKalshi({f"S{i}": 1 for i in range(8)}, delay=0.2)
    started = time.monotonic()
    markets = await bc._discover_markets(
        fake, budget(), [f"S{i}" for i in range(8)], 0, [], [], concurrency=4, spacing=0.05
    )
    elapsed = time.monotonic() - started
    assert fake.max_in_flight == 4
    starts = sorted(t for *_, t in fake.calls)
    assert all(b - a >= 0.045 for a, b in pairwise(starts))
    assert elapsed < 0.9  # sequential at 0.2 s each would take 1.6 s
    assert [m["ticker"] for m in markets] == [f"S{i}-0" for i in range(8)]


async def test_every_cursor_is_followed_and_markets_keep_series_then_page_order():
    fake = FakeKalshi({"A": 3, "B": 1, "C": 2})
    errors = []
    markets = await bc._discover_markets(fake, budget(), ["A", "B", "C"], 0, errors, [])
    assert [m["ticker"] for m in markets] == ["A-0", "A-1", "A-2", "B-0", "C-0", "C-1"]
    assert errors == []
    cursors_for_a = [cursor for ticker, cursor, _ in fake.calls if ticker == "A"]
    assert cursors_for_a == [None, "1", "2"]


async def test_the_page_cap_is_reported():
    fake = FakeKalshi({"A": bc.KALSHI_MAX_PAGES_PER_SERIES + 2})
    errors = []
    markets = await bc._discover_markets(fake, budget(), ["A"], 3, errors, [])
    assert len(markets) == bc.KALSHI_MAX_PAGES_PER_SERIES
    assert errors == [
        {"poll": 3, "series": "A", "error": "Kalshi discovery pagination incomplete: page cap"}
    ]


async def test_further_pages_leave_reads_for_the_settlement_reserve():
    # 6 reads: 2 first pages, then extra pages only while remaining > the reserve (3).
    fake = FakeKalshi({"A": 4, "B": 4})
    errors = []
    limited = budget(6)
    await bc._discover_markets(fake, limited, ["A", "B"], 0, errors, [], concurrency=1)
    assert limited.counts["kalshi_rest"] == 6 - bc.ADAPTIVE_SETTLEMENT_RESERVE
    assert {e["error"] for e in errors} == {"Kalshi discovery pagination incomplete: read budget"}


async def test_a_failed_series_does_not_stop_the_others(monkeypatch):
    monkeypatch.setattr(bc, "KALSHI_DISCOVERY_INTERVAL_SECONDS", 0)
    fake = FakeKalshi({"A": 1, "C": 1})

    async def markets(**params):
        if params["series_ticker"] == "B":
            raise RuntimeError("Kalshi read HTTP 500; response retained")
        return await FakeKalshi.markets(fake, **params)

    fake.markets = markets
    errors = []
    found = await bc._discover_markets(fake, budget(), ["A", "B", "C"], 0, errors, [])
    assert [m["ticker"] for m in found] == ["A-0", "C-0"]
    assert errors and errors[0]["series"] == "B"


async def test_after_a_429_the_rest_of_the_cycle_is_spaced_out(monkeypatch):
    monkeypatch.setattr(bc, "KALSHI_429_RETRY_DELAY_SECONDS", 0)
    monkeypatch.setattr(bc, "KALSHI_DISCOVERY_FALLBACK_SPACING_SECONDS", 0.1)
    fake = FakeKalshi({f"S{i}": 1 for i in range(6)}, delay=0.0)
    first = [True]

    async def markets(**params):
        if params["series_ticker"] == "S0" and first[0]:
            first[0] = False
            raise RuntimeError("Kalshi read HTTP 429; response retained")
        return await FakeKalshi.markets(fake, **params)

    fake.markets = markets
    retries = []
    found = await bc._discover_markets(
        fake, budget(), [f"S{i}" for i in range(6)], 0, [], retries, concurrency=1, spacing=0.001
    )
    assert len(found) == 6 and len(retries) == 1
    starts = sorted(t for *_, t in fake.calls)
    gaps = [b - a for a, b in pairwise(starts)]
    assert min(gaps[-3:]) >= 0.09  # spaced out once the 429 was seen


async def test_by_default_all_pages_run_in_parallel_at_kalshis_20_per_second():
    fake = FakeKalshi({f"S{i}": 1 for i in range(17)}, delay=1.2)
    await bc._discover_markets(fake, budget(), [f"S{i}" for i in range(17)], 0, [], [])
    starts = sorted(t for *_, t in fake.calls)
    gaps = [b - a for a, b in pairwise(starts)]
    assert min(gaps) >= 0.045  # never faster than 20 starts/s
    assert starts[-1] - starts[0] < 16 * 0.05 + 0.2
    assert fake.max_in_flight == 17  # no cap on requests in flight
