"""Venue price snapshots read by the executor (latency, 2026-12-03).

Novig: one signed read of the whole board when the runner asks (once a cycle) and at least
every 30 s (the key's own ``read`` allowance instead of the per-IP public catalog). ProphetX: game lists reused for 5 min, prices re-read
continuously across leagues, each event stamped with its own read time, paced per endpoint.
"""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from nfr.config import Risk
from nfr.safety import LiveTradingDisabled
from nfr.venues.fees import load_venue_fees
from nfr.venues.novig import (
    BOARD_EVENTS_EVERY_SECONDS,
    BOARD_MAX_PAGES,
    CATALOG_EVENTS_PATH,
    CATALOG_MARKETS_PATH,
    SNAPSHOT_MAX_AGE_SECONDS,
    SNAPSHOT_MAX_AHEAD_SECONDS,
    NovigBoard,
    NovigClient,
    NovigReadError,
    NovigSigner,
    board_loop,
    read_board,
    request_board,
    request_stamp,
    wait_for_board,
    write_board,
)
from research.venue_census import novig_board_collect, novig_rows
from tests.venues.test_venue_census import FIXTURE, NOW, canonical, kalshi_row, pairs_for

RISK = Risk(reference_max_age_seconds=120)


@pytest.fixture
def store(tmp_path, monkeypatch):
    from nfr.persistence import db

    url = f"sqlite:///{tmp_path / 'snapshots.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    db.init_db(url)
    return url


def _verify(key, headers, method, path, query):
    stamp = headers["Novig-Timestamp"]
    canonical = "\n".join(["NOVIG-V3", stamp, method, path, query, sha256(b"").hexdigest()])
    key.public_key().verify(base64.b64decode(headers["Novig-Signature"]), canonical.encode())


# -- signed reads with a query --------------------------------------------------------------


def test_the_management_signer_signs_the_canonical_query():
    key = Ed25519PrivateKey.generate()
    signer = NovigSigner("kid", key)
    headers = signer.headers("GET", CATALOG_MARKETS_PATH, query="marketType=MONEY&league=NBA")
    _verify(key, headers, "GET", CATALOG_MARKETS_PATH, "league=NBA&marketType=MONEY")  # sorted
    _verify(key, signer.headers("GET", "/v3/limits"), "GET", "/v3/limits", "")  # unchanged
    with pytest.raises(ValueError):
        signer.headers("GET", CATALOG_MARKETS_PATH + "?league=NBA")
    with pytest.raises(LiveTradingDisabled):  # still GET only (nfr.safety.assert_novig_read)
        signer.headers("POST", "/v3/orders")


async def test_a_signed_read_sends_exactly_the_query_it_signed():
    key = Ed25519PrivateKey.generate()
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"items": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = NovigClient(http, None, NovigSigner("kid", key), api_base="https://api.example")
        await client.get(
            CATALOG_MARKETS_PATH,
            {"league": "NBA,NFL", "marketType": "MONEY,SPREAD", "after": None},
            signed=True,
            record=False,
        )
    request = seen[0]
    query = request.url.query.decode()
    assert "after" not in query
    _verify(key, request.headers, "GET", CATALOG_MARKETS_PATH, query)


# -- the board ------------------------------------------------------------------------------


class FakeCatalog:
    """Answers the two signed catalog routes; the markets route in two pages."""

    def __init__(self, events, markets):
        self.events, self.markets, self.calls = events, markets, []

    async def get(self, route, params=None, *, signed=False, record=True):
        self.calls.append((route, dict(params or {}), signed, record))
        if route == CATALOG_EVENTS_PATH:
            return {"items": self.events, "next": None}
        if params.get("after") is None:
            return {"items": self.markets[:1], "next": "page2"}
        return {"items": self.markets[1:], "next": None}


class EndlessCatalog(FakeCatalog):
    async def get(self, route, params=None, *, signed=False, record=True):
        self.calls.append((route, dict(params or {}), signed, record))
        return {"items": self.markets[:1], "next": "more"}


async def test_a_board_with_more_pages_than_the_cap_raises_rather_than_dropping_markets():
    events, markets = board_inputs()
    catalog = EndlessCatalog(events, markets)
    with pytest.raises(NovigReadError, match="more than"):
        await NovigBoard(catalog, ["NFL"]).snapshot(now=NOW)
    assert len(catalog.calls) == BOARD_MAX_PAGES  # the events route, capped too


def board_inputs():
    event = FIXTURE["event"]
    started = {**event, "eventId": "started", "startsTs": int(NOW.timestamp() * 1000) - 60_000}
    return [event, started], FIXTURE["markets"]


