"""Novig real-money order client (multi-venue live trading; docs/LIVE_MULTI_VENUE.md).

NOT LIVE: nothing constructs this client unless ``novig`` is listed in the server's
``LIVE_VENUES`` and a Novig **trading** key (bound to one funded subaccount) is installed for
the executor. Novig management keys cannot place orders (docs.novig.com/api/api-keys).

It can send exactly one write, order create (``nfr.safety.NOVIG_ORDER_CREATE_PATH``),
always ``tif: "IOC"``: it fills now at the limit or better, the remainder is cancelled by the
exchange, nothing rests, so nothing ever needs cancelling. Reads: the public order book, the
order (a GET of that path plus the order id) and the subaccount's positions. No cancel, batch, key,
subaccount or funding route exists here (``tests/test_safety.py``).

Novig specifics (docs.novig.com, read 2026-12-02):

* Buying an outcome crosses the best bid on the *other* outcome: ask = 1 - that bid.
* ``price`` is a decimal-probability string on the exchange grid (0.001-0.050 by 0.001,
  0.055-0.945 by 0.005, 0.950-0.999 by 0.001); off-grid is ``INVALID_PRICE``.
* ``qty`` is an integer count of 1-cent contracts: one $1-payout contract = 100 qty.
* ``201`` returns only ``{"orderId", "clientId"}``: queued, not filled. Fills are read after
  (``remaining``; there is no PARTIALLY_FILLED status). A replayed POST always places again and
  ``clientId`` is not an idempotency key, so a lost answer is ambiguous: never resend.
"""

from __future__ import annotations

import base64
import json
import os
import uuid
from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
from time import time
from typing import Any
from urllib.parse import quote, unquote

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from nfr.live.venue import VenueError, VenueRefusal
from nfr.safety import NOVIG_ORDER_CREATE_PATH, assert_novig_read, assert_venue_write

API_BASE = "https://api.novig.com"
TIME_IN_FORCE = "IOC"
QTY_PER_CONTRACT = Decimal(100)  # one qty unit = $0.01 of payout
ONE = Decimal(1)
THOUSANDTH = Decimal("0.001")
ORDER_STATUSES = frozenset({"PENDING", "OPEN", "FILLED", "CANCELED", "REJECTED"})
TERMINAL_STATUSES = frozenset({"FILLED", "CANCELED", "REJECTED"})
# 4xx answers to a POST that the exchange states placed nothing (refusals, not ambiguity).
_REFUSALS = frozenset({400, 403, 404, 409, 413, 422, 423, 451})


def on_grid(price: Decimal) -> bool:
    """Is ``price`` a Novig price (docs.novig.com/api/concepts/money)?"""

    price = Decimal(price)
    if price != price.quantize(THOUSANDTH):
        return False
    if Decimal("0.001") <= price <= Decimal("0.050") or Decimal("0.950") <= price <= Decimal(
        "0.999"
    ):
        return True
    return Decimal("0.055") <= price <= Decimal("0.945") and (price * 1000) % 5 == 0


def contracts_to_qty(contracts: Decimal) -> int:
    """Whole 1-cent units for ``contracts`` $1-payout contracts (rounded down)."""

    return int((Decimal(contracts) * QTY_PER_CONTRACT).to_integral_value(rounding=ROUND_FLOOR))


def canonical_query(raw: str) -> str:
    """Line 5 of the NOVIG-V3 string to sign (docs.novig.com/api/signing, "canonical query").

    Split on ``&``, split each pair at the first ``=``, percent-decode (UTF-8; a bare ``+``
    stays ``+``), re-encode all but ``A-Z a-z 0-9 - . _ ~`` as uppercase ``%XX``, sort bytewise
    by name then value (repeats kept), join with ``&``.
    """

    if not raw:
        return ""
    pairs = []
    for part in raw.split("&"):
        name, _, value = part.partition("=")
        pairs.append(
            (
                quote(unquote(name, encoding="utf-8"), safe="-._~"),
                quote(unquote(value, encoding="utf-8"), safe="-._~"),
            )
        )
    pairs.sort(key=lambda pair: (pair[0].encode(), pair[1].encode()))
    return "&".join(f"{name}={value}" for name, value in pairs)


