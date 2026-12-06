"""ProphetX real-money order client (multi-venue live trading; docs/LIVE_MULTI_VENUE.md).

NOT LIVE: nothing constructs this client unless ``prophetx`` is listed in the server's
``LIVE_VENUES``. It uses the owner's existing ProphetX trading key through the paper price
reader's session (``ProphetXReader.bearer``): one login call site for the whole account.

It can send exactly one write, order submission (``nfr.safety.PROPHETX_ORDER_CREATE_PATH``,
checked by ``nfr.safety.assert_venue_write``), always ``order_strategy: "fillOrKill"``: the order takes
what it can at the limit and the exchange kills the rest about 2 s later, so nothing is left
resting and nothing ever needs cancelling. Reads: the order, the balance, positions. No cancel,
close-position, batch, websocket or wallet route exists here (``tests/test_safety.py``).

ProphetX specifics (docs.prophetx.co, read 2026-12-02):

* Orders are buy-only per outcome; there is no side. ``strike_id`` names the outcome and line.
* ``price`` is integer American odds on the exchange ladder (``get_price_ladder``);
  ``quantity`` is the USD **stake**. Profit below 1 cent is ``order_invalid_profit``.
* The submit answer is ``status: inactive`` (queued for validation), never a fill. The order
  is then read: ``canceled`` = nothing filled; ``invalid`` = refused at activation (most often
  insufficient cash); ``open`` + ``open_quantity`` 0 = done (a killed partial keeps ``open``
  with ``quantity`` rewritten to the filled stake). ``get_order`` can 404 for a few seconds.
* ``external_id`` must be unique per order (a duplicate is ``order_external_id_existed``).
* Self-serve keys: one request per second per endpoint.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal, InvalidOperation
from hashlib import sha256
from typing import Any
from urllib.parse import urlsplit

from nfr.live.venue import VenueError, VenueRefusal
from nfr.safety import PROPHETX_ORDER_CREATE_PATH, assert_venue_write
from nfr.venues.prophetx import BASE_URL, KeyPacer

ORDER_STRATEGY = "fillOrKill"
SUBMIT_PATH = PROPHETX_ORDER_CREATE_PATH.removeprefix("/partner")  # BASE_URL ends in /partner
ORDER_PATH = "/v4/mm/get_order/"
BALANCE_PATH = "/v4/mm/get_balance"
POSITIONS_PATH = "/v4/mm/positions"
HISTORY_PATH = "/v4/mm/get_order_history"  # rows carry our external_id
CENT = Decimal("0.01")
HUNDRED = Decimal(100)
# Final states for a fill-or-kill order (meaning-of-enums): nothing more will fill.
NO_FILL_STATUSES = frozenset({"canceled", "invalid", "wiped", "void"})
STATUSES = frozenset(
    {
        "inactive",
        "open",
        "canceled",
        "invalid",
        "wiped",
        "void",
        "closed",
        "settled",
        "manually_settled",
    }
)


def american_price(probability_ask: Decimal, american: Any) -> int:
    """The integer American price to send; must agree with the probability the paper paid."""

    value = Decimal(str(american))
    if value != value.to_integral_value() or value == 0 or -100 < value < 100:
        raise ValueError(f"not an integer American price: {american}")
    implied = HUNDRED / (value + HUNDRED) if value > 0 else -value / (-value + HUNDRED)
    if abs(implied - Decimal(probability_ask)) > Decimal("0.0005"):
        raise ValueError(f"American {american} does not match probability {probability_ask}")
    return int(value)


def stake_for(stake: Decimal) -> Decimal:
    """USD stake rounded down to the cent."""

    return (Decimal(stake) / CENT).to_integral_value(rounding=ROUND_FLOOR) * CENT


def external_id_for(demo_trade_id: str) -> str:
    return "ssd-" + sha256(demo_trade_id.encode()).hexdigest()[:40]


@dataclass(frozen=True)
class ProphetXOrder:
    strike_id: str
    price: int  # American odds
    stake: Decimal  # USD
    external_id: str

    def body(self) -> dict[str, Any]:
        if not self.strike_id:
            raise ValueError("strike_id is required")
        if self.stake < Decimal(1):
            raise ValueError("ProphetX's minimum order is $1")
        return {
            "strike_id": str(self.strike_id),
            "price": int(self.price),
            "quantity": float(stake_for(self.stake)),
            "external_id": self.external_id,
            "order_strategy": ORDER_STRATEGY,
        }


@dataclass(frozen=True)
class ProphetXOrderState:
    order_id: str
    status: str
    matching_status: str | None
    quantity: Decimal  # stake (rewritten to the filled stake when a partial is killed)
    filled_quantity: Decimal
    open_quantity: Decimal
    price: Decimal | None
    fee: Decimal | None
    winning_status: str | None = None  # profit | loss | push | draw | no_result | tbd | manually_*
    sport_event_id: str | None = None
    settled_at: str | None = None

    @property
    def done(self) -> bool:
        """Nothing more can fill: refused/cancelled, or open with nothing left open."""

        if self.status in NO_FILL_STATUSES:
            return True
        return self.status in {"open", "closed", "settled", "manually_settled"} and (
            self.open_quantity <= 0
        )


def _dec(value: Any, default: Decimal | None = None) -> Decimal | None:
    if value is None:
        return default
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return default


def parse_order(payload: Any, *, strict: bool = False) -> ProphetXOrderState:
    """An order record -> state. ``strict`` (order reads while confirming): an ``open`` order
    must state its ``open_quantity``; absent, it is unreadable, never "nothing left open"."""

    data = payload.get("data") if isinstance(payload, dict) and "data" in payload else payload
    if isinstance(data, dict) and isinstance(data.get("order"), dict):
        data = data["order"]
    if not isinstance(data, dict) or not data.get("order_id"):
        raise VenueError("unreadable ProphetX order", status=None)
    status = str(data.get("status") or "").lower()
    if status not in STATUSES:
        raise VenueError(f"unexpected ProphetX order status {status!r}", status=None)
    filled = _dec(data.get("filled_quantity"), Decimal(0))
    if strict and status == "open" and data.get("open_quantity") in (None, ""):
        # An open order without its open quantity cannot be read as finished: read it again.
        raise VenueError("ProphetX open order without open_quantity", status=None)
    open_quantity = _dec(data.get("open_quantity"), Decimal(0))
    if filled < 0 or open_quantity < 0:
        raise VenueError("negative ProphetX order quantities", status=None)
    return ProphetXOrderState(
        order_id=str(data["order_id"]),
        status=status,
        matching_status=data.get("matching_status"),
        quantity=_dec(data.get("quantity"), Decimal(0)),
        filled_quantity=filled,
        open_quantity=open_quantity,
        price=_dec(data.get("price")),
        fee=_dec(data.get("fee")),
        winning_status=(
            str(data["winning_status"]).lower() if data.get("winning_status") else None
        ),
        sport_event_id=(str(data["sport_event_id"]) if data.get("sport_event_id") else None),
        settled_at=(str(data["settled_at"]) if data.get("settled_at") else None),
    )


class ProphetXTrader:
    """ProphetX trading client: one write (fill-or-kill submit) and paced reads."""

    venue = "prophetx"

    def __init__(self, http, session, *, base_url: str = BASE_URL, sleep=asyncio.sleep):
        self.http, self.session = http, session  # session: ProphetXReader (bearer())
        self.base = base_url.rstrip("/")
        self._sleep = sleep
        # One pacer per key (nfr.venues.prophetx.KeyPacer): ProphetX limits the key to one
        # request a second across endpoints, so the trader shares the price reader's pacer.
        self._pacer = getattr(session, "pacer", None) or KeyPacer(sleep=sleep)

    async def _pace(self, endpoint: str, *, urgent: bool = False) -> None:
        """A slot on the key-wide pacer; ``urgent`` (an order and its own reads) goes first.
        Slots are reserved before sleeping, so concurrent callers never send at once."""

        await self._pacer.wait(urgent=urgent)

    async def _token(self, *, before_send: bool = False) -> str:
        """The shared session token. A failed login is a ``VenueError``; before an order it is
        a refusal (``VenueRefusal``): nothing was sent, so it is never an unclear order."""

        try:
            return await self.session.bearer()
        except Exception as error:
            message = f"ProphetX login failed ({type(error).__name__}: {error})"
            if before_send:
                raise VenueRefusal(f"{message}; nothing sent", status=None) from error
            raise VenueError(message, status=None) from error

    async def _read(
        self, path: str, endpoint: str, params: dict | None = None, *, urgent: bool = False
    ) -> Any:
        if not (
            path in {BALANCE_PATH, POSITIONS_PATH, HISTORY_PATH} or path.startswith(ORDER_PATH)
        ):
            raise ValueError(f"not a ProphetX trader read: {path}")
        await self._pace(endpoint, urgent=urgent)
        token = await self._token()
        try:
            response = await self.http.get(
                self.base + path, params=params, headers={"Authorization": f"Bearer {token}"}
            )
        except Exception as error:  # transport errors of any client
            raise VenueError(f"GET {path} failed: {type(error).__name__}") from error
        if response.status_code == 401:
            self.session.drop_session()
        if response.status_code >= 400:
            raise VenueError(
                f"GET {path}: HTTP {response.status_code}", status=response.status_code
            )
        try:
            return response.json()
        except ValueError as error:
            raise VenueError(f"GET {path}: non-JSON body", status=response.status_code) from error

    async def create_order(self, order: ProphetXOrder) -> ProphetXOrderState:
        """Submit one fill-or-kill order; returns its first (``inactive``) state.

        A 4xx with an error message placed nothing (refusal). Anything else after sending
        (timeout, 5xx such as ``order_unable_to_place``/``order_balance_check_timeout``, an
        unreadable answer) is ambiguous: the caller records it as unknown and disarms.
        """

        url = self.base + SUBMIT_PATH
        assert_venue_write("prophetx", "POST", urlsplit(url).path)
        if urlsplit(url).path != PROPHETX_ORDER_CREATE_PATH:  # pragma: no cover - belt and braces
            raise VenueError("ProphetX order path is not the allow-listed one")
        body = order.body()
        await self._pace("submit", urgent=True)
        token = await self._token(before_send=True)
        try:
            response = await self.http.post(
                url, json=body, headers={"Authorization": f"Bearer {token}"}
            )
        except Exception as error:  # transport errors of any client
            raise VenueError(f"ProphetX order submission failed: {type(error).__name__}") from error
        try:
            payload = response.json()
        except ValueError:
            payload = None
        message = None
        if isinstance(payload, dict):
            message = payload.get("message") or payload.get("error") or payload.get("code")
        if 400 <= response.status_code < 500 and response.status_code not in {408, 409, 425}:
            if response.status_code == 401:
                self.session.drop_session()
            raise VenueRefusal(
                f"ProphetX refused the order: HTTP {response.status_code} {message or ''}".strip(),
                status=response.status_code,
                code=str(message) if message else None,
            )
        if response.status_code != 200 or not isinstance(payload, dict):
            raise VenueError(f"ProphetX order answer HTTP {response.status_code}", status=None)
        return parse_order(payload)

    async def order(self, order_id: str, *, urgent: bool = False) -> ProphetXOrderState:
        """``urgent``: confirming an order just sent (ahead of routine reads)."""

        return parse_order(
            await self._read(ORDER_PATH + order_id, "get_order", urgent=urgent), strict=True
        )

    async def order_history(self, created_from: int) -> list[dict]:
        """Orders created since ``created_from`` (Unix seconds), newest update first.

        Each row has our ``external_id``: the lookup for an order whose submit answer was lost.
        The reporting copy can lag the matching engine by tens of seconds.
        """

        payload = await self._read(
            HISTORY_PATH, "get_order_history", {"from": int(created_from), "limit": 100}
        )
        data = payload.get("data") if isinstance(payload, dict) else None
        orders = (data or {}).get("orders") if isinstance(data, dict) else None
        return [o for o in orders if isinstance(o, dict)] if isinstance(orders, list) else []

    async def balance(self, *, urgent: bool = False) -> Decimal | None:
        """``urgent``: the balance check right before sending an order."""

        payload = await self._read(BALANCE_PATH, "get_balance", urgent=urgent)
        data = payload.get("data") if isinstance(payload, dict) else None
        return _dec((data or {}).get("balance"))

    async def positions(self, event_id: int) -> list[dict]:
        payload = await self._read(POSITIONS_PATH, "positions", {"event_id": event_id})
        data = payload.get("data") if isinstance(payload, dict) else None
        return list(data) if isinstance(data, list) else []