async def test_the_board_reads_every_league_in_signed_pages_and_reuses_the_game_list():
    events, markets = board_inputs()
    catalog = FakeCatalog(events, markets)
    board = NovigBoard(catalog, ["NFL", "NBA", "NFL"])
    data = await board.snapshot(now=NOW)
    routes = [c[0] for c in catalog.calls]
    assert routes == [CATALOG_EVENTS_PATH, CATALOG_MARKETS_PATH, CATALOG_MARKETS_PATH]
    assert all(signed and not record for _, _, signed, record in catalog.calls)  # never archived
    params = catalog.calls[1][1]
    assert params["league"] == "NBA,NFL" and params["marketType"] == "MONEY,SPREAD,TOTAL"
    assert params["eventStatus"] == "OPEN_PREGAME"
    assert [e["eventId"] for e in data["events"]] == [FIXTURE["event"]["eventId"]]  # not started
    stored = data["markets_by_event"][str(FIXTURE["event"]["eventId"])]
    assert len(stored) == len(markets)
    assert not any(k in m for m in stored for k in ("volume", "openInterest", "voids"))

    catalog.calls.clear()
    await board.snapshot(now=NOW + timedelta(seconds=BOARD_EVENTS_EVERY_SECONDS - 1))
    assert [c[0] for c in catalog.calls] == [CATALOG_MARKETS_PATH, CATALOG_MARKETS_PATH]
    catalog.calls.clear()
    await board.snapshot(now=NOW + timedelta(seconds=BOARD_EVENTS_EVERY_SECONDS))
    assert catalog.calls[0][0] == CATALOG_EVENTS_PATH


def test_the_board_file_is_used_only_while_fresh(tmp_path):
    path = tmp_path / "novig_snapshot.json"
    write_board({"fetched_at": NOW.isoformat(), "events": [], "markets_by_event": {}}, path)
    assert read_board(path, now=NOW + timedelta(seconds=SNAPSHOT_MAX_AGE_SECONDS)) is not None
    assert read_board(path, now=NOW + timedelta(seconds=SNAPSHOT_MAX_AGE_SECONDS + 1)) is None
    assert read_board(tmp_path / "missing.json", now=NOW) is None
    # Production 2026-12-04: the executor's board is often a
    # moment newer than the runner's scan time. That board is fresher, not invalid.
    assert read_board(path, now=NOW - timedelta(seconds=1)) is not None
    assert read_board(path, now=NOW - timedelta(seconds=SNAPSHOT_MAX_AHEAD_SECONDS)) is not None
    assert read_board(path, now=NOW - timedelta(seconds=SNAPSHOT_MAX_AHEAD_SECONDS + 1)) is None
    assert not list(tmp_path.glob("*.tmp"))


def board(fetched_at):
    return {
        "fetched_at": fetched_at.isoformat(),
        "events": [FIXTURE["event"]],
        "markets_by_event": {str(FIXTURE["event"]["eventId"]): FIXTURE["markets"]},
    }


def test_rows_from_the_board_carry_how_old_its_prices_are():
    market = canonical()
    collected = novig_board_collect(pairs_for(market), board(NOW - timedelta(seconds=3)))
    assert len(collected) == 1 and collected[0]["books"]
    rows = novig_rows(
        pairs_for(market), collected, NOW, RISK, load_venue_fees()["novig"], [kalshi_row(market)]
    )
    assert rows and {r["venue_quote_age_seconds"] for r in rows} == {"3.0"}


async def test_the_runner_prices_novig_from_a_fresh_board_without_a_request(
    tmp_path, monkeypatch, store
):
    from research import board_census as bc

    monkeypatch.setenv("PAPER_ARTIFACT_DIR", str(tmp_path))
    monkeypatch.setattr(bc, "VENUE_ROWS", tmp_path / "venue_census_rows.jsonl")
    write_board(board(NOW - timedelta(seconds=2)), tmp_path / "novig_snapshot.json")

    def no_public_reads(*args, **kwargs):
        raise AssertionError("the public catalog must not be read when the board is fresh")

    monkeypatch.setattr("nfr.venues.novig.NovigClient.get", no_public_reads)
    market = canonical()
    errors, venue_runs, best_runs, step_errors = [], [], [], []
    from nfr.venues import novig as novig_module

    real = novig_module.read_board
    monkeypatch.setattr(novig_module, "read_board", lambda **kw: real(now=NOW))
    await bc._venue_and_best_step(
        None, None, None, pairs_for(market), [kalshi_row(market)], None, NOW, RISK,
        ("novig",), False, store, errors, venue_runs, best_runs, step_errors, 0,
    )  # fmt: skip
    assert step_errors == [] and errors == []
    assert venue_runs[-1]["novig_source"] == "board" and venue_runs[-1]["rows"] > 0


