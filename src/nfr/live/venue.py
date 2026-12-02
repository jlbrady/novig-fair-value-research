"""Kalshi trading client for the live executor. The only module that sends a venue write.

It can do exactly one write, Create Order (V2) ``POST /portfolio/events/orders``, always as
an ``immediate_or_cancel`` limit order (it fills now at the limit or better, or not at all;
it never rests on the book, so nothing ever needs cancelling). Everything else is a read.
``tests/test_safety.py`` fails the build if a write call appears anywhere else.

Kalshi's V2 order model prices everything on the YES leg: ``side="bid"`` buys YES at
``price``; ``side="ask"`` sells YES at ``price``, which for an account without a YES position
opens a NO position at ``1 - price``. ``order_for_contract`` does that mapping, and the
executor verifies each fill's ``outcome_side`` afterwards and disarms on any mismatch.

Field names follow docs.kalshi.com as read on 2026-12-01 (fixed-point strings: prices in
dollars with 4 decimals, counts with 2).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import serialization

from nfr.kalshi import Signer
from nfr.safety import ORDER_CREATE_PATH

DEFAULT_API_BASE = "https://external-api.kalshi.com/trade-api/v2"
ORDER_ROUTE = "/portfolio/events/orders"
TIME_IN_FORCE = "immediate_or_cancel"
SELF_TRADE_PREVENTION = "taker_at_cross"
PRICE_QUANTUM = Decimal("0.0001")
COUNT_QUANTUM = Decimal("0.01")


class VenueError(RuntimeError):
    """A venue request that failed.

    ``ambiguous`` means the order may have been accepted anyway (transport failure, timeout,
    5xx, 409 duplicate): the executor records it as ``unknown`` and disarms rather than
    retrying. ``auth`` means the key was refused (revoked, wrong scopes): disarm too.
    """

    def __init__(self, message: str, *, status: int | None = None, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code

    @property
    def ambiguous(self) -> bool:
        return self.status is None or self.status >= 500 or self.status in {408, 409}

    @property
    def auth(self) -> bool:
        return self.status in {401, 403}


class VenueRefusal(VenueError):
    """The venue answered that it placed nothing (an explicit refusal code): never ambiguous,
    whatever the HTTP status (Novig answers MARKET_CLOSED with 409, which on Kalshi would
    mean a duplicate)."""

    @property
    def ambiguous(self) -> bool:
        return False

    @property
    def auth(self) -> bool:
        return self.code in {"SCOPE_INSUFFICIENT", "KYC_REQUIRED"} or super().auth


@dataclass(frozen=True)
class VenueOrder:
    """The YES-leg order that buys ``count`` contracts of ``contract_side`` at most at
    ``contract_price`` each."""

    ticker: str
    contract_side: str  # "yes" | "no"
    contract_price: Decimal
    count: Decimal
    client_order_id: str

    @property
    def book_side(self) -> str:
        return "bid" if self.contract_side == "yes" else "ask"

    @property
    def order_price(self) -> Decimal:
        """The YES price sent: the contract price for YES, its complement for NO."""

        return (
            self.contract_price if self.contract_side == "yes" else Decimal(1) - self.contract_price
        )

    def body(self) -> dict[str, Any]:
        if self.contract_side not in {"yes", "no"}:
            raise ValueError(f"unknown contract side {self.contract_side!r}")
        if not Decimal(0) < self.contract_price < Decimal(1):
            raise ValueError("contract price must be in (0, 1)")
        if self.count <= 0 or self.count != self.count.to_integral_value():
            raise ValueError("count must be a positive whole number of contracts")
        return {
            "ticker": self.ticker,
            "side": self.book_side,
            "count": str(self.count.quantize(COUNT_QUANTUM)),
            "price": str(self.order_price.quantize(PRICE_QUANTUM)),
            "time_in_force": TIME_IN_FORCE,
            "self_trade_prevention_type": SELF_TRADE_PREVENTION,
            "client_order_id": self.client_order_id,
            "post_only": False,
            "reduce_only": False,
            "cancel_order_on_pause": True,
        }


def order_for_contract(
    ticker: str, contract_side: str, contract_price: Decimal, count: Decimal, client_order_id: str
) -> VenueOrder:
    return VenueOrder(
        ticker=ticker,
        contract_side=contract_side,
        contract_price=Decimal(contract_price),
        count=Decimal(count),
        client_order_id=client_order_id,
    )


def dollars(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return result if result.is_finite() else None


def load_trade_signer(environ=None) -> tuple[Signer | None, str | None]:
    """The trade key's signer, or ``(None, reason)``. Reads only the dedicated trade key
    (``KALSHI_TRADE_KEY_ID`` / ``KALSHI_TRADE_KEY_PATH``), never the old research key."""

    env = os.environ if environ is None else environ
    key_id = (env.get("KALSHI_TRADE_KEY_ID") or "").strip()
    raw_path = (env.get("KALSHI_TRADE_KEY_PATH") or "").strip()
    if not key_id or not raw_path:
        return None, "trade key not configured (KALSHI_TRADE_KEY_ID / KALSHI_TRADE_KEY_PATH)"
    path = Path(raw_path)
    if not path.is_file():
        return None, "trade key file not found at KALSHI_TRADE_KEY_PATH"
    try:
        key = serialization.load_pem_private_key(path.read_bytes(), password=None)
        return Signer(key_id, key), None
    except (TypeError, ValueError) as error:
        return None, f"trade key unreadable: {type(error).__name__}"


class KalshiTrader:
    """Authenticated Kalshi access for the executor: one write (create order) and reads."""

    def __init__(self, http: httpx.AsyncClient, signer: Signer, api_base: str = DEFAULT_API_BASE):
        self.http, self.signer = http, signer
        self.api_base = api_base.rstrip("/")

    def _url(self, route: str) -> str:
        if not route.startswith("/") or "://" in route or "?" in route:
            raise ValueError("use a relative route and separate params")
        return self.api_base + route

    async def _read(self, route: str, params=None, *, signed: bool = True) -> dict[str, Any]:
        url = self._url(route)
        headers = self.signer.headers("GET", urlsplit(url).path) if signed else {}
        try:
            response = await self.http.get(url, params=params, headers=headers)
        except httpx.HTTPError as error:
            raise VenueError(f"GET {route} failed: {type(error).__name__}") from error
        return _json_or_raise(response, f"GET {route}")

    async def create_order(self, order: VenueOrder) -> dict[str, Any]:
        """Send one immediate-or-cancel limit order. Raises ``VenueError`` on any failure."""

        url = self._url(ORDER_ROUTE)
        path = urlsplit(url).path
        if path != ORDER_CREATE_PATH:
            raise VenueError(f"order path {path} is not the allow-listed {ORDER_CREATE_PATH}")
        body = order.body()
        headers = self.signer.headers("POST", path)
        try:
            response = await self.http.post(url, json=body, headers=headers)
        except httpx.HTTPError as error:
            raise VenueError(f"order submission failed: {type(error).__name__}") from error
        payload = _json_or_raise(response, "create order")
        order_payload = payload.get("order") if isinstance(payload.get("order"), dict) else payload
        if not isinstance(order_payload, dict) or not order_payload.get("order_id"):
            # Accepted (2xx) but unreadable: the order may exist. Ambiguous by definition.
            raise VenueError("order response has no order_id", status=None)
        return order_payload

    async def get_order(self, order_id: str) -> dict[str, Any]:
        payload = await self._read(f"/portfolio/orders/{order_id}")
        return payload.get("order") or {}

    async def orders_for_ticker(self, ticker: str) -> list[dict[str, Any]]:
        payload = await self._read("/portfolio/orders", {"ticker": ticker, "limit": 100})
        return list(payload.get("orders") or [])

    async def fills(self, order_id: str) -> list[dict[str, Any]]:
        payload = await self._read("/portfolio/fills", {"order_id": order_id, "limit": 100})
        return list(payload.get("fills") or [])

    async def balance(self) -> Decimal | None:
        return (await self.balances())[0]

    async def balances(self) -> tuple[Decimal | None, dict[int, Decimal]]:
        """``(total, {exchange_index: balance})``.

        Kalshi keeps a balance per exchange shard, and an API order spends only the balance on
        its market's shard ("an order sent through the API is not funded from your other
        balances", docs.kalshi.com/getting_started/balances). ``balance_breakdown`` lists
        every shard; an empty dict means the venue did not report one.
        """

        payload = await self._read("/portfolio/balance")
        total = dollars(payload.get("balance_dollars"))
        if total is None and isinstance(payload.get("balance"), int):
            total = Decimal(payload["balance"]) / 100
        shards: dict[int, Decimal] = {}
        for item in payload.get("balance_breakdown") or []:
            index, amount = item.get("exchange_index"), dollars(item.get("balance"))
            if isinstance(index, int) and amount is not None:
                shards[index] = amount
        return total, shards

    async def market_exchange_index(self, ticker: str) -> int | None:
        """The exchange shard a market trades on (``exchange_index``), or None."""

        index = (await self.market(ticker)).get("exchange_index")
        return index if isinstance(index, int) and not isinstance(index, bool) else None

    async def positions(self) -> list[dict[str, Any]]:
        payload = await self._read("/portfolio/positions", {"limit": 1000})
        return list(payload.get("market_positions") or [])

    async def orderbook(self, ticker: str) -> dict[str, Any]:
        """The market's current bids (public GET): ``{"yes_dollars": [[price, size], ...],
        "no_dollars": [...]}``, prices and sizes as fixed-point strings."""

        payload = await self._read(f"/markets/{ticker}/orderbook", signed=False)
        book = payload.get("orderbook_fp")
        return book if isinstance(book, dict) else {}

    async def market(self, ticker: str) -> dict[str, Any]:
        payload = await self._read(f"/markets/{ticker}", signed=False)
        market = payload.get("market")
        return market if isinstance(market, dict) else payload


def _json_or_raise(response: httpx.Response, label: str) -> dict[str, Any]:
    if response.status_code >= 400:
        code = message = None
        try:
            body = response.json()
            error = body.get("error") if isinstance(body.get("error"), dict) else body
            code, message = error.get("code"), error.get("message")
        except (ValueError, AttributeError):
            pass
        raise VenueError(
            f"{label}: HTTP {response.status_code} {code or ''} {message or ''}".strip(),
            status=response.status_code,
            code=code,
        )
    try:
        payload = response.json()
    except ValueError as error:
        raise VenueError(f"{label}: non-JSON response", status=None) from error
    if not isinstance(payload, dict):
        raise VenueError(f"{label}: unexpected response shape", status=None)
    return payload


def executable_offer(
    book: dict[str, Any], contract_side: str, limit: Decimal
) -> tuple[Decimal | None, Decimal]:
    """``(best price to buy contract_side, contracts available at or below limit)`` (pure).

    Kalshi's book lists bids only. Buying YES at ``p`` is matched by NO bids at ``1 - p`` or
    more, and buying NO at ``p`` by YES bids at ``1 - p`` or more. ``(None, 0)`` when the
    opposite side has no bids or the book cannot be read.
    """

    opposite = {"yes": "no_dollars", "no": "yes_dollars"}.get(contract_side)
    levels = book.get(opposite) if opposite else None
    best: Decimal | None = None
    size = Decimal(0)
    for level in levels if isinstance(levels, list) else []:
        try:
            bid, quantity = Decimal(str(level[0])), Decimal(str(level[1]))
        except (IndexError, TypeError, ValueError, InvalidOperation):
            continue
        if not Decimal(0) < bid < Decimal(1) or quantity <= 0:
            continue
        cost = Decimal(1) - bid
        best = cost if best is None or cost < best else best
        if cost <= limit:
            size += quantity
    return best, size
