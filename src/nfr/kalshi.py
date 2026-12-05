"""Read-only Kalshi API and fixed-point aggregated YES/NO books."""

import asyncio
import base64
import json
from datetime import UTC, datetime
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from time import time
from urllib.parse import urlsplit

import httpx
import websockets
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from nfr.domain import BookLevel, BookState
from nfr.safety import assert_signable

D = Decimal


def number(value):
    result = D(str(value))
    if not result.is_finite():
        raise ValueError("nonfinite fixed point")
    return result


def ticks_from_market(market):
    ticks = set()
    for interval in market["price_ranges"]:
        start, end, step = (number(interval[k]) for k in ("start", "end", "step"))
        if step <= 0 or not 0 <= start <= end <= 1 or (end - start) / step > 100000:
            raise ValueError("invalid tick range")
        price = start
        while price <= end:
            if 0 < price < 1:
                ticks.add(price)
            price += step
    if not ticks:
        raise ValueError("missing legal price ranges")
    return ticks


class Signer:
    def __init__(self, key_id, private_key):
        if not isinstance(private_key, rsa.RSAPrivateKey):
            raise TypeError("Kalshi requires an RSA private key")
        self.key_id, self.private_key = key_id, private_key

    def headers(self, method, path, timestamp_ms=None):
        # nfr.safety: GET anywhere, plus only the one allow-listed order-create write. Amend,
        # cancel, transfer and key routes can never be signed here.
        assert_signable(method, path)
        timestamp = str(timestamp_ms if timestamp_ms is not None else int(time() * 1000))
        message = (timestamp + method.upper() + path.split("?")[0]).encode()
        signature = self.private_key.sign(
            message,
            padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.DIGEST_LENGTH),
            hashes.SHA256(),
        )
        return {
            "KALSHI-ACCESS-KEY": self.key_id,
            "KALSHI-ACCESS-TIMESTAMP": timestamp,
            "KALSHI-ACCESS-SIGNATURE": base64.b64encode(signature).decode(),
        }


def fee_per_contract(price, quantity, strategy):
    """Conservative single-fill estimate; no accumulator rebate or maker economics assumed."""
    if quantity <= 0 or not 0 < price < 1:
        raise ValueError("invalid fee inputs")
    if strategy.fee_type not in {
        "quadratic",
        "quadratic_with_maker_fees",
        "quadratic_with_combo_maker_fees",
    }:
        return None
    model_fee = strategy.fee_coefficient * strategy.fee_multiplier * quantity * price * (1 - price)
    trade_fee = model_fee.quantize(D(".000001"), rounding=ROUND_CEILING)
    precision = strategy.balance_precision
    debit = price * quantity + trade_fee
    aligned = (debit / precision).to_integral_value(rounding=ROUND_CEILING) * precision
    return (aligned - price * quantity) / quantity


