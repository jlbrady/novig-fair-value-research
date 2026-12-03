"""Each book's balances for the live page (nfr.live.balances, owner request 2026-12-03)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from nfr.live.balances import BalanceWatch

NOW = datetime(2026, 12, 3, 18, 0, tzinfo=UTC)


class Kalshi:
    def __init__(self, fail=False):
        self.fail = fail

    async def balances(self):
        if self.fail:
            raise RuntimeError("HTTP 503")
        return Decimal("41.2"), {0: Decimal(40), 1: Decimal("1.2")}


class One:
    def __init__(self, value, method="balance"):
        self.value = value
        setattr(self, method, self._read)

    async def _read(self):
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


async def test_reads_every_book_with_shards_and_the_novig_wallet():
    watch = BalanceWatch(
        kalshi=Kalshi(),
        prophetx=One(Decimal("12.345")),
        novig=One(Decimal("7.12345"), method="account_balance"),
    )
    books = await watch.refresh(NOW)
    assert books["kalshi"] == {
        "total": "41.20",
        "shards": {"0": "40.00", "1": "1.20"},
        "read_at": NOW.isoformat(),
        "error": None,
    }
    assert (
        books["prophetx"]["total"] == "12.34"
    )  # rounded down and books["prophetx"]["error"] is None
    assert books["novig"]["wallet"] == "7.12" and books["novig"]["subaccount"] is None
    assert "subaccount" in books["novig"]["subaccount_note"]


async def test_a_missing_client_shows_why_and_a_failed_read_keeps_the_last_figures():
    kalshi = Kalshi()
    watch = BalanceWatch(kalshi=kalshi, prophetx=None, novig=None, problems={"novig": "no key"})
    await watch.refresh(NOW)
    assert watch.books["novig"]["error"] == "no key" and watch.books["novig"]["wallet"] is None
    assert watch.books["prophetx"]["error"] == "no prophetx key loaded"

    kalshi.fail = True
    later = NOW + timedelta(minutes=1)
    await watch.refresh(later)
    kalshi_book = watch.books["kalshi"]
    assert kalshi_book["error"] == "RuntimeError: HTTP 503"
    assert kalshi_book["total"] == "41.20" and kalshi_book["read_at"] == NOW.isoformat()


async def test_a_failed_novig_read_keeps_the_last_wallet():
    novig = One(Decimal(5), method="account_balance")
    watch = BalanceWatch(novig=novig)
    await watch.refresh(NOW)
    novig.value = RuntimeError("Novig read HTTP 429")
    await watch.refresh(NOW + timedelta(minutes=1))
    assert watch.books["novig"]["wallet"] == "5.00"
    assert watch.books["novig"]["read_at"] == NOW.isoformat()
    assert "429" in watch.books["novig"]["error"]


async def test_novig_main_wallet_is_a_signed_get_not_archived(tmp_path):
    import httpx

    from nfr.storage import Store
    from nfr.venues.novig import ACCOUNT_BALANCE_PATH, NovigClient

    seen = []

    def handler(request):
        seen.append((request.method, request.url.path, "x-novig-signature" in request.headers))
        return httpx.Response(200, json={"balance": "12.34567"})

    class Signer:
        def headers(self, method, route):
            assert method == "GET"
            return {"x-novig-signature": "sig"}

    store = Store(tmp_path)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = NovigClient(http, store, Signer(), api_base="https://api.example")
        assert await client.account_balance() == Decimal("12.34567")
    assert seen == [("GET", ACCOUNT_BALANCE_PATH, True)]
    assert ACCOUNT_BALANCE_PATH == "/v3/account/balance"
    assert not any(tmp_path.rglob("*novig_rest*"))  # balances never reach the raw archive


async def test_novig_main_wallet_needs_the_management_key():
    from nfr.venues.novig import NovigClient, NovigReadError

    with pytest.raises(NovigReadError):
        await NovigClient(None, None, None).account_balance()


async def test_prophetx_pacing_never_sends_two_concurrent_reads_together():
    import asyncio

    from nfr.live.prophetx_trader import REQUEST_SPACING_SECONDS, ProphetXTrader

    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(round(seconds, 2))

    trader = ProphetXTrader(None, None, sleep=fake_sleep)
    await asyncio.gather(
        trader._pace("get_balance"), trader._pace("get_balance"), trader._pace("get_balance")
    )
    spacing = round(REQUEST_SPACING_SECONDS, 2)
    assert sorted(sleeps) == pytest.approx([spacing, 2 * spacing], abs=0.05)
