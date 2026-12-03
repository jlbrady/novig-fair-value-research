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

    async def listing(client, budget, pairs, errors):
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
    """Order inside the runner's cycle: venue reads start -> store -> best venue -> sweep ->
    paper -> maker."""

    import inspect

    import research.board_census as census

    source = inspect.getsource(census.run)
    best = source.index("await _venue_and_best_step(")
    assert source.index("persist_scan_rows, rows, database_url=database_url") < best
    for later in ("_sweep_silent_opportunities", "process_maker_cycle,", "rest_rows, rest_summary"):
        assert best < source.index(later), later
    assert source.index("prep = await _start_venue_reads(") < source.index("_fast_paper_step(")