def query_string(params: dict | None) -> str:
    """The canonical query for read parameters; sent exactly as signed."""

    if not params:
        return ""
    return canonical_query(
        "&".join(
            f"{quote(str(k), safe='')}={quote(str(v), safe='')}"
            for k, v in params.items()
            if v is not None
        )
    )


@dataclass(frozen=True)
class NovigOrder:
    outcome_id: str
    price: Decimal  # probability paid per $1 payout, on the grid
    qty: int  # 1-cent contracts
    client_id: str

    def body(self) -> dict[str, Any]:
        if not on_grid(self.price):
            raise ValueError(f"price {self.price} is not on Novig's grid")
        if self.qty < 1:
            raise ValueError("qty must be at least 1 (one cent of payout)")
        uuid.UUID(self.outcome_id)  # an outcome id, never a market id (raises if not a uuid)
        uuid.UUID(self.client_id)
        return {
            "outcomeId": self.outcome_id,
            "price": f"{Decimal(self.price):.3f}",
            "qty": self.qty,
            "tif": TIME_IN_FORCE,
            "clientId": self.client_id,
        }

    @property
    def contracts(self) -> Decimal:
        return Decimal(self.qty) / QTY_PER_CONTRACT

    @property
    def max_cost(self) -> Decimal:
        return self.contracts * Decimal(self.price)


def client_id_for(demo_trade_id: str) -> str:
    """Deterministic uuid per signal (a label only: Novig does not deduplicate on it)."""

    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"ssd-live:{demo_trade_id}"))


def load_novig_trade_signer(environ=None) -> tuple[NovigTradeSigner | None, str | None]:
    """The executor-only Novig **trading** key (``NOVIG_TRADE_KEY_ID`` + ``_PATH``), or why not.

    Separate from ``NOVIG_KEY_ID`` (the owner's management key, used for paper settlement
    reads), which Novig does not allow to place orders.
    """

    env = os.environ if environ is None else environ
    key_id = (env.get("NOVIG_TRADE_KEY_ID") or "").strip()
    raw = (env.get("NOVIG_TRADE_KEY_PATH") or "").strip()
    if not key_id or not raw:
        return None, "Novig trading key not configured (NOVIG_TRADE_KEY_ID / NOVIG_TRADE_KEY_PATH)"
    path = Path(raw)
    if not path.is_file():
        return None, "Novig trading key file not found at NOVIG_TRADE_KEY_PATH"
    try:
        key = serialization.load_pem_private_key(path.read_bytes(), password=None)
        return NovigTradeSigner(key_id, key), None
    except (TypeError, ValueError) as error:
        return None, f"Novig trading key unreadable: {type(error).__name__}: {str(error)[:100]}"


class NovigTradeSigner:
    """``NOVIG-V3`` signing for the trading key: GET reads and exactly the order-create POST."""

    def __init__(self, key_id: str, private_key):
        if not isinstance(private_key, (Ed25519PrivateKey, ec.EllipticCurvePrivateKey)):
            raise TypeError("Novig keys are Ed25519 or P-256")
        if isinstance(private_key, ec.EllipticCurvePrivateKey) and not isinstance(
            private_key.curve, ec.SECP256R1
        ):
            raise TypeError("Novig ECDSA keys must be P-256")
        self.key_id, self.private_key = key_id, private_key

    def headers(
        self,
        method: str,
        path: str,
        body: bytes = b"",
        *,
        query: str = "",
        timestamp_ms: int | None = None,
    ) -> dict:
        method = str(method).upper()
        if method != "GET":
            assert_venue_write("novig", method, path)
            if query:
                raise ValueError("the order create takes no query string")
        elif body:
            raise ValueError("a GET has no body")
        else:
            assert_novig_read(method, path)  # no subaccount route but one balance read
        if "?" in path:
            raise ValueError("pass the query separately, not in the path")
        stamp = str(timestamp_ms if timestamp_ms is not None else int(time() * 1000))
        canonical = "\n".join(
            ["NOVIG-V3", stamp, method, path, canonical_query(query), sha256(body).hexdigest()]
        ).encode()
        if isinstance(self.private_key, Ed25519PrivateKey):
            signature = self.private_key.sign(canonical)
        else:
            signature = self.private_key.sign(canonical, ec.ECDSA(hashes.SHA256()))
        return {
            "Novig-Key-Id": self.key_id,
            "Novig-Timestamp": stamp,
            "Novig-Signature": base64.b64encode(signature).decode(),
        }


