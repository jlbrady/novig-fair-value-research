"""Unit/contract tests for the Kalshi trading client against a mock transport (no network)."""

import json
from decimal import Decimal

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from nfr.kalshi import Signer
from nfr.live.venue import (
    KalshiTrader,
    VenueError,
    VenueOrder,
    dollars,
    load_trade_signer,
    order_for_contract,
)
from nfr.safety import ORDER_CREATE_PATH, LiveTradingDisabled

D = Decimal
BASE = "https://external-api.kalshi.com/trade-api/v2"


@pytest.fixture(scope="module")
def rsa_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def signer(rsa_key):
    return Signer("trade-key-id", rsa_key)


def trader_with(handler, signer):
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return KalshiTrader(http, signer, BASE)


# -- the order body -------------------------------------------------------------------------


def test_buying_yes_is_a_bid_at_the_contract_price():
    body = order_for_contract("KXNBAGAME-X-HOM", "yes", D("0.4300"), D(23), "ssd-1").body()
    assert body == {
        "ticker": "KXNBAGAME-X-HOM",
        "side": "bid",
        "count": "23.00",
        "price": "0.4300",
        "time_in_force": "immediate_or_cancel",
        "self_trade_prevention_type": "taker_at_cross",
        "client_order_id": "ssd-1",
        "post_only": False,
        "reduce_only": False,
        "cancel_order_on_pause": True,
    }


def test_buying_no_sells_yes_at_the_complement():
    order = order_for_contract("KXNBAGAME-X-HOM", "no", D("0.4300"), D(23), "ssd-2")
    body = order.body()
    assert body["side"] == "ask"
    assert body["price"] == "0.5700"
    # Selling YES at >= 0.57 means paying <= 0.43 for NO: never worse than the limit.
    assert D(1) - D(body["price"]) == order.contract_price


@pytest.mark.parametrize("price", ["0.0100", "0.0050", "0.9900", "0.3333"])
def test_prices_keep_sub_cent_precision(price):
    yes = order_for_contract("T", "yes", D(price), D(1), "c").body()
    no = order_for_contract("T", "no", D(price), D(1), "c").body()
    assert D(yes["price"]) == D(price)
    assert D(no["price"]) == D(1) - D(price)


def test_every_order_is_immediate_or_cancel_never_resting():
    for side in ("yes", "no"):
        body = order_for_contract("T", side, D("0.5"), D(1), "c").body()
        assert body["time_in_force"] == "immediate_or_cancel"
        assert body["post_only"] is False
        assert "expiration_time" not in body


@pytest.mark.parametrize(
    ("side", "price", "count"),
    [
        ("maybe", "0.5", "1"),
        ("yes", "0", "1"),
        ("yes", "1", "1"),
        ("no", "1.2", "1"),
        ("yes", "0.5", "0"),
        ("yes", "0.5", "-3"),
        ("yes", "0.5", "1.5"),
    ],
)
def test_invalid_orders_are_refused_before_any_request(side, price, count):
    with pytest.raises(ValueError):
        VenueOrder("T", side, D(price), D(count), "c").body()


# -- requests -------------------------------------------------------------------------------


async def test_create_order_posts_once_to_the_allow_listed_path_signed(signer):
    seen = []

    def handler(request: httpx.Request):
        seen.append(request)
        return httpx.Response(201, json={"order_id": "o1", "fill_count": "20.00"})

    trader = trader_with(handler, signer)
    result = await trader.create_order(order_for_contract("T-1", "yes", D("0.5"), D(20), "c1"))

    assert result["order_id"] == "o1"
    assert len(seen) == 1
    request = seen[0]
    assert request.method == "POST"
    assert request.url.path == ORDER_CREATE_PATH
    assert request.url.host == "external-api.kalshi.com"
    assert request.headers["KALSHI-ACCESS-KEY"] == "trade-key-id"
    assert request.headers["KALSHI-ACCESS-SIGNATURE"]
    assert json.loads(request.content)["client_order_id"] == "c1"


async def test_wrapped_order_responses_are_unwrapped(signer):
    trader = trader_with(
        lambda r: httpx.Response(201, json={"order": {"order_id": "o9", "fill_count": "0"}}),
        signer,
    )
    assert (await trader.create_order(order_for_contract("T", "yes", D("0.5"), D(1), "c")))[
        "order_id"
    ] == "o9"


async def test_a_base_url_with_another_path_cannot_send_an_order(signer):
    trader = KalshiTrader(
        httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(201))),
        signer,
        "https://external-api.kalshi.com/trade-api/v3",
    )
    with pytest.raises(VenueError, match="not the allow-listed"):
        await trader.create_order(order_for_contract("T", "yes", D("0.5"), D(1), "c"))


@pytest.mark.parametrize(
    ("status", "body", "ambiguous", "auth"),
    [
        (400, {"code": "invalid_order", "message": "bad"}, False, False),
        (404, {"code": "market_not_found"}, False, False),
        (401, {"code": "unauthorized"}, False, True),
        (403, {"code": "permission_denied"}, False, True),
        (409, {"code": "duplicate_client_order_id"}, True, False),
        (
            429,
            {"error": {"code": "too_many_requests", "message": "too many requests"}},
            False,
            False,
        ),
        (500, {"code": "internal"}, True, False),
        (503, {"code": "unavailable"}, True, False),
    ],
)
async def test_errors_are_classified_for_the_executor(signer, status, body, ambiguous, auth):
    trader = trader_with(lambda r: httpx.Response(status, json=body), signer)
    with pytest.raises(VenueError) as raised:
        await trader.create_order(order_for_contract("T", "yes", D("0.5"), D(1), "c"))
    assert raised.value.status == status
    assert raised.value.ambiguous is ambiguous
    assert raised.value.auth is auth


async def test_a_transport_failure_after_sending_is_ambiguous(signer):
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    trader = trader_with(handler, signer)
    with pytest.raises(VenueError) as raised:
        await trader.create_order(order_for_contract("T", "yes", D("0.5"), D(1), "c"))
    assert raised.value.ambiguous


@pytest.mark.parametrize(
    "response", [httpx.Response(201, text="not json"), httpx.Response(201, json={})]
)
async def test_an_accepted_but_unreadable_order_is_ambiguous(signer, response):
    trader = trader_with(lambda r: response, signer)
    with pytest.raises(VenueError) as raised:
        await trader.create_order(order_for_contract("T", "yes", D("0.5"), D(1), "c"))
    assert raised.value.ambiguous


async def test_reads_are_signed_gets_with_their_parameters(signer):
    seen = []

    def handler(request):
        seen.append(request)
        path = request.url.path
        if path.endswith("/portfolio/balance"):
            return httpx.Response(200, json={"balance": 12345, "balance_dollars": "123.4500"})
        if path.endswith("/portfolio/fills"):
            return httpx.Response(200, json={"fills": [{"fill_id": "f"}], "cursor": ""})
        if path.endswith("/portfolio/positions"):
            return httpx.Response(200, json={"market_positions": [{"ticker": "T"}]})
        if path.endswith("/portfolio/orders"):
            return httpx.Response(200, json={"orders": [{"order_id": "o"}]})
        if "/portfolio/orders/" in path:
            return httpx.Response(200, json={"order": {"order_id": "o", "status": "executed"}})
        return httpx.Response(200, json={"market": {"ticker": "T", "status": "active"}})

    trader = trader_with(handler, signer)
    assert await trader.balance() == D("123.4500")
    assert await trader.fills("o1") == [{"fill_id": "f"}]
    assert await trader.positions() == [{"ticker": "T"}]
    assert await trader.orders_for_ticker("T") == [{"order_id": "o"}]
    assert (await trader.get_order("o"))["status"] == "executed"
    assert (await trader.market("T"))["ticker"] == "T"
    assert all(request.method == "GET" for request in seen)
    fills = next(r for r in seen if r.url.path.endswith("/fills"))
    assert fills.url.params["order_id"] == "o1"
    market = seen[-1]
    assert "KALSHI-ACCESS-SIGNATURE" not in market.headers  # public read, unsigned
    assert all("KALSHI-ACCESS-SIGNATURE" in r.headers for r in seen[:-1])


async def test_balance_falls_back_to_cents(signer):
    trader = trader_with(lambda r: httpx.Response(200, json={"balance": 5050}), signer)
    assert await trader.balance() == D("50.50")


async def test_read_errors_raise_venue_errors(signer):
    trader = trader_with(lambda r: httpx.Response(401, json={"code": "unauthorized"}), signer)
    with pytest.raises(VenueError) as raised:
        await trader.balance()
    assert raised.value.auth


@pytest.mark.parametrize("route", ["https://evil.example/x", "portfolio/balance", "/x?y=1"])
async def test_routes_must_be_relative_without_query(signer, route):
    trader = trader_with(lambda r: httpx.Response(200, json={}), signer)
    with pytest.raises(ValueError):
        await trader._read(route)


@pytest.mark.parametrize(
    ("value", "expected"),
    [("0.5600", D("0.56")), ("12", D(12)), (None, None), ("", None), ("NaN", None), ("x", None)],
)
def test_dollars_parsing(value, expected):
    assert dollars(value) == expected


# -- the signer and the trade key -----------------------------------------------------------


def test_the_signer_signs_only_get_and_the_order_route(signer):
    assert signer.headers("GET", "/trade-api/v2/portfolio/balance")
    assert signer.headers("POST", ORDER_CREATE_PATH)
    for method, path in [
        ("POST", "/trade-api/v2/portfolio/orders"),
        ("DELETE", "/trade-api/v2/portfolio/orders/abc"),
        ("POST", "/trade-api/v2/portfolio/events/orders/batched"),
        ("POST", "/trade-api/v2/portfolio/transfers"),
        ("PUT", ORDER_CREATE_PATH),
    ]:
        with pytest.raises(LiveTradingDisabled):
            signer.headers(method, path)


def test_no_trade_key_configured(tmp_path):
    assert load_trade_signer({})[0] is None
    assert "not configured" in load_trade_signer({"KALSHI_TRADE_KEY_ID": "k"})[1]
    missing = {"KALSHI_TRADE_KEY_ID": "k", "KALSHI_TRADE_KEY_PATH": str(tmp_path / "none.pem")}
    assert "not found" in load_trade_signer(missing)[1]


def test_the_legacy_research_key_is_never_used(tmp_path, rsa_key):
    pem = tmp_path / "old.pem"
    pem.write_bytes(
        rsa_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    legacy = {"KALSHI_API_KEY_ID": "old", "KALSHI_PRIVATE_KEY_PATH": str(pem)}
    signer, reason = load_trade_signer(legacy)
    assert signer is None and "not configured" in reason


def test_a_valid_trade_key_loads(tmp_path, rsa_key):
    pem = tmp_path / "kalshi-trade.pem"
    pem.write_bytes(
        rsa_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    signer, reason = load_trade_signer(
        {"KALSHI_TRADE_KEY_ID": "new", "KALSHI_TRADE_KEY_PATH": str(pem)}
    )
    assert reason is None and signer.key_id == "new"


@pytest.mark.parametrize("content", [b"garbage", None])
def test_an_unusable_trade_key_is_reported_not_raised(tmp_path, content):
    pem = tmp_path / "bad.pem"
    if content is None:
        key = ec.generate_private_key(ec.SECP256R1())  # not RSA: Kalshi needs RSA
        content = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    pem.write_bytes(content)
    signer, reason = load_trade_signer(
        {"KALSHI_TRADE_KEY_ID": "k", "KALSHI_TRADE_KEY_PATH": str(pem)}
    )
    assert signer is None and "unreadable" in reason


async def test_balances_split_by_exchange_shard(signer):
    payload = {
        "balance": 2500,
        "balance_dollars": "25.0000",
        "balance_breakdown": [
            {"balance": "25.0000", "exchange_index": 0},
            {"balance": "0.0000", "exchange_index": 3},
            {"balance": "x", "exchange_index": 2},
            {"balance": "1.00", "exchange_index": "1"},
        ],
    }
    trader = trader_with(lambda r: httpx.Response(200, json=payload), signer)
    total, shards = await trader.balances()
    assert total == D("25.0000")
    assert shards == {0: D("25.0000"), 3: D("0.0000")}  # malformed entries ignored
    assert await trader.balance() == D("25.0000")


async def test_a_balance_without_breakdown_has_no_shards(signer):
    trader = trader_with(lambda r: httpx.Response(200, json={"balance": 500}), signer)
    assert await trader.balances() == (D("5.00"), {})


@pytest.mark.parametrize(
    ("value", "expected"), [(3, 3), (0, 0), (None, None), ("3", None), (True, None)]
)
async def test_market_exchange_index(signer, value, expected):
    market = {"market": {"ticker": "T", **({} if value is None else {"exchange_index": value})}}
    trader = trader_with(lambda r: httpx.Response(200, json=market), signer)
    assert await trader.market_exchange_index("T") == expected
