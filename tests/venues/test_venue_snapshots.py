"""Venue price snapshots read by the executor (latency, 2026-12-03).

Novig: one signed read of the whole board every ~2 s (the key's own ``read`` allowance instead
of the per-IP public catalog). ProphetX: game lists reused for 5 min, prices re-read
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
    read_board,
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
    # Production 2026-12-04: the executor rewrites the board every ~2 s, so it is often a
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


async def test_prophetx_pacing_is_per_endpoint_and_reserved_before_sleeping():
    import asyncio

    from nfr.venues.prophetx import REQUEST_SPACING_SECONDS
    from tests.venues.test_prophetx import FakeProphetX, reader_for

    reader, slept = reader_for(FakeProphetX())
    await asyncio.gather(*(reader._pace("/v4/mm/get_multiple_markets") for _ in range(3)))
    await reader._pace("/mm/get_sport_events")  # another endpoint: no wait
    assert sorted(round(s, 1) for s in slept) == pytest.approx(
        [round(REQUEST_SPACING_SECONDS, 1), round(2 * REQUEST_SPACING_SECONDS, 1)], abs=0.1
    )


# -- /system ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("age", "status"), [(3, "ok"), (14, "ok"), (16, "warn")])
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
