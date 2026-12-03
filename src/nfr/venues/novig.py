"""Novig, read-only (API v3; docs/VENUE_VERIFICATION_NOVIG_PROPHETX.md §1).

* Pre-trade data comes from the **public** catalog (no key): events, markets, books.
* Finalized results come from ``GET /v3/history/markets/{id}``, which is signed. Only the
  ``executor`` container holds the Novig key (the Kalshi pattern); ``NovigSigner`` refuses to
  sign anything but GET, and any subaccount route but one subaccount's balance
  (``nfr.safety.assert_novig_read``).
* Books hold **bids only**: the ask on an outcome is ``1 − best bid`` on the other outcome.
* One ``qty`` unit is $0.01 of payout, so ``$1-payout contracts = qty / 100``.
* Outcomes have **no fixed order**; sides come from names and the event, never positions.

Nothing here can place, amend or cancel an order; there is no write method.
"""

from __future__ import annotations

import asyncio
import base64
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
from time import monotonic, time
from typing import Any

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from nfr.safety import assert_novig_read, novig_subaccount_balance_path

API_BASE = "https://api.novig.com"
QTY_PER_CONTRACT = Decimal(100)  # one qty unit = $0.01 of payout
SUPPORTED_MARKET_TYPES = ("MONEY", "SPREAD", "TOTAL")
ONE = Decimal(1)


class NovigReadError(RuntimeError):
    """A Novig read that produced no usable response (treated like a Kalshi read failure)."""


class NovigRateLimited(NovigReadError):
    """HTTP 429: stop reading Novig for the rest of the cycle."""


# Novig's public edge answered 429 RATE_LIMIT_EXCEEDED after ~8 requests within ~0.2 s
# (production, 2026-12-02); it publishes no number. Space every read this far apart.
MIN_REQUEST_SPACING_SECONDS = 0.5


