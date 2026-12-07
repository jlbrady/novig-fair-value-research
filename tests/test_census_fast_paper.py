"""Runner fast path (2026-12-02 latency review): paper candidates are stored and decided
before the bulk store, the executor is woken, and no row is decided twice."""

from decimal import Decimal

import pytest
from sqlalchemy import func, select

from nfr.live import wakeup
from nfr.paper_demo import process_scan_rows
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow
from nfr.pipeline import persist_scan_rows
from research.board_census import _fast_paper_step, paper_candidate_rows, remaining_scan
from tests.test_paper_demo import NOW, paper_store, qualifying_row  # noqa: F401

pytestmark = pytest.mark.usefixtures("paper_store")


def best_count(session):
    """Best-venue positions only: the research strategies open their own on the same games."""
    return session.scalar(
        select(func.count(DemoTradeRow.demo_trade_id)).where(
            DemoTradeRow.strategy_id == "ssd-paper-ev-best"
        )
    )


def only_best(runs):
    """The best-venue runs; each phase also runs the research strategies (nfr.paper_research)."""
    return [r for r in runs if r.get("strategy_id") == "ssd-paper-ev-best"]


def scan():
    return [
        qualifying_row(),
        qualifying_row(index=1, fair_valid=False, fair_reason="missing provider timestamp"),
        # Valid reference but expected profit <= 0 after the fee.
        qualifying_row(index=2, robust_fair_probability="0.5100", fair_probability="0.5100"),
    ]


def test_candidates_are_exactly_the_rows_that_could_open():
    assert paper_candidate_rows(scan()) == [0]