async def test_a_stale_board_falls_back_to_the_public_catalog(tmp_path, monkeypatch, store):
    from research import board_census as bc

    monkeypatch.setenv("PAPER_ARTIFACT_DIR", str(tmp_path))
    monkeypatch.setattr(bc, "VENUE_ROWS", tmp_path / "venue_census_rows.jsonl")
    write_board(board(NOW - timedelta(minutes=5)), tmp_path / "novig_snapshot.json")
    reads = []

    async def listing(client, budget, pairs, errors, **kwargs):
        reads.append("listing")
        return {"markets_by_key": {}, "matched": {}, "stopped": False, "read": []}

    monkeypatch.setattr("research.venue_census.novig_listing", listing)
    from nfr.venues import novig as novig_module

    real = novig_module.read_board
    monkeypatch.setattr(novig_module, "read_board", lambda **kw: real(now=NOW))
    market = canonical()
    venue_runs, step_errors = [], []
    await bc._venue_and_best_step(
        None, None, None, pairs_for(market), [kalshi_row(market)], None, NOW, RISK,
        ("novig",), False, store, [], venue_runs, [], step_errors, 0,
    )  # fmt: skip
    assert reads == ["listing"] and venue_runs[-1]["novig_source"] == "public"


# -- Novig board on request (2026-12-05 stability review) ------------------------------------


class CountingBoard:
    def __init__(self):
        self.reads = 0
        self.last_error = None

    async def snapshot(self):
        self.reads += 1
        return {"fetched_at": datetime.now(UTC).isoformat(), "events": [], "markets_by_event": {}}


async def _run_loop_for(seconds, board, tmp_path, *, during=None, **kwargs):
    import asyncio

    task = asyncio.create_task(
        board_loop(
            board,
            poll=0.01,
            request_path=tmp_path / "request",
            board_path=tmp_path / "board.json",
            **kwargs,
        )
    )
    try:
        await asyncio.sleep(0.05)  # the first pass at start-up
        if during is not None:
            await during()
        await asyncio.sleep(seconds)
    finally:
        task.cancel()


async def test_the_board_is_read_once_at_start_then_only_when_the_runner_asks(tmp_path):
    import asyncio

    board = CountingBoard()

    async def two_requests():
        before = board.reads
        assert before == 1
        request_board(tmp_path / "request")
        await asyncio.sleep(0.1)
        assert board.reads == 2
        await asyncio.sleep(0.1)
        assert board.reads == 2  # no request, not idle yet: no read
        request_board(tmp_path / "request")
        await asyncio.sleep(0.1)
        assert board.reads == 3

    await _run_loop_for(0, board, tmp_path, during=two_requests, idle=60, min_gap=0)
    assert (tmp_path / "board.json").exists()


async def test_with_no_request_the_board_is_still_refreshed_every_idle_interval(tmp_path):
    board = CountingBoard()
    await _run_loop_for(0.35, board, tmp_path, idle=0.1, min_gap=0)
    assert 3 <= board.reads <= 6


async def test_requests_closer_than_the_minimum_gap_share_one_read(tmp_path):
    import asyncio

    board = CountingBoard()

    async def burst():
        for _ in range(5):
            request_board(tmp_path / "request")
            await asyncio.sleep(0.02)

    await _run_loop_for(0.05, board, tmp_path, during=burst, idle=60, min_gap=10)
    assert board.reads == 1  # only the start-up read: every request fell inside the gap