class Book:
    def __init__(self, market_ticker, event_ticker=None):
        self.event_ticker = event_ticker
        self.market_id = market_ticker
        self.outcome_ids = ("yes", "no")
        self.levels = {"yes": {}, "no": {}}
        self.state = BookState.INITIALIZING
        self.last_received = None
        self.sid = self.seq = None
        self.market_status = "unknown"
        self.event_status = "UNKNOWN"

    def invalidate(self, state=BookState.INVALID):
        self.state = state
        self.levels = {"yes": {}, "no": {}}
        self.seq = self.sid = None

    def bootstrap_lifecycle(self, market_status, event_status):
        self.market_status, self.event_status = market_status, event_status

    def snapshot(self, payload, received):
        try:
            if (
                payload["type"] != "orderbook_snapshot"
                or payload["msg"]["market_ticker"] != self.market_id
            ):
                raise ValueError("wrong snapshot")
            levels = {"yes": {}, "no": {}}
            for side, ladder in levels.items():
                for price, size in payload["msg"].get(side + "_dollars_fp", []):
                    price, size = number(price), number(size)
                    if not 0 < price < 1 or size < 0 or price in ladder:
                        raise ValueError("invalid/duplicate snapshot level")
                    if size:
                        ladder[price] = size
            if payload["seq"] < 1 or payload["sid"] < 1:
                raise ValueError("invalid sequence")
            self.levels, self.sid, self.seq = levels, payload["sid"], payload["seq"]
            self.last_received, self.state = received, BookState.READY
        except (KeyError, TypeError, ValueError, InvalidOperation):
            self.invalidate()
            raise

    def apply(self, payload, received, previous_subscription_sequence=None):
        try:
            msg = payload["msg"]
            if payload["type"] in {"event_fee_update", "event_lifecycle"}:
                if self.event_ticker is None or msg.get("event_ticker") == self.event_ticker:
                    self.market_status, self.event_status = "unknown", "UNKNOWN"
                    self.invalidate(BookState.INITIALIZING)
                return
            if msg.get("market_ticker") != self.market_id:
                return
            if payload["type"] == "market_lifecycle_v2":
                self.market_status = (
                    "unknown"  # reconcile authoritative market/status before readiness
                )
                self.event_status = "UNKNOWN"
                self.invalidate(BookState.INITIALIZING)
                return
            if payload["type"] != "orderbook_delta":
                raise ValueError("unknown book message")
            if self.state != BookState.READY:
                return
            if (
                payload["sid"] != self.sid
                or payload["seq"]
                != (
                    self.seq
                    if previous_subscription_sequence is None
                    else previous_subscription_sequence
                )
                + 1
                or received < self.last_received
            ):
                raise ValueError("sequence discontinuity")
            side, price, delta = msg["side"], number(msg["price_dollars"]), number(msg["delta_fp"])
            if side not in self.levels or not 0 < price < 1:
                raise ValueError("invalid delta")
            size = self.levels[side].get(price, D(0)) + delta
            if size < 0:
                raise ValueError("negative level")
            if size:
                self.levels[side][price] = size
            else:
                self.levels[side].pop(price, None)
            self.seq, self.last_received = payload["seq"], received
        except (KeyError, TypeError, ValueError, InvalidOperation):
            self.invalidate()
            raise

    @property
    def records(self):
        return [
            BookLevel(side=s, price=p, contracts=q)
            for s in ("yes", "no")
            for p, q in sorted(self.levels[s].items())
        ]

    def prices(self, side):
        if side not in self.levels:
            raise ValueError("unknown contract side")
        opposite = "no" if side == "yes" else "yes"
        bid = max(self.levels[side], default=None)
        other = max(self.levels[opposite], default=None)
        return bid, 1 - other if other is not None else None, self.levels[opposite].get(other, D(0))

    def liquidity_metrics(self, side, ticks, window_ticks=2):
        bid, ask, size = self.prices(side)
        legal = sorted(ticks)
        near = spread = None
        if ask in legal:
            stop = legal[min(legal.index(ask) + window_ticks, len(legal) - 1)]
            opposite = "no" if side == "yes" else "yes"
            near = sum(q for p, q in self.levels[opposite].items() if ask <= 1 - p <= stop)
        if bid in legal and ask in legal:
            spread = legal.index(ask) - legal.index(bid)
        return {
            "best_level_contracts": size,
            "near_touch_contracts": near,
            "window_ticks": window_ticks,
            "spread_ticks": spread,
        }


class KalshiReadError(RuntimeError):
    """A Kalshi read that produced no usable response: transport failure or non-JSON body.

    A ``RuntimeError`` so every caller that already treats a non-200 read as a per-request
    failure (skip that series/ticker this cycle) treats these the same way instead of the
    exception escaping and aborting the whole scan cycle (bug hunt H3).
    """


