"""2026-12-02 latency review: pre-send book check, executor wake-up, runner fast path.

The motivating case: KXNBATOTAL-26DEC02SACPHX-222, paper bought NO at 0.49 against a lone
YES bid of 0.51 (~196 contracts); ~6 s later the live IOC arrived after that bid was pulled
and missed. With the book check the signal is skipped with the reason instead.
"""

import asyncio
from decimal import Decimal

from sqlalchemy import select

from nfr.live import wakeup
from nfr.live.executor import Executor, wait_for_signal
from nfr.live.venue import VenueError, executable_offer
from nfr.persistence import db
from nfr.persistence.models import LiveOrderRow
from tests.live.conftest import ENABLED, NOW, arm, armed, seed_signal

D = Decimal
BEFORE = {
    "yes_dollars": [["0.5000", "500.00"], ["0.5100", "196.00"]],
    "no_dollars": [["0.4800", "900.00"]],
}
AFTER = {
    "yes_dollars": [["0.4800", "300.00"], ["0.4900", "408.00"]],
    "no_dollars": [["0.4800", "900.00"]],
}


def test_executable_offer_maps_bids_to_the_opposite_contract():
    assert executable_offer(BEFORE, "no", D("0.49")) == (D("0.49"), D("196.00"))
    assert executable_offer(AFTER, "no", D("0.49")) == (D("0.51"), D(0))
    # Buying YES at <= 0.52 is matched by NO bids at >= 0.48.
    assert executable_offer(BEFORE, "yes", D("0.52")) == (D("0.52"), D("900.00"))
    assert executable_offer(BEFORE, "yes", D("0.51")) == (D("0.52"), D(0))
    assert executable_offer({}, "no", D("0.49")) == (None, D(0))
    assert executable_offer(
        {"yes_dollars": [["x", "1"], ["0", "5"], ["0.6", "0"]]}, "no", D("0.5")
    ) == (
        None,
        D(0),
    )


async def _cycle(url, trader):
    return await Executor(trader=trader, database_url=url, environ=dict(ENABLED)).cycle(NOW)


def _rows(url):
    with db.session_scope(url) as session:
        return list(session.scalars(select(LiveOrderRow)))


async def test_book_check_skips_when_the_offer_is_gone(live_store, trader):
    arm(live_store)
    seed_signal(live_store, selection="AWAY", yes_side="HOME", price="0.4900", ticker="KXT-NO")
    trader.books["KXT-NO"] = AFTER
    summary = await _cycle(live_store, trader)
    assert trader.created == []
    [row] = _rows(live_store)
    assert row.status == "skipped" and row.contract_side == "no"
    assert row.error.startswith("price moved: best NO ask is 0.51")
    assert "not chased" in row.error
    assert summary["skipped"] and armed(live_store)  # a skip never disarms


async def test_book_check_sends_when_the_offer_is_still_there(live_store, trader):
    arm(live_store)
    seed_signal(live_store, selection="AWAY", yes_side="HOME", price="0.4900", ticker="KXT-NO")
    trader.books["KXT-NO"] = BEFORE
    await _cycle(live_store, trader)
    [order] = trader.created
    assert order.contract_side == "no" and order.contract_price == D("0.4900")
    assert ("orderbook", "KXT-NO") in trader.reads


async def test_an_unreadable_book_fails_closed(live_store, trader):
    arm(live_store)
    seed_signal(live_store, ticker="KXT-ERR")
    trader.books["KXT-ERR"] = VenueError("GET /markets/KXT-ERR/orderbook: HTTP 503", status=503)
    await _cycle(live_store, trader)
    assert trader.created == []
    [row] = _rows(live_store)
    assert row.status == "skipped" and "could not re-read the order book" in row.error
    assert armed(live_store)


def test_wakeup_flag_round_trip(tmp_path):
    assert wakeup.stamp(tmp_path) is None
    wakeup.notify(tmp_path)
    first = wakeup.stamp(tmp_path)
    assert first is not None and (tmp_path / "runner/live/new_paper_signal").exists()


async def test_executor_wakes_early_on_a_new_signal(tmp_path):
    seen = wakeup.stamp(tmp_path)
    loop = asyncio.get_running_loop()
    started = loop.time()
    loop.call_later(0.3, wakeup.notify, tmp_path)
    stamp = await wait_for_signal(5.0, seen, tmp_path)
    assert stamp is not None and loop.time() - started < 1.5
    # No new flag: waits out the (short) interval and returns the same stamp.
    assert await wait_for_signal(0.3, stamp, tmp_path) == stamp