def book_offer(book: dict, outcome_id: str, limit: Decimal) -> tuple[Decimal | None, Decimal]:
    """``(best price to buy outcome_id, $1 contracts on offer at or below limit)`` (pure).

    Book shape ``{"orders": {"<outcomeId>": [{"price", "qty"}...]}}`` (bids only): buying
    ``outcome_id`` crosses the bids on the other outcome(s), at ``1 - bid``.
    """

    orders = book.get("orders") if isinstance(book, dict) else None
    if not isinstance(orders, dict) or outcome_id not in orders or len(orders) != 2:
        return None, Decimal(0)
    best: Decimal | None = None
    size = Decimal(0)
    for other, levels in orders.items():
        if other == outcome_id:
            continue
        for level in levels if isinstance(levels, list) else []:
            try:
                bid = Decimal(str(level["price"]))
                qty = Decimal(str(level["qty"]))
            except (KeyError, TypeError, ValueError, InvalidOperation):
                continue
            if not (bid.is_finite() and qty.is_finite()):
                continue  # "NaN"/"Infinity" parse, but cannot be compared
            if not Decimal(0) < bid < ONE or qty <= 0:
                continue
            cost = ONE - bid
            best = cost if best is None or cost < best else best
            if cost <= limit:
                size += qty / QTY_PER_CONTRACT
    return best, size


@dataclass(frozen=True)
class NovigOrderState:
    order_id: str
    status: str  # PENDING | OPEN | FILLED | CANCELED | REJECTED
    qty: int
    remaining: int
    price: Decimal

    @property
    def terminal(self) -> bool:
        return self.status in TERMINAL_STATUSES

    @property
    def filled_contracts(self) -> Decimal:
        return Decimal(self.qty - self.remaining) / QTY_PER_CONTRACT


def parse_order(payload: dict) -> NovigOrderState:
    """An order read (create path + ``/{id}``) -> state; raises ``VenueError`` if untrustworthy."""

    try:
        state = NovigOrderState(
            order_id=str(payload["orderId"]),
            status=str(payload["status"]).upper(),
            qty=int(payload["qty"]),
            remaining=int(payload["remaining"]),  # required by Novig's Order schema
            price=Decimal(str(payload["price"])),
        )
    except (KeyError, TypeError, ValueError, InvalidOperation) as error:
        raise VenueError(f"unreadable Novig order: {type(error).__name__}", status=None) from error
    if state.status not in ORDER_STATUSES or not 0 <= state.remaining <= state.qty:
        raise VenueError(f"unexpected Novig order state {state.status}/{state.remaining}")
    return state