class KalshiClient:
    """GET and signed WebSocket capture only; no order submission methods."""

    def __init__(self, http, settings, store, signer=None):
        self.http, self.settings, self.store, self.signer = http, settings, store, signer
        # Kalshi's rate-limit headers by route, from the latest response that carried any
        # (cacheable 200s usually carry none; a 429 always does). Includes x-ratelimit-cost.
        self.rate_limits: dict[str, dict[str, str]] = {}

    def auth(self):
        if self.signer is None:
            key_id = self.settings.kalshi_api_key_id.get_secret_value()
            path = self.settings.kalshi_private_key_path
            if not key_id or path is None:
                raise ValueError("Kalshi key ID and RSA private key path required")
            key = serialization.load_pem_private_key(path.read_bytes(), password=None)
            self.signer = Signer(key_id, key)
        return self.signer

    async def get(self, route, params=None, private=False):
        if not route.startswith("/") or "://" in route or "?" in route:
            raise ValueError("use a relative route and separate params")
        url = self.settings.kalshi_api_base + route
        headers = self.auth().headers("GET", urlsplit(url).path) if private else {}
        try:
            response = await self.http.get(url, params=params, headers=headers)
        except httpx.HTTPError as error:
            raise KalshiReadError(f"Kalshi read failed: {type(error).__name__}") from error
        received = datetime.now(UTC)
        rate_limit = {
            key.lower(): value
            for key, value in response.headers.items()
            if key.lower()
            in {
                "retry-after",
                "x-ratelimit-cost",
                "x-ratelimit-limit",
                "x-ratelimit-remaining",
                "x-ratelimit-reset",
            }
        }
        if rate_limit:
            self.rate_limits[route] = rate_limit
        self.store.raw(
            "kalshi_rest",
            response.text,
            received,
            {"route": route, "status": response.status_code, "rate_limit_headers": rate_limit},
        )
        if response.status_code != 200:
            raise RuntimeError(f"Kalshi read HTTP {response.status_code}; response retained")
        try:
            return response.json()
        except ValueError as error:
            raise KalshiReadError("Kalshi read returned a non-JSON body; response retained") from (
                error
            )

    async def events(self, **filters):
        return await self.get("/events", filters)

    async def markets(self, **filters):
        return await self.get("/markets", filters)

    async def market(self, ticker):
        return await self.get("/markets/" + ticker)

    async def series(self, ticker):
        return await self.get("/series/" + ticker)

    async def orderbook(self, ticker):
        # REST observation only: must not bootstrap incremental WS state with this unsequenced response.
        return await self.get("/markets/" + ticker + "/orderbook")

    async def reconciliation(self):
        return {
            "orders": await self.get("/portfolio/orders", {"limit": 100}, private=True),
            "fills": await self.get("/portfolio/fills", {"limit": 100}, private=True),
            "complete": False,
        }

    async def stream(self, market_tickers, on_frame, on_disconnect, max_connections=3):
        # One channel subscription for all markets; SubscriptionBooks validates shared sequences.
        for attempt in range(max_connections):
            try:
                headers = self.auth().headers("GET", urlsplit(self.settings.kalshi_ws_url).path)
                async with websockets.connect(
                    self.settings.kalshi_ws_url,
                    additional_headers=headers,
                    ping_interval=15,
                    ping_timeout=15,
                ) as ws:
                    await ws.send(
                        json.dumps(
                            {
                                "id": 1,
                                "cmd": "subscribe",
                                "params": {
                                    "channels": ["orderbook_delta"],
                                    "market_tickers": list(market_tickers),
                                },
                            }
                        )
                    )
                    await ws.send(
                        json.dumps(
                            {
                                "id": 2,
                                "cmd": "subscribe",
                                "params": {"channels": ["market_lifecycle_v2"]},
                            }
                        )
                    )
                    async for raw in ws:
                        received = datetime.now(UTC)
                        self.store.raw("kalshi_ws", raw, received)
                        await on_frame(json.loads(raw), received)
            except (OSError, websockets.exceptions.WebSocketException, RuntimeError):
                pass
            finally:
                await on_disconnect()
            if attempt + 1 < max_connections:
                await asyncio.sleep(min(2**attempt, 8))


class SubscriptionBooks:
    """Validate ALL sequenced messages by sid, then route to market-local ladders."""

    def __init__(self, books):
        self.books = {b.market_id: b for b in books}
        self.sequences = {}
        self.last_received = None

    def disconnect(self):
        for book in self.books.values():
            book.invalidate(BookState.DISCONNECTED)
        self.sequences.clear()
        self.last_received = None

    def apply(self, payload, received):
        try:
            if self.last_received is not None and received < self.last_received:
                raise ValueError("receipt order reversed")
            self.last_received = received
            sid, seq = payload.get("sid"), payload.get("seq")
            previous = self.sequences.get(sid)
            if seq is not None:
                if type(sid) is not int or type(seq) is not int or sid < 1 or seq < 1:
                    raise ValueError("invalid subscription sequence")
                if previous is not None and seq != previous + 1:
                    raise ValueError("subscription gap or duplicate")
                self.sequences[sid] = seq
            kind = payload.get("type")
            if kind == "error":
                raise ValueError("server subscription error")
            msg = payload.get("msg", {})
            book = self.books.get(msg.get("market_ticker"))
            if kind in {"orderbook_snapshot", "orderbook_delta"}:
                if book is None or seq is None:
                    raise ValueError("unexpected or unsequenced book frame")
                if kind == "orderbook_snapshot":
                    book.snapshot(payload, received)
                else:
                    if previous is None or book.state != BookState.READY:
                        raise ValueError("delta before synchronized snapshot")
                    book.apply(payload, received, previous_subscription_sequence=previous)
            elif kind == "market_lifecycle_v2" and book:
                book.apply(payload, received)
            elif kind in {"event_fee_update", "event_lifecycle"}:
                for book in self.books.values():
                    book.apply(payload, received)
        except (KeyError, TypeError, ValueError, InvalidOperation):
            for book in self.books.values():
                book.invalidate()
            raise
