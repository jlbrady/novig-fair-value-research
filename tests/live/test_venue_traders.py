"""Novig and ProphetX order clients against fake HTTP (no network, nothing is ever sent).

Multi-venue live trading (docs/LIVE_MULTI_VENUE.md) is built but not live: these pin each
client to exactly one write with exactly one time-in-force, and pin how answers are read.
"""

import base64
import hashlib
import json
from decimal import Decimal
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from nfr import safety
from nfr.live import novig_trader as nv
from nfr.live import prophetx_trader as px
from nfr.live.venue import VenueError, VenueRefusal

D = Decimal
OUTCOME = "3f2504e0-4f89-11d3-9a0c-0305e82c3301"
OTHER = "9b2c1e44-0000-4000-8000-000000000001"


class Response:
    def __init__(self, status, payload=None, text=None):
        self.status_code, self._payload, self.text = status, payload, text or json.dumps(payload)

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class Http:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    async def post(self, url, **kw):
        self.calls.append(("POST", url, kw))
        return self._next()

    async def get(self, url, **kw):
        self.calls.append(("GET", url, kw))
        return self._next()

    def _next(self):
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


async def no_sleep(_seconds):
    return None


# -- safety gates ---------------------------------------------------------------------------


def test_live_venues_default_to_kalshi_only_and_ignore_unknown_names():
    assert safety.live_venues({}) == {"kalshi"}
    assert safety.live_venues({"LIVE_VENUES": "kalshi, Novig ,prophetx"}) == {
        "kalshi",
        "novig",
        "prophetx",
    }
    assert safety.live_venues({"LIVE_VENUES": "polymarket,novig"}) == {"novig"}
    assert safety.live_venues({"LIVE_VENUES": ""}) == frozenset()


@pytest.mark.parametrize(
    ("venue", "method", "path"),
    [
        ("novig", "DELETE", "/v3/orders"),
        ("novig", "POST", "/v3/orders/batch"),
        ("novig", "POST", "/v3/account/subaccounts"),
        ("prophetx", "POST", "/partner/v4/mm/cancel_order"),
        ("prophetx", "POST", "/partner/v4/mm/submit_multiple_orders"),
        ("kalshi", "POST", "/v3/orders"),
        ("polymarket", "POST", "/order"),
    ],
)
def test_only_each_venues_order_create_route_is_writable(venue, method, path):
    with pytest.raises(safety.LiveTradingDisabled):
        safety.assert_venue_write(venue, method, path)


def test_the_two_order_create_routes_pass():
    safety.assert_venue_write("novig", "POST", "/v3/orders")
    safety.assert_venue_write("prophetx", "post", "/partner/v4/mm/submit_order")


# -- Novig ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("price", "ok"),
    [
        ("0.001", True),
        ("0.050", True),
        ("0.051", False),
        ("0.055", True),
        ("0.665", True),
        ("0.667", False),
        ("0.945", True),
        ("0.950", True),
        ("0.999", True),
        ("0.4875", False),
        ("1.000", False),
    ],
)
def test_novig_price_grid(price, ok):
    assert nv.on_grid(D(price)) is ok


def test_novig_order_body_is_ioc_in_cent_contracts():
    order = nv.NovigOrder(
        OUTCOME, D("0.485"), nv.contracts_to_qty(D("2.0618")), nv.client_id_for("t1")
    )
    assert order.body() == {
        "outcomeId": OUTCOME,
        "price": "0.485",
        "qty": 206,
        "tif": "IOC",
        "clientId": nv.client_id_for("t1"),
    }
    assert order.contracts == D("2.06") and order.max_cost == D("0.99910")
    with pytest.raises(ValueError):
        nv.NovigOrder(OUTCOME, D("0.667"), 100, nv.client_id_for("t1")).body()
    with pytest.raises(ValueError):
        nv.NovigOrder("market-123", D("0.5"), 100, nv.client_id_for("t1")).body()


def test_novig_signer_signs_get_and_exactly_the_order_post():
    signer = nv.NovigTradeSigner("kid", Ed25519PrivateKey.generate())
    assert "Novig-Signature" in signer.headers("GET", "/v3/orders/abc")
    assert "Novig-Signature" in signer.headers("POST", "/v3/orders", b'{"x":1}')
    for method, path in [
        ("DELETE", "/v3/orders/abc"),
        ("POST", "/v3/orders/batch"),
        ("POST", "/v3/keys"),
        ("PATCH", "/v3/orders"),
    ]:
        with pytest.raises(safety.LiveTradingDisabled):
            signer.headers(method, path)


