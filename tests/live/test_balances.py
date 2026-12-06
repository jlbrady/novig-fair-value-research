"""Each book's balances for the live page (nfr.live.balances, owner request 2026-12-03)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from nfr.live.balances import BalanceWatch

NOW = datetime(2026, 12, 3, 18, 0, tzinfo=UTC)
TRADE_KEY = "8f14e45f-ceea-467a-9575-6f2a5c4f0b1d"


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


class Novig:
    def __init__(self, wallet, subaccount):
        self.wallet, self.sub, self.asked = wallet, subaccount, []

    async def account_balance(self):
        if isinstance(self.wallet, Exception):
            raise self.wallet
        return self.wallet

    async def subaccount_balance(self, key_id):
        self.asked.append(key_id)
        if isinstance(self.sub, Exception):
            raise self.sub
        return self.sub


async def test_reads_every_book_with_shards_and_the_novig_wallet():
    watch = BalanceWatch(
        kalshi=Kalshi(),
        prophetx=One(Decimal("12.345")),
        novig=Novig(Decimal("7.12345"), Decimal("3.999")),
        novig_subaccount=f" {TRADE_KEY}\n",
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
    assert books["novig"] == {
        "wallet": "7.12",
        "read_at": NOW.isoformat(),
        "error": None,
        "subaccount": "3.99",
        "subaccount_read_at": NOW.isoformat(),
        "subaccount_error": None,
    }
    assert watch.novig.asked == [TRADE_KEY]


async def test_novig_subaccount_and_wallet_fail_apart_and_keep_their_last_figures():
    novig = Novig(Decimal(5), Decimal(2))
    watch = BalanceWatch(novig=novig, novig_subaccount=TRADE_KEY)
    await watch.refresh(NOW)
    novig.sub = RuntimeError("Novig read HTTP 404")
    later = NOW + timedelta(minutes=1)
    book = (await watch.refresh(later))["novig"]
    assert book["wallet"] == "5.00" and book["read_at"] == later.isoformat()
    assert book["error"] is None
    assert book["subaccount"] == "2.00" and book["subaccount_read_at"] == NOW.isoformat()
    assert "404" in book["subaccount_error"]

    novig.sub, novig.wallet = Decimal(3), RuntimeError("Novig read HTTP 429")
    book = (await watch.refresh(later + timedelta(minutes=1)))["novig"]
    assert book["wallet"] == "5.00" and "429" in book["error"]
    assert book["subaccount"] == "3.00" and book["subaccount_error"] is None


async def test_novig_subaccount_needs_the_trading_key_id():
    novig = Novig(Decimal(5), Decimal(2))
    book = (await BalanceWatch(novig=novig, novig_subaccount="  ").refresh(NOW))["novig"]
    assert book["wallet"] == "5.00" and book["subaccount"] is None
    assert "NOVIG_TRADE_KEY_ID" in book["subaccount_error"] and novig.asked == []
    book = (await BalanceWatch(problems={"novig": "no key"}).refresh(NOW))["novig"]
    assert book["subaccount"] is None and book["subaccount_error"] == "no key"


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
    novig = Novig(Decimal(5), Decimal(1))
    watch = BalanceWatch(novig=novig)
    await watch.refresh(NOW)
    novig.wallet = RuntimeError("Novig read HTTP 429")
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
        def headers(self, method, route, query=""):
            assert method == "GET" and query == ""
            return {"x-novig-signature": "sig"}

    store = Store(tmp_path)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = NovigClient(http, store, Signer(), api_base="https://api.example")
        assert await client.account_balance() == Decimal("12.34567")
    assert seen == [("GET", ACCOUNT_BALANCE_PATH, True)]
    assert ACCOUNT_BALANCE_PATH == "/v3/account/balance"
    assert not any(tmp_path.rglob("*novig_rest*"))  # balances never reach the raw archive


async def test_novig_subaccount_balance_is_one_signed_get_not_archived(tmp_path):
    import httpx
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from nfr.storage import Store
    from nfr.venues.novig import NovigClient, NovigReadError, NovigSigner

    seen, answer = [], {"keyId": TRADE_KEY, "balance": "4.56789"}

    def handler(request):
        seen.append((request.method, request.url.path, "novig-signature" in request.headers))
        return httpx.Response(200, json=answer)

    store = Store(tmp_path)
    signer = NovigSigner("management-key", Ed25519PrivateKey.generate())
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = NovigClient(http, store, signer, api_base="https://api.example")
        client.spacing = 0
        assert await client.subaccount_balance(TRADE_KEY.upper()) == Decimal("4.56789")
        answer = {"keyId": "00000000-0000-0000-0000-000000000000", "balance": "9"}
        with pytest.raises(NovigReadError):
            await client.subaccount_balance(TRADE_KEY)
    path = f"/v3/account/subaccounts/{TRADE_KEY}/balance"
    assert seen == [("GET", path, True), ("GET", path, True)]
    assert not any(tmp_path.rglob("*novig_rest*"))


async def test_novig_main_wallet_needs_the_management_key():
    from nfr.venues.novig import NovigClient, NovigReadError

    with pytest.raises(NovigReadError):
        await NovigClient(None, None, None).account_balance()
    with pytest.raises(NovigReadError):
        await NovigClient(None, None, None).subaccount_balance(TRADE_KEY)


async def test_prophetx_pacing_never_sends_two_concurrent_reads_together():
    import asyncio

    from nfr.live.prophetx_trader import ProphetXTrader
    from nfr.venues.prophetx import REQUEST_SPACING_SECONDS

    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(round(seconds, 2))

    trader = ProphetXTrader(None, None, sleep=fake_sleep)
    await asyncio.gather(
        trader._pace("get_balance"), trader._pace("get_balance"), trader._pace("get_balance")
    )
    spacing = round(REQUEST_SPACING_SECONDS, 2)
    assert sorted(sleeps) == pytest.approx([spacing, 2 * spacing], abs=0.05)