async def test_fast_path_opens_wakes_and_the_full_pass_does_not_double_count(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    rows, entries, errors = scan(), [], []

    decided = await _fast_paper_step(rows, None, NOW, entries, errors, 0)

    assert decided == {0} and errors == []
    assert entries[0]["opened"] == 1 and entries[0]["fast_path"] is True
    assert wakeup.stamp(tmp_path) is not None

    # The runner's full pass: store every row (idempotent for row 0), decide only the rest.
    stored = persist_scan_rows(rows)
    rest_rows, rest_summary = remaining_scan(rows, stored, decided)
    full = process_scan_rows(rest_rows, scan_summary=rest_summary, now=NOW)
    assert len(rest_rows) == 2 and full["opened"] == 0 and full["duplicates"] == 0
    with db.session_scope() as session:
        assert session.scalar(select(func.count(DemoTradeRow.demo_trade_id))) == 1


async def test_same_position_as_the_single_pass(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    await _fast_paper_step(scan(), None, NOW, [], [], 0)
    with db.session_scope() as session:
        trade = session.scalars(select(DemoTradeRow)).one()
        assert trade.entry_price == Decimal("0.5000") and trade.quantity == Decimal(20)
        assert trade.opened_at.replace(tzinfo=None) == NOW.replace(tzinfo=None)


async def test_no_candidates_means_no_fast_path(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    entries = []
    assert await _fast_paper_step(scan()[1:], None, NOW, entries, [], 0) == set()
    assert entries == [] and wakeup.stamp(tmp_path) is None


def test_remaining_scan_refuses_misaligned_outcomes():
    with pytest.raises(ValueError):
        remaining_scan([{}, {}], {"outcomes": [{}]}, {0})
    rows = [{"a": 1}, {"b": 2}]
    assert remaining_scan(rows, {"outcomes": [{}, {}]}, set()) == (rows, {"outcomes": [{}, {}]})


async def _best_step(rows, stored, *, venues=(), prep=None):
    from research.board_census import _venue_and_best_step

    errors, venue_runs, best_runs, step_errors = [], [], [], []
    await _venue_and_best_step(
        None, None, None, {}, rows, stored, NOW, None, venues, True, None,
        errors, venue_runs, best_runs, step_errors, 0, prep=prep,
    )  # fmt: skip
    return best_runs, step_errors


async def test_a_best_venue_entry_wakes_the_live_executor(tmp_path, monkeypatch):
    """The executor mirrors ssd-paper-ev-best: an entry must wake it at once (it used to wait
    for its 5 s poll, 2026-12-03 latency review)."""

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    rows = scan()
    best_runs, step_errors = await _best_step(rows, persist_scan_rows(rows))
    assert step_errors == [] and best_runs[0]["opened"] == 1 and best_runs[0]["phase"] == 1
    assert wakeup.stamp(tmp_path) is not None


def test_candidate_games_are_the_best_few_profitable_after_a_fee():
    from research.board_census import candidate_games
    from research.venue_census import row_game

    def game(n, fair, ask="0.5000", fee="0.0200", **kw):
        return qualifying_row(
            home_team=f"Home {n}", robust_fair_probability=fair, fair_probability=fair,
            ask=ask, fee_per_contract=fee, **kw,
        )  # fmt: skip

    own = game(1, "0.5400")  # +2c after its own 2c fee
    novig_only = game(2, "0.5100")  # loses after its own 2c fee, wins after Novig's 0.75c
    neither = game(3, "0.5050")  # positive before fees only: not a candidate any more
    placeholder = game(4, "0.9000", fair_valid=False, fair_reason="missing provider timestamp")
    assert candidate_games([own, novig_only, neither, placeholder]) == {
        row_game(own),
        row_game(novig_only),
    }
    bigger = game(5, "0.6000")
    # Only the best two by expected profit are read first; the rest wait for phase 2.
    assert candidate_games([own, novig_only, bigger]) == {row_game(bigger), row_game(own)}
    assert candidate_games([own, bigger], limit=1) == {row_game(bigger)}


async def test_novig_reads_candidate_games_first_and_they_are_decided_before_the_rest(
    tmp_path, monkeypatch
):
    """Phase 1 reads Novig for the candidate games only, decides them and wakes the executor;
    only then is the rest of the Novig census read and decided (same requests, reordered)."""

    import research.venue_census as census
    from nfr import paper_best
    from nfr.venues import novig
    from research.board_census import _start_venue_reads
    from research.venue_census import row_game

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    calls = []
    monkeypatch.setattr(novig, "NovigClient", lambda http, store: "client")

    async def listing(client, budget, pairs, errors, **kwargs):
        calls.append("listing")
        return {"markets_by_key": {}, "matched": {}, "stopped": False, "read": []}

    async def read(client, budget, state, errors, games=None):
        calls.append("read:first" if games is not None else "read:rest")
        return []

    real_best = paper_best.process_best

    def best(rows, outcomes, **kw):
        calls.append("best")
        seen.append({row_game(r) for r in rows})
        return real_best(rows, outcomes, **kw)

    seen = []
    monkeypatch.setattr(census, "novig_listing", listing)
    monkeypatch.setattr(census, "novig_read_events", read)
    monkeypatch.setattr(census, "novig_rows", lambda *a, **k: [])
    monkeypatch.setattr(paper_best, "process_best", best)

    rows = [*scan(), qualifying_row(index=3, fair_valid=False, fair_reason="stale")]
    errors = []
    prep = await _start_venue_reads(None, None, None, {}, rows, NOW, None, ("novig",), errors)
    best_runs, step_errors = await _best_step(
        rows, persist_scan_rows(rows), venues=("novig",), prep=prep
    )
    assert step_errors == [] and errors == []
    assert calls == ["listing", "read:first", "best", "read:rest", "best"]
    assert seen[0] <= prep.candidates and not (seen[1] & prep.candidates)
    assert best_runs[0]["phase"] == 1 and best_runs[0]["opened"] == 1


def test_the_best_step_runs_before_the_sweep_the_full_paper_pass_and_maker():
    """Order inside the runner's cycle: venue reads start -> Kalshi fast path -> candidate
    games' Kalshi rows stored -> bulk store started in batches -> best phase 1 (alongside it)
    -> bulk store awaited -> best phase 2 -> sweep -> paper -> maker."""

    import inspect

    import research.board_census as census

    source = inspect.getsource(census.run)
    order = [
        "prep = await _start_venue_reads(",
        "_fast_paper_step(",
        "await best_step.store_candidates()",
        "store_in_batches,",  # started in a thread, runs alongside...
        "await best_step.phase_one()",  # ...the first pass
        "stored_summary = await store_task",
        "await best_step.phase_two(stored_summary)",
        "_sweep_silent_opportunities",
        "rest_rows, rest_summary",
        "process_maker_cycle,",
    ]
    positions = [source.index(marker) for marker in order]
    assert positions == sorted(positions)


async def test_phase_one_stores_its_own_kalshi_rows_and_decides_before_the_bulk_store(
    tmp_path, monkeypatch
):
    from research.board_census import BestRun, VenuePrep, candidate_games
    from research.venue_census import row_game

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    other = qualifying_row(index=7, home_team="Other", fair_valid=False, fair_reason="stale")
    rows = [*scan(), other]
    prep = VenuePrep(candidates=candidate_games(rows))
    assert row_game(other) not in prep.candidates
    best_runs, step_errors = [], []
    step = BestRun(
        None, None, {}, rows, NOW, None, (), True, None, [], [], best_runs, step_errors, 0, prep
    )
    await step.phase_one()  # no bulk store yet
    assert step_errors == [] and best_runs[0]["phase"] == 1 and best_runs[0]["opened"] == 1
    assert wakeup.stamp(tmp_path) is not None
    with db.session_scope() as session:  # only the candidate game's rows were stored so far
        assert best_count(session) == 1
    stored = persist_scan_rows(rows)  # the bulk store (idempotent for phase 1's rows)
    await step.phase_two(stored)
    best_runs = only_best(best_runs)
    assert step_errors == [] and [b["phase"] for b in best_runs] == [1, 2]
    assert best_runs[1]["opened"] == 0  # the other game: no valid reference
    with db.session_scope() as session:
        assert best_count(session) == 1


async def test_phase_one_failing_to_store_moves_every_game_to_phase_two(tmp_path, monkeypatch):
    import research.board_census as census
    from research.board_census import BestRun, VenuePrep, candidate_games

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    rows = scan()
    real = census.persist_scan_rows

    def broken(*args, **kwargs):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(census, "persist_scan_rows", broken)
    best_runs, step_errors = [], []
    step = BestRun(
        None, None, {}, rows, NOW, None, (), True, None, [], [], best_runs, step_errors, 0,
        VenuePrep(candidates=candidate_games(rows)),
    )  # fmt: skip
    await step.phase_one()
    assert step.games == set() and [e["step"] for e in step_errors] == ["persist"]
    monkeypatch.setattr(census, "persist_scan_rows", real)
    await step.phase_two(real(rows))
    best_runs = only_best(best_runs)
    assert best_runs[-1]["phase"] == 2 and best_runs[-1]["opened"] == 1


class _Listing:
    def __init__(self, events):
        self.events_by_league, self.calls = events, []

    async def events(self, league):
        self.calls.append(league)
        return self.events_by_league.get(league, [])


class _Budget:
    def reserve(self, provider):
        pass


async def test_novig_game_lists_are_cached_for_five_minutes_and_started_games_dropped(
    tmp_path, monkeypatch
):
    from datetime import timedelta

    import research.venue_census as census

    seen = []
    monkeypatch.setattr(census, "match_events", lambda markets, events: seen.append(events) or {})
    from types import SimpleNamespace

    from research.venue_census import NOVIG_LISTING_TTL_SECONDS, novig_listing

    market = SimpleNamespace(event=SimpleNamespace(league="NBA", canonical_event_id="e1"))
    pairs = {"k": [SimpleNamespace(market=market)]}
    soon = int((NOW + timedelta(hours=2)).timestamp() * 1000)
    started = int((NOW + timedelta(minutes=2)).timestamp() * 1000)
    listed = [
        {"eventId": "a", "league": "NBA", "description": "A @ B", "startsTs": soon},
        {"eventId": "b", "league": "NBA", "description": "C @ D", "startsTs": started},
    ]
    client, cache = _Listing({"NBA": listed}), tmp_path / "novig_listing_cache.json"

    state = await novig_listing(client, _Budget(), pairs, [], cache=cache, now=NOW)
    assert client.calls == ["NBA"] and state["listing_reads"] == 1 and cache.exists()
    assert "price" not in cache.read_text() and "outcomes" not in cache.read_text()

    later = NOW + timedelta(minutes=4)
    state = await novig_listing(client, _Budget(), pairs, [], cache=cache, now=later)
    assert client.calls == ["NBA"] and state["listing_reads"] == 0  # served from the cache

    expired = NOW + timedelta(seconds=NOVIG_LISTING_TTL_SECONDS + 1)
    state = await novig_listing(client, _Budget(), pairs, [], cache=cache, now=expired)
    assert client.calls == ["NBA", "NBA"] and state["listing_reads"] == 1

    # A game that has started by now is dropped from a cached list (never matched).
    await novig_listing(
        client, _Budget(), pairs, [], cache=cache, now=expired + timedelta(minutes=3)
    )
    assert [e["eventId"] for e in seen[-1]] == ["a"]


def test_the_batched_store_matches_one_store_and_skips_rows_already_stored(tmp_path, monkeypatch):
    import research.board_census as census
    from research.board_census import store_in_batches

    rows = [qualifying_row(index=i, home_team=f"Team {i}") for i in range(7)]
    once_url, url = f"sqlite:///{tmp_path / 'once.db'}", f"sqlite:///{tmp_path / 'batched.db'}"
    db.init_db(once_url)
    db.init_db(url)
    once = persist_scan_rows(rows, database_url=once_url)

    calls = []
    real = census.persist_scan_rows
    monkeypatch.setattr(
        census, "persist_scan_rows", lambda r, **kw: calls.append(len(r)) or real(r, **kw)
    )
    done = {"indexes": [1, 4], "summary": real([rows[1], rows[4]], database_url=url)}
    batched = store_in_batches(rows, url, done, batch=2)
    assert calls == [2, 2, 1]  # rows 1 and 4 were not stored again; 5 rows in 3 transactions
    for key in ("rows", "recorded", "duplicates", "rejected", "events", "markets"):
        assert batched[key] == once[key], key
    assert batched["opportunities"] == once["opportunities"]
    assert batched["opportunities_created"] == once["opportunities_created"]
    assert [o["status"] for o in batched["outcomes"]] == [o["status"] for o in once["outcomes"]]
    # Outcomes stay aligned with the rows (the paper pass indexes them by row).
    assert batched["outcomes"][4] == done["summary"]["outcomes"][1]
    market_ids = {o["market_id"] for o in batched["outcomes"]}
    assert len(market_ids) == 7


def test_the_batched_store_raises_when_a_batch_fails(tmp_path, monkeypatch):
    import research.board_census as census
    from research.board_census import store_in_batches

    rows = [qualifying_row(index=i, home_team=f"Team {i}") for i in range(4)]
    real, calls = census.persist_scan_rows, []

    def flaky(r, **kw):
        calls.append(len(r))
        if len(calls) == 2:
            raise RuntimeError("database is locked")
        return real(r, **kw)

    monkeypatch.setattr(census, "persist_scan_rows", flaky)
    url = f"sqlite:///{tmp_path / 'x.db'}"
    db.init_db(url)
    with pytest.raises(RuntimeError):
        store_in_batches(rows, url, None, batch=2)
    assert calls == [2, 2]


def test_an_empty_scan_still_gives_a_store_summary(tmp_path):
    from research.board_census import store_in_batches

    url = f"sqlite:///{tmp_path / 'e.db'}"
    db.init_db(url)
    summary = store_in_batches([], url)
    assert summary["rows"] == 0 and summary["outcomes"] == []


async def test_first_pass_writes_interleave_with_the_batched_store(tmp_path):
    """Real threads on a file database: while the first pass writes (``writing`` set) the bulk
    store pauses between batches, so the first pass finishes long before the bulk store.
    (Without the pause SQLite let the bulk thread retake the lock after every commit and the
    first pass waited for the whole store.)"""

    import asyncio
    import threading
    import time

    from research.board_census import store_in_batches

    url = f"sqlite:///{tmp_path / 'c.db'}"
    db.init_db(url)
    bulk = [qualifying_row(index=i, home_team=f"Bulk {i}") for i in range(120)]
    first = [qualifying_row(index=i, home_team=f"First {i}") for i in range(3)]
    finished = {}

    def timed(name, fn, *args, **kwargs):
        result = fn(*args, **kwargs)
        finished[name] = time.monotonic()
        return result

    writing = threading.Event()
    store = asyncio.create_task(
        asyncio.to_thread(timed, "bulk", store_in_batches, bulk, url, None, 10, writing)
    )
    await asyncio.sleep(0.05)  # the bulk store is mid-way through its batches
    writing.set()
    try:
        phase_one = await asyncio.to_thread(
            timed, "first", persist_scan_rows, first, database_url=url
        )
    finally:
        writing.clear()
    summary = await store
    assert phase_one["recorded"] == 3 and summary["recorded"] == 120
    assert finished["first"] < finished["bulk"]