class NovigTrader:
    """Novig trading-key client: one write (IOC create order) and reads. Never resends."""

    venue = "novig"

    def __init__(self, http: httpx.AsyncClient, signer: NovigTradeSigner, api_base: str = API_BASE):
        self.http, self.signer = http, signer
        self.api_base = api_base.rstrip("/")

    async def _read(self, route: str, *, signed: bool = True, params: dict | None = None) -> Any:
        if not route.startswith("/v3/") or "?" in route or "://" in route:
            raise ValueError("use a relative /v3/ route; pass the query as params")
        query = query_string(params)
        headers = self.signer.headers("GET", route, query=query) if signed else {}
        url = self.api_base + route + (f"?{query}" if query else "")
        try:
            response = await self.http.get(url, headers=headers)
        except httpx.HTTPError as error:
            raise VenueError(f"GET {route} failed: {type(error).__name__}") from error
        if response.status_code >= 400:
            raise VenueError(
                f"GET {route}: HTTP {response.status_code}", status=response.status_code
            )
        try:
            return response.json()
        except ValueError as error:
            raise VenueError(f"GET {route}: non-JSON body", status=response.status_code) from error

    async def orderbook(self, market_id: str) -> dict:
        return await self._read(f"/v3/public/catalog/markets/{market_id}/book", signed=False)

    async def create_order(self, order: NovigOrder) -> str:
        """Send one IOC order; returns Novig's ``orderId``. Raises ``VenueError``.

        A refusal (4xx with a JSON ``code``) placed nothing. Anything else after sending
        (timeout, 5xx, 2xx without an ``orderId``) is ambiguous: the caller records the order
        as unknown and disarms; it is never resent (a replay places a second order).
        """

        path = NOVIG_ORDER_CREATE_PATH
        body = json.dumps(order.body(), separators=(",", ":")).encode()
        headers = {
            **self.signer.headers("POST", path, body),
            "Content-Type": "application/json",
        }
        try:
            response = await self.http.post(self.api_base + path, content=body, headers=headers)
        except httpx.HTTPError as error:
            raise VenueError(f"Novig order submission failed: {type(error).__name__}") from error
        code = None
        try:
            payload = response.json()
            code = payload.get("code") if isinstance(payload, dict) else None
        except ValueError:
            payload = None
        if response.status_code == 401:
            # Signature or key refused: authentication happens before an order is accepted,
            # so nothing was placed. An auth refusal: the engine disarms and says so.
            raise VenueRefusal(
                f"Novig refused the trading key: HTTP 401 {code or ''}".strip(),
                status=401,
                code=str(code) if code else None,
            )
        if response.status_code in _REFUSALS and code:
            raise VenueRefusal(
                f"Novig refused the order: HTTP {response.status_code} {code}",
                status=response.status_code,
                code=str(code),
            )
        if response.status_code == 429:
            raise VenueRefusal("Novig order: HTTP 429 RATE_LIMIT_EXCEEDED", status=429, code=code)
        if (
            response.status_code != 201
            or not isinstance(payload, dict)
            or not payload.get("orderId")
        ):
            raise VenueError(
                f"Novig order answer HTTP {response.status_code} without an orderId",
                status=None,  # ambiguous: may have been placed
            )
        return str(payload["orderId"])

    async def order(self, order_id: str) -> NovigOrderState:
        return parse_order(await self._read(f"{NOVIG_ORDER_CREATE_PATH}/{order_id}"))

    async def settled_market(self, market_id: str) -> dict:
        """The market's history record (any key, signed GET): status and per-outcome grade."""

        return await self._read(f"/v3/history/markets/{market_id}")

    async def positions(self) -> list[dict]:
        payload = await self._read("/v3/portfolio/positions")
        return list(payload) if isinstance(payload, list) else []

    async def orders(self, outcome_id: str, status: str) -> list[dict]:
        """This subaccount's orders on one outcome in one status (a GET of the create path).

        Each carries the ``clientId`` we sent: the lookup for an order whose create answer was
        lost (``status`` defaults to ``OPEN`` at Novig, so every final status is asked for).
        """

        if status not in ORDER_STATUSES:
            raise ValueError(f"unknown Novig order status {status}")
        payload = await self._read(
            NOVIG_ORDER_CREATE_PATH,
            params={"outcome": outcome_id, "status": status, "limit": 100},
        )
        return _items(payload)

    async def fills(
        self, *, order_id: str | None = None, outcome_id: str | None = None
    ) -> list[dict]:
        """Fills as charged: ``qty`` (1-cent units), ``cost`` and ``fee`` in dollars, and the
        order's ``clientId``. Newest first."""

        if not (order_id or outcome_id):
            raise ValueError("name an order or an outcome")
        payload = await self._read(
            "/v3/portfolio/fills",
            params={"order": order_id, "outcome": outcome_id, "limit": 100},
        )
        return _items(payload)

    async def position_history(self, market_id: str) -> list[dict]:
        """This subaccount's positions in one market with Novig's own grade: ``result``,
        ``payout``, ``pnl`` and ``resettled`` (true if the market was graded again)."""

        payload = await self._read("/v3/history/positions", params={"market": market_id})
        return _items(payload)


def _items(payload: Any) -> list[dict]:
    """A trading key's page is bare: ``{"items": [...], "next": ...}``."""

    items = payload.get("items") if isinstance(payload, dict) else None
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []
