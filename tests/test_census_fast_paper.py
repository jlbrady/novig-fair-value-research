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