def test_a_request_flag_that_cannot_be_written_returns_none(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    assert request_board(blocker / "request") is None
    assert request_stamp(tmp_path / "missing") is None


async def test_the_runner_waits_for_the_board_it_asked_for(tmp_path):
    import asyncio

    path = tmp_path / "board.json"
    write_board(board(NOW - timedelta(seconds=10)), path)
    requested = datetime.now(UTC)

    async def executor_writes_later():
        await asyncio.sleep(0.2)
        write_board(board(NOW), path)

    writer = asyncio.create_task(executor_writes_later())
    data = await wait_for_board(requested, now=NOW, path=path, timeout=2, poll=0.01)
    await writer
    assert data is not None and data["fetched_at"] == NOW.isoformat()


async def test_if_the_board_never_comes_the_runner_uses_a_still_fresh_one_or_none(tmp_path):
    path = tmp_path / "board.json"
    write_board(board(NOW - timedelta(seconds=10)), path)
    import os
    import time

    old = time.time() - 60
    os.utime(path, (old, old))  # written well before the request
    requested = datetime.now(UTC)
    fresh_enough = await wait_for_board(requested, now=NOW, path=path, timeout=0.05, poll=0.01)
    assert fresh_enough is not None  # 10 s old at the scan: still within 15 s
    write_board(board(NOW - timedelta(minutes=5)), path)
    os.utime(path, (old, old))
    assert await wait_for_board(requested, now=NOW, path=path, timeout=0.05, poll=0.01) is None


# -- ProphetX: cached game lists, batched price reads, per-event stamps ---------------------


async def test_prophetx_reuses_game_lists_and_batches_prices_across_leagues():
    from tests.venues.test_prophetx import NOW as PX_NOW
    from tests.venues.test_prophetx import FakeProphetX, reader_for

    http = FakeProphetX()
    reader, _ = reader_for(http)
    reader._tournaments = {"NBA": 132, "NHL": 234}
    reader._tournaments_at = 1_796_000_000
    first = await reader.snapshot(now=PX_NOW)
    gets = [path for method, path in http.calls if method == "GET"]
    assert gets.count("/mm/get_sport_events") == 2  # one list per league...
    assert gets.count("/v4/mm/get_multiple_markets") == 1  # ...one price read for both
    stamps = {e["fetched_at"] for league in first["leagues"].values() for e in league}
    assert len(stamps) == 1 and first["fetched_at"] in stamps

    http.calls.clear()
    await reader.snapshot(now=PX_NOW)  # within 5 min: lists reused, prices re-read
    gets = [path for method, path in http.calls if method == "GET"]
    assert gets == ["/v4/mm/get_multiple_markets"]


async def test_prophetx_rows_use_each_events_own_read_time():
    from research.venue_census import prophetx_rows
    from tests.venues.test_prophetx import NOW as PX_NOW
    from tests.venues.test_prophetx import canonical as px_canonical
    from tests.venues.test_prophetx import kalshi_row as px_kalshi_row
    from tests.venues.test_prophetx import normalized
    from tests.venues.test_prophetx import pairs_for as px_pairs

    event = {**normalized(), "fetched_at": (PX_NOW - timedelta(seconds=4)).isoformat()}
    snap = {"fetched_at": (PX_NOW - timedelta(seconds=40)).isoformat(), "leagues": {"NBA": [event]}}
    market = px_canonical()
    rows = prophetx_rows(
        px_pairs(market), snap, PX_NOW, RISK, load_venue_fees()["prophetx"],
        [px_kalshi_row(market)],
    )  # fmt: skip
    assert rows and {r["venue_quote_age_seconds"] for r in rows} == {"4.0"}


async def test_prophetx_pacing_is_per_key_and_reserved_before_sleeping():
    # 2026-12-05: ProphetX limits the KEY to one request a second across endpoints.
    import asyncio

    from nfr.venues.prophetx import REQUEST_SPACING_SECONDS
    from tests.venues.test_prophetx import FakeProphetX, reader_for

    reader, slept = reader_for(FakeProphetX())
    await asyncio.gather(*(reader._pace("/v4/mm/get_multiple_markets") for _ in range(3)))
    await reader._pace("/mm/get_sport_events")  # another endpoint: still waits its turn
    spacing = REQUEST_SPACING_SECONDS
    assert sorted(slept) == pytest.approx([spacing, 2 * spacing, 3 * spacing], abs=0.1)


# -- /system ---------------------------------------------------------------------------------


# Read on request plus every 30 s: up to ~30 s old between cycles is normal (2026-12-05).
@pytest.mark.parametrize(("age", "status"), [(3, "ok"), (31, "ok"), (44, "ok"), (46, "warn")])
def test_system_watches_the_board_age(tmp_path, age, status):
    import os

    from nfr.api.system import _Checks, _novig_board_check

    path = tmp_path / "derived" / "novig_snapshot.json"
    path.parent.mkdir()
    path.write_text("{}")
    now = datetime.now(UTC)
    os.utime(path, (now.timestamp() - age, now.timestamp() - age))
    checks = _Checks()
    _novig_board_check(checks, tmp_path, now)
    assert checks.items[-1].status == status


def test_system_reports_no_board_yet(tmp_path):
    from nfr.api.system import _Checks, _novig_board_check

    checks = _Checks()
    _novig_board_check(checks, tmp_path, datetime.now(UTC))
    assert checks.items[-1].status == "unknown"


def test_quote_ages_are_decimals_never_negative():
    from research.venue_census import _age

    assert _age((NOW + timedelta(seconds=5)).isoformat(), NOW) == Decimal(0)
    assert _age("not a time", NOW) is None and _age(None, NOW) is None
    assert json.dumps({"a": str(_age(NOW.isoformat(), NOW))})