def dec(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return result if result.is_finite() else None


# -- signing (GET only) ---------------------------------------------------------------------


class NovigSigner:
    """``NOVIG-V3`` request signing with an Ed25519 or P-256 key, GET requests only."""

    def __init__(self, key_id: str, private_key):
        if not isinstance(private_key, (Ed25519PrivateKey, ec.EllipticCurvePrivateKey)):
            raise TypeError("Novig keys are Ed25519 or P-256")
        if isinstance(private_key, ec.EllipticCurvePrivateKey) and not isinstance(
            private_key.curve, ec.SECP256R1
        ):
            raise TypeError("Novig ECDSA keys must be P-256")
        self.key_id, self.private_key = key_id, private_key

    def headers(self, method: str, path: str, *, timestamp_ms: int | None = None) -> dict:
        # Paper only: a Novig order, cancel, key or transfer request can never be signed here,
        # and no subaccount route but one subaccount's balance (nfr.safety.assert_novig_read).
        assert_novig_read(method, path)
        if "?" in path:
            raise ValueError("signed Novig reads take no query string")
        stamp = str(timestamp_ms if timestamp_ms is not None else int(time() * 1000))
        canonical = "\n".join(
            ["NOVIG-V3", stamp, method.upper(), path, "", sha256(b"").hexdigest()]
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


def load_novig_signer(environ=None) -> tuple[NovigSigner | None, str | None]:
    env = os.environ if environ is None else environ
    key_id = (env.get("NOVIG_KEY_ID") or "").strip()
    raw = (env.get("NOVIG_KEY_PATH") or "").strip()
    if not key_id or not raw:
        return None, "Novig key not configured (NOVIG_KEY_ID / NOVIG_KEY_PATH)"
    path = Path(raw)
    if not path.is_file():
        return None, "Novig key file not found at NOVIG_KEY_PATH"
    try:
        key = serialization.load_pem_private_key(path.read_bytes(), password=None)
        return NovigSigner(key_id, key), None
    except (TypeError, ValueError) as error:
        return None, f"Novig key unreadable: {type(error).__name__}: {str(error)[:100]}"


# -- client (GET only) ----------------------------------------------------------------------


ACCOUNT_BALANCE_PATH = "/v3/account/balance"  # main wallet; read-only, management key
# The trading subaccount's balance: nfr.safety.novig_subaccount_balance_path (its one allowed
# subaccount route, owner request 2026-12-03).


class NovigClient:
    """Public catalog reads (no key) and, with a signer, signed history reads. GET only."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        store=None,
        signer: NovigSigner | None = None,
        api_base: str = API_BASE,
    ):
        self.http, self.store, self.signer = http, store, signer
        self.api_base = api_base.rstrip("/")
        self.spacing = MIN_REQUEST_SPACING_SECONDS
        self._last_request: float | None = None

    async def get(
        self, route: str, params=None, *, signed: bool = False, record: bool = True
    ) -> Any:
        if not route.startswith("/v3/") or "://" in route or "?" in route:
            raise ValueError("use a relative /v3/ route and separate params")
        if signed and (self.signer is None or params):
            raise NovigReadError("signed Novig reads need a key and take no params")
        headers = self.signer.headers("GET", route) if signed else {}
        if self._last_request is not None:
            wait = self.spacing - (monotonic() - self._last_request)
            if wait > 0:
                await asyncio.sleep(wait)
        self._last_request = monotonic()
        try:
            response = await self.http.get(self.api_base + route, params=params, headers=headers)
        except httpx.HTTPError as error:
            raise NovigReadError(f"Novig read failed: {type(error).__name__}") from error
        if self.store is not None and record:
            self.store.raw(
                "novig_rest",
                response.text,
                datetime.now(UTC),
                {"route": route, "status": response.status_code},
            )
        if response.status_code == 429:
            raise NovigRateLimited("Novig read HTTP 429")
        if response.status_code != 200:
            raise NovigReadError(f"Novig read HTTP {response.status_code}")
        try:
            return response.json()
        except ValueError as error:
            raise NovigReadError("Novig read returned a non-JSON body") from error

    async def events(self, league: str, limit: int = 200) -> list[dict]:
        payload = await self.get(
            "/v3/public/catalog/events",
            {"league": league, "status": "OPEN_PREGAME", "limit": limit},
        )
        return list(payload.get("items") or [])

    async def markets(self, event_id: str, market_type: str) -> list[dict]:
        payload = await self.get(
            "/v3/public/catalog/markets",
            {"event": event_id, "marketType": market_type, "limit": 500},
        )
        return list(payload.get("items") or [])

    async def book(self, market_id: str, depth: int = 3) -> dict:
        return await self.get(f"/v3/public/catalog/markets/{market_id}/book", {"depth": depth})

    async def public_market(self, market_id: str) -> dict:
        return await self.get(f"/v3/public/catalog/markets/{market_id}")

    async def account_balance(self) -> Decimal | None:
        """The main (cash) wallet's balance: a signed GET with the management key (owner
        request 2026-12-03, live page). Not written to the raw archive."""

        if self.signer is None:
            raise NovigReadError("Novig key not configured (NOVIG_KEY_ID / NOVIG_KEY_PATH)")
        payload = await self.get(ACCOUNT_BALANCE_PATH, signed=True, record=False)
        try:
            return Decimal(str((payload or {}).get("balance")))
        except (ArithmeticError, ValueError):
            return None

    async def subaccount_balance(self, key_id: str) -> Decimal | None:
        """One trading subaccount's balance, addressed by its trading key ID: a signed GET with
        the management key (owner request 2026-12-03, live page). Not written to the raw
        archive. The only subaccount route this build can sign (``nfr.safety``)."""

        if self.signer is None:
            raise NovigReadError("Novig key not configured (NOVIG_KEY_ID / NOVIG_KEY_PATH)")
        path = novig_subaccount_balance_path(key_id)
        payload = await self.get(path, signed=True, record=False) or {}
        if str(payload.get("keyId") or "").lower() != path.split("/")[-2]:
            raise NovigReadError("Novig returned the balance of a different subaccount")
        try:
            return Decimal(str(payload.get("balance")))
        except (ArithmeticError, ValueError):
            return None

    async def settled_market(self, market_id: str) -> dict:
        """The market's finalized record: signed history if a key exists, else public."""

        if self.signer is not None:
            return await self.get(f"/v3/history/markets/{market_id}", signed=True)
        return await self.public_market(market_id)


# -- normalization --------------------------------------------------------------------------

_TEAMS = re.compile(r"^\s*(?P<away>.+?)\s+@\s+(?P<home>.+?)\s*$")
_SIGNED_NUMBER = re.compile(r"([+-]?\d+(?:\.\d+)?)\s*$")


def event_teams(event: dict) -> tuple[str, str] | None:
    """``(away, home)`` from the event description ``"Away @ Home"``, or None."""

    match = _TEAMS.match(str(event.get("description") or ""))
    return (match["away"], match["home"]) if match else None


def event_start(event: dict) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(event["startsTs"]) / 1000, UTC)
    except (KeyError, TypeError, ValueError):
        return None


def spread_home_outcome(market: dict) -> str | None:
    """The outcomeId of the home side of a SPREAD market.

    Novig's ``strike`` is the home side's handicap; the home outcome's name ends with that
    signed number (``"SEA +7.5"``, strike ``7.5``) and the away outcome's with its negative.
    """

    strike = dec(market.get("strike"))
    if strike is None or strike == 0:
        return None
    homes = []
    for outcome in market.get("outcomes") or []:
        found = _SIGNED_NUMBER.search(str(outcome.get("name") or ""))
        if found and dec(found.group(1)) == strike:
            homes.append(outcome.get("outcomeId"))
    return homes[0] if len(homes) == 1 else None


def home_abbreviation(spread_markets: list[dict]) -> str | None:
    """The home team's abbreviation as Novig writes it, from any unambiguous spread market."""

    seen = set()
    for market in spread_markets:
        home_id = spread_home_outcome(market)
        for outcome in market.get("outcomes") or []:
            if outcome.get("outcomeId") == home_id:
                name = _SIGNED_NUMBER.sub("", str(outcome.get("name") or "")).strip()
                if name:
                    seen.add(name)
    return seen.pop() if len(seen) == 1 else None


def outcome_sides(market: dict, home_abbr: str | None) -> dict[str, str] | None:
    """``{outcomeId: canonical side}`` for a two-outcome market, or None if not exact."""

    outcomes = market.get("outcomes") or []
    if len(outcomes) != 2:
        return None
    kind = str(market.get("marketType") or "")
    sides: dict[str, str] = {}
    if kind == "TOTAL":
        for outcome in outcomes:
            name = str(outcome.get("name") or "").strip().lower()
            side = (
                "OVER" if name.startswith("over") else "UNDER" if name.startswith("under") else None
            )
            if side is None:
                return None
            sides[outcome["outcomeId"]] = side
    elif kind == "SPREAD":
        home_id = spread_home_outcome(market)
        if home_id is None:
            return None
        for outcome in outcomes:
            sides[outcome["outcomeId"]] = "HOME" if outcome["outcomeId"] == home_id else "AWAY"
    elif kind == "MONEY":
        if not home_abbr:
            return None
        names = {
            outcome["outcomeId"]: str(outcome.get("name") or "").strip() for outcome in outcomes
        }
        homes = [oid for oid, name in names.items() if name == home_abbr]
        if len(homes) != 1:
            return None
        for oid in names:
            sides[oid] = "HOME" if oid == homes[0] else "AWAY"
    else:
        return None
    return sides if sorted(sides.values()) in (["AWAY", "HOME"], ["OVER", "UNDER"]) else None


@dataclass(frozen=True)
class SideAsk:
    side: str
    outcome_id: str
    ask: Decimal  # price per $1 of payout to buy this side
    size_contracts: Decimal  # $1-payout contracts available at that ask
    best_bid: Decimal | None  # this side's own best bid (audit)


def book_asks(book: dict, sides: dict[str, str]) -> dict[str, SideAsk]:
    """Asks per canonical side from a bids-only book: ask(A) = 1 − best bid(B)."""

    ladders = book.get("orders") or {}

    def best(outcome_id: str) -> tuple[Decimal | None, Decimal]:
        levels = [
            (dec(level.get("price")), Decimal(int(level.get("qty") or 0)))
            for level in ladders.get(outcome_id) or []
        ]
        levels = [(price, qty) for price, qty in levels if price is not None and 0 < price < 1]
        if not levels:
            return None, Decimal(0)
        top = max(price for price, _ in levels)
        return top, sum((qty for price, qty in levels if price == top), Decimal(0))

    out: dict[str, SideAsk] = {}
    ids = list(sides)
    if len(ids) != 2:
        return out
    for mine, other in ((ids[0], ids[1]), (ids[1], ids[0])):
        other_bid, other_qty = best(other)
        own_bid, _ = best(mine)
        if other_bid is None:
            continue
        out[sides[mine]] = SideAsk(
            side=sides[mine],
            outcome_id=mine,
            ask=ONE - other_bid,
            size_contracts=other_qty / QTY_PER_CONTRACT,
            best_bid=own_bid,
        )
    return out


def outcome_payout(market: dict, outcome_id: str) -> tuple[str, Decimal | None]:
    """``(state, payout per $1 contract)`` for one outcome of a Novig market record.

    Only ``WIN`` (1) and ``LOSS`` (0) on a ``SETTLED`` market are authoritative results for
    the paper record. ``PUSH`` and fair-market-value prices are voids: ``unresolved``, never
    guessed. Anything else is ``pending``.
    """

    status = str(market.get("status") or "").upper()
    outcome = next(
        (o for o in market.get("outcomes") or [] if o.get("outcomeId") == outcome_id), None
    )
    if outcome is None:
        return "unresolved", None
    result = str(outcome.get("status") or "").upper()
    if result in {"WIN", "LOSS"} and status == "SETTLED":
        return "settled", ONE if result == "WIN" else Decimal(0)
    if status == "SETTLED" and (result == "PUSH" or dec(result) is not None):
        return "unresolved", None
    return "pending", None