def test_novig_book_offer_crosses_the_other_outcomes_bids():
    book = {
        "orders": {
            OUTCOME: [{"price": "0.40", "qty": 900}],
            OTHER: [{"price": "0.515", "qty": 19600}, {"price": "0.50", "qty": 5000}],
        }
    }
    assert nv.book_offer(book, OUTCOME, D("0.485")) == (D("0.485"), D("196"))
    assert nv.book_offer(book, OUTCOME, D("0.49")) == (D("0.485"), D("196"))
    assert nv.book_offer(book, OUTCOME, D("0.50")) == (D("0.485"), D("246"))
    assert nv.book_offer(book, OUTCOME, D("0.48")) == (D("0.485"), D(0))
    assert nv.book_offer({"orders": {OUTCOME: []}}, OUTCOME, D("0.5")) == (None, D(0))


def test_novig_book_offer_skips_a_malformed_level_instead_of_raising():
    book = {
        "orders": {
            OUTCOME: [],
            OTHER: [
                {"price": "NaN", "qty": 100},
                {"price": "0.515", "qty": "NaN"},
                {"price": "0.515", "qty": 19600},
            ],
        }
    }
    assert nv.book_offer(book, OUTCOME, D("0.485")) == (D("0.485"), D("196"))


def trader(*responses):
    http = Http(*responses)
    return nv.NovigTrader(http, nv.NovigTradeSigner("kid", Ed25519PrivateKey.generate())), http


def order():
    return nv.NovigOrder(OUTCOME, D("0.485"), 206, nv.client_id_for("t1"))


async def test_novig_create_order_sends_one_signed_ioc_post():
    client, http = trader(Response(201, {"orderId": "ord-1", "clientId": "c"}))
    assert await client.create_order(order()) == "ord-1"
    [(method, url, kw)] = http.calls
    assert method == "POST" and url == "https://api.novig.com/v3/orders"
    assert json.loads(kw["content"])["tif"] == "IOC"
    assert kw["headers"]["Novig-Key-Id"] == "kid"


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (422, "INSUFFICIENT_BALANCE"),
        (409, "MARKET_CLOSED"),
        (400, "INVALID_PRICE"),
        (423, "MARKET_LOCKED"),
        (429, "RATE_LIMIT_EXCEEDED"),
    ],
)
async def test_novig_refusals_are_not_ambiguous(status, code):
    client, _ = trader(Response(status, {"code": code, "message": "x"}))
    with pytest.raises(VenueRefusal) as caught:
        await client.create_order(order())
    assert caught.value.ambiguous is False and caught.value.code == code


@pytest.mark.parametrize(
    "answer",
    [
        Response(500, {"code": "INTERNAL_ERROR"}),
        Response(201, {"clientId": "c"}),
        Response(502, None, "bad gateway"),
        Response(409, None, "<html>"),
    ],
)
async def test_novig_unclear_answers_are_ambiguous(answer):
    client, _ = trader(answer)
    with pytest.raises(VenueError) as caught:
        await client.create_order(order())
    assert caught.value.ambiguous is True


async def test_novig_scope_errors_count_as_key_problems():
    client, _ = trader(Response(403, {"code": "SCOPE_INSUFFICIENT"}))
    with pytest.raises(VenueRefusal) as caught:
        await client.create_order(order())
    assert caught.value.auth is True


async def test_novig_order_state_reads_remaining():
    client, _ = trader(
        Response(
            200,
            {
                "orderId": "ord-1",
                "status": "CANCELED",
                "qty": 206,
                "remaining": 6,
                "price": "0.485",
                "tif": "IOC",
            },
        )
    )
    state = await client.order("ord-1")
    assert state.terminal and state.filled_contracts == D(2)
    with pytest.raises(VenueError):
        nv.parse_order(
            {"orderId": "x", "status": "PARTIAL", "qty": 1, "remaining": 0, "price": "0.5"}
        )
    with pytest.raises(VenueError):
        nv.parse_order({"orderId": "x", "status": "OPEN", "qty": 1, "remaining": 2, "price": "0.5"})


# -- ProphetX -------------------------------------------------------------------------------


class Session:
    def __init__(self):
        self.logins, self.dropped = 0, 0

    async def bearer(self):
        self.logins += 1
        return "tok"

    def drop_session(self):
        self.dropped += 1


def px_trader(*responses):
    http = Http(*responses)
    session = Session()
    return px.ProphetXTrader(http, session, sleep=no_sleep), http, session


def px_order(stake="1.00"):
    return px.ProphetXOrder("strike-abc", 105, D(stake), px.external_id_for("t1"))


def test_prophetx_price_must_match_the_paper_probability():
    assert px.american_price(D("0.48780488"), "105") == 105
    assert px.american_price(D("0.67741935"), "-210") == -210
    with pytest.raises(ValueError):
        px.american_price(D("0.50"), "105")
    with pytest.raises(ValueError):
        px.american_price(D("0.5"), "100.5")


def test_prophetx_order_body_is_fill_or_kill_with_a_usd_stake():
    assert px_order("1.009").body() == {
        "strike_id": "strike-abc",
        "price": 105,
        "quantity": 1.0,
        "external_id": px.external_id_for("t1"),
        "order_strategy": "fillOrKill",
    }
    with pytest.raises(ValueError):
        px_order("0.99").body()


async def test_prophetx_submit_posts_once_to_the_allow_listed_path():
    answer = {
        "data": {
            "success": True,
            "order": {
                "order_id": "o1",
                "status": "inactive",
                "quantity": 1,
                "filled_quantity": 0,
                "open_quantity": 1,
            },
        }
    }
    client, http, _session = px_trader(Response(200, answer))
    state = await client.create_order(px_order())
    assert state.status == "inactive" and not state.done
    [(method, url, kw)] = http.calls
    assert method == "POST" and url == "https://cash.api.prophetx.co/partner/v4/mm/submit_order"
    assert kw["json"]["order_strategy"] == "fillOrKill"
    assert kw["headers"] == {"Authorization": "Bearer tok"}


@pytest.mark.parametrize(
    ("status", "ambiguous"),
    [(400, False), (403, False), (401, False), (500, True), (502, True), (409, True), (425, True)],
)
async def test_prophetx_refusals_and_ambiguous_answers(status, ambiguous):
    client, _, session = px_trader(Response(status, {"message": "order_invalid_profit"}))
    with pytest.raises(VenueError) as caught:
        await client.create_order(px_order())
    assert caught.value.ambiguous is ambiguous
    assert session.dropped == (1 if status == 401 else 0)


async def test_prophetx_transport_failure_is_ambiguous():
    client, _, _ = px_trader(TimeoutError("read timeout"))
    with pytest.raises(VenueError) as caught:
        await client.create_order(px_order())
    assert caught.value.ambiguous is True


@pytest.mark.parametrize(
    ("order", "done", "filled"),
    [
        ({"status": "inactive", "filled_quantity": 0, "open_quantity": 1}, False, D(0)),
        (
            {
                "status": "open",
                "matching_status": "unmatched",
                "filled_quantity": 0,
                "open_quantity": 1,
            },
            False,
            D(0),
        ),
        ({"status": "canceled", "filled_quantity": 0, "open_quantity": 0}, True, D(0)),
        ({"status": "invalid", "filled_quantity": 0, "open_quantity": 0}, True, D(0)),
        # A killed partial keeps status open with quantity rewritten to the filled stake.
        (
            {
                "status": "open",
                "matching_status": "fully_matched",
                "quantity": 0.6,
                "filled_quantity": 0.6,
                "open_quantity": 0,
            },
            True,
            D("0.6"),
        ),
    ],
)
def test_prophetx_order_states(order, done, filled):
    state = px.parse_order({"data": {"order_id": "o1", **order}})
    assert state.done is done and state.filled_quantity == filled


def test_prophetx_unknown_status_is_refused():
    with pytest.raises(VenueError):
        px.parse_order({"data": {"order_id": "o1", "status": "partially_filled"}})


async def test_prophetx_reads_are_limited_to_order_balance_and_positions():
    client, http, _ = px_trader(Response(200, {"data": {"balance": 25.5}}))
    assert await client.balance() == D("25.5")
    assert http.calls[0][1].endswith("/v4/mm/get_balance")
    with pytest.raises(ValueError):
        await client._read("/v4/mm/get_trades", "x")


# -- go-live reads: query signing, order lookups ---------------------------------------------

VECTORS = Path(__file__).resolve().parents[1] / "fixtures/venues/novig_signing_queries.json"


def test_novig_canonical_query_matches_all_published_signing_vectors():
    vectors = json.loads(VECTORS.read_text())["vectors"]
    assert len(vectors) == 30
    for vector in vectors:
        assert nv.canonical_query(vector["query"]) == vector["canonical_query"], vector["id"]


async def test_novig_order_lookup_signs_the_query_it_sends():
    key = Ed25519PrivateKey.generate()
    http = Http(Response(200, {"items": [{"orderId": "o1", "clientId": "c1"}], "next": None}))
    client = nv.NovigTrader(http, nv.NovigTradeSigner("kid", key))
    assert await client.orders(OUTCOME, "FILLED") == [{"orderId": "o1", "clientId": "c1"}]
    method, url, kw = http.calls[0]
    assert method == "GET"
    path, query = url.removeprefix(nv.API_BASE).split("?")
    assert path == "/v3/orders" and query == f"limit=100&outcome={OUTCOME}&status=FILLED"
    headers = kw["headers"]
    signed = "\n".join(
        [
            "NOVIG-V3",
            headers["Novig-Timestamp"],
            "GET",
            "/v3/orders",
            query,
            hashlib.sha256(b"").hexdigest(),
        ]
    ).encode()
    key.public_key().verify(base64.b64decode(headers["Novig-Signature"]), signed)
    with pytest.raises(ValueError):
        await client.orders(OUTCOME, "ANY")


async def test_novig_fills_and_position_history_are_reads():
    client, http = trader(
        Response(200, {"items": [{"orderId": "o1", "qty": 200, "cost": "0.97", "fee": "0.015"}]}),
        Response(200, {"items": [{"positionId": "p", "result": "WIN", "resettled": True}]}),
    )
    assert (await client.fills(order_id="o1"))[0]["fee"] == "0.015"
    assert (await client.position_history("m1"))[0]["resettled"] is True
    assert [c[0] for c in http.calls] == ["GET", "GET"]
    assert "/v3/portfolio/fills?limit=100&order=o1" in http.calls[0][1]
    assert "/v3/history/positions?market=m1" in http.calls[1][1]
    with pytest.raises(ValueError):
        await client.fills()
    signer = nv.NovigTradeSigner("kid", Ed25519PrivateKey.generate())
    with pytest.raises(ValueError):
        signer.headers("POST", "/v3/orders", b"{}", query="a=1")


async def test_prophetx_order_history_lookup():
    client, http, _ = px_trader(
        Response(200, {"data": {"orders": [{"order_id": "o9", "external_id": "ssd-x"}]}})
    )
    assert await client.order_history(1_765_000_000) == [{"order_id": "o9", "external_id": "ssd-x"}]
    method, url, kw = http.calls[0]
    assert method == "GET" and url.endswith("/v4/mm/get_order_history")
    assert kw["params"] == {"from": 1_765_000_000, "limit": 100}


# -- review fixes (2026-12-03) --------------------------------------------------------------


async def test_novig_401_on_create_is_a_key_refusal_not_an_unclear_order():
    client, _ = trader(Response(401, {"code": "INVALID_SIGNATURE"}))
    with pytest.raises(VenueRefusal) as caught:
        await client.create_order(order())
    assert caught.value.ambiguous is False and caught.value.auth is True
    client, _ = trader(Response(401, None, "unauthorized"))  # no body: still a refusal
    with pytest.raises(VenueRefusal):
        await client.create_order(order())


def test_novig_order_without_remaining_is_unreadable():
    # docs.novig.com Order schema: `remaining` is required. Absent must never mean "filled".
    with pytest.raises(VenueError):
        nv.parse_order({"orderId": "x", "status": "FILLED", "qty": 1, "price": "0.5"})


class FailingSession(Session):
    async def bearer(self):
        raise RuntimeError("login HTTP 500")


async def test_prophetx_login_failure_before_sending_is_a_refusal_and_nothing_is_posted():
    http = Http()
    client = px.ProphetXTrader(http, FailingSession(), sleep=no_sleep)
    with pytest.raises(VenueRefusal) as caught:
        await client.create_order(px_order())
    assert caught.value.ambiguous is False and "nothing sent" in str(caught.value)
    assert http.calls == []
    with pytest.raises(VenueError):  # reads: a plain venue error the engine already handles
        await client.order("o1")


async def test_prophetx_open_order_read_without_open_quantity_is_unreadable():
    answer = {"data": {"order_id": "o1", "status": "open", "filled_quantity": 0}}
    client, _, _ = px_trader(Response(200, answer))
    with pytest.raises(VenueError):
        await client.order("o1")
    # The submit answer (first state) may omit it: still readable there.
    state = px.parse_order({"data": {"order": {"order_id": "o1", "status": "inactive"}}})
    assert state.status == "inactive" and not state.done


async def test_prophetx_concurrent_callers_share_one_login():
    import asyncio

    from nfr.venues.prophetx import ProphetXReader

    logins = []

    class LoginHttp:
        async def post(self, url, **kw):
            logins.append(url)
            await asyncio.sleep(0)
            return Response(
                200, {"data": {"access_token": f"t{len(logins)}", "access_expire_time": 9e12}}
            )

    reader = ProphetXReader(
        LoginHttp(), {"access_key": "a", "secret_key": "s"}, sleep=no_sleep, clock=lambda: 1.0
    )
    tokens = await asyncio.gather(*(reader.bearer() for _ in range(5)))
    assert len(logins) == 1 and set(tokens) == {"t1"}
