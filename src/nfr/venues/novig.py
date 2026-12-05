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
import json
import logging
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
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

logger = logging.getLogger(__name__)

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

    def headers(
        self, method: str, path: str, *, query: str = "", timestamp_ms: int | None = None
    ) -> dict:
        # Paper only: a Novig order, cancel, key or transfer request can never be signed here,
        # and no subaccount route but one subaccount's balance (nfr.safety.assert_novig_read).
        # ``query``: the exact query string sent (signed in its canonical form, 2026-12-03:
        # the signed catalog board read takes filters).
        from nfr.live.novig_trader import canonical_query

        assert_novig_read(method, path)
        if "?" in path:
            raise ValueError("pass the query separately, not in the path")
        stamp = str(timestamp_ms if timestamp_ms is not None else int(time() * 1000))
        canonical = "\n".join(
            [
                "NOVIG-V3",
                stamp,
                method.upper(),
                path,
                canonical_query(query),
                sha256(b"").hexdigest(),
            ]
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
        if signed and self.signer is None:
            raise NovigReadError("signed Novig reads need a key")
        if self._last_request is not None:
            wait = self.spacing - (monotonic() - self._last_request)
            if wait > 0:
                await asyncio.sleep(wait)
        self._last_request = monotonic()
        url, headers = self.api_base + route, {}
        if signed:
            # Sent exactly as signed: the query string is built once and used for both.
            from nfr.live.novig_trader import query_string

            query = query_string(params)
            headers = self.signer.headers("GET", route, query=query)
            url, params = url + (f"?{query}" if query else ""), None
        try:
            response = await self.http.get(url, params=params, headers=headers)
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

# -- the whole board, signed (executor; latency 2026-12-03) ---------------------------------
#
# The public catalog is throttled per IP (refusals after ~8 quick reads, hence 0.5 s pacing)
# and edge-cached; signed reads use the key's own ``read`` bucket (BASE: 64, refill 16/s,
# GET /v3/limits 2026-12-03) and one markets request returns every league's markets. The
# executor (the only process holding the key) writes a snapshot the runner prices from.

CATALOG_EVENTS_PATH = "/v3/catalog/events"
CATALOG_MARKETS_PATH = "/v3/catalog/markets"
# Our league -> Novig league name. Lives here (not in research/) because the executor image
# reads the whole board for these leagues and ships only the nfr package.
NOVIG_LEAGUES = {
    "NFL": "NFL",
    "NBA": "NBA",
    "NHL": "NHL",
    "MLB": "MLB",
    "NCAAF": "NCAAF",
    "NCAAB": "NCAAB",
    "ATP": "ATP",
    "WTA": "WTA",
    "EPL": "EPL",
    "UCL": "Champions League",
}
# The board is read when the runner asks for it (once a cycle, right after its Kalshi scan:
# :func:`request_board`), plus an idle refresh. It used to be re-read every 2 s for a runner
# that reads it once a minute: on a full Saturday slate (7,000+ markets, a 5 MB file) that kept
# ~15-20% of the server's one vCPU busy for nothing (2026-12-05 stability review).
BOARD_IDLE_SECONDS = 30.0  # refresh at least this often with no request (health, fallback)
BOARD_MIN_GAP_SECONDS = 1.0  # never two markets reads closer than this
BOARD_REQUEST_POLL_SECONDS = 0.25  # how often the executor checks for a request (a stat)
BOARD_WAIT_SECONDS = 3.0  # how long the runner waits for the board it asked for
BOARD_REQUEST_FILE = "novig_board_request"
BOARD_EVENTS_EVERY_SECONDS = 60.0  # the game list (no prices) is reused this long
BOARD_HORIZON = timedelta(hours=48)
BOARD_PAGE_LIMIT = 5000
BOARD_MAX_PAGES = 5
BOARD_RETRY_SECONDS = 30.0
SNAPSHOT_MAX_AGE_SECONDS = 15  # the runner falls back to public reads past this
# The executor reads the board just after the runner's scan, so it is normally a moment newer
# than the scan time: that is fresher, not invalid. Only a board implausibly far ahead is refused.
SNAPSHOT_MAX_AHEAD_SECONDS = 60
SNAPSHOT_FILE = "novig_snapshot.json"
_DROPPED_MARKET_FIELDS = ("volume", "openInterest", "voids")


async def _pages(client: NovigClient, route: str, params: dict) -> list[dict]:
    items: list[dict] = []
    cursor = None
    for _ in range(BOARD_MAX_PAGES):
        page = await client.get(route, {**params, "after": cursor}, signed=True, record=False)
        items += list((page or {}).get("items") or [])
        cursor = (page or {}).get("next")
        if not cursor:
            return items
    # Pages left unread: a partial board would price the missing games as "no Novig market".
    # Raise instead; the board goes stale and the runner falls back to public reads.
    raise NovigReadError(f"Novig board has more than {BOARD_MAX_PAGES} pages of {route}")


class NovigBoard:
    """Signed GET reads of every listed league's pregame events and their markets."""

    def __init__(self, client: NovigClient, leagues: list[str]):
        self.client, self.leagues = client, ",".join(sorted(set(leagues)))
        self._events: list[dict] = []
        self._events_at: datetime | None = None
        self.requests = 0
        self.last_error: str | None = None

    async def snapshot(self, now: datetime | None = None) -> dict:
        now = now or datetime.now(UTC)
        if self._events_at is None or (now - self._events_at).total_seconds() >= (
            BOARD_EVENTS_EVERY_SECONDS
        ):
            self._events = await _pages(
                self.client,
                CATALOG_EVENTS_PATH,
                {"league": self.leagues, "status": "OPEN_PREGAME", "limit": BOARD_PAGE_LIMIT},
            )
            self._events_at = now
            self.requests += 1
        fetched = datetime.now(UTC)
        markets = await _pages(
            self.client,
            CATALOG_MARKETS_PATH,
            {
                "league": self.leagues,
                "marketType": ",".join(SUPPORTED_MARKET_TYPES),
                "eventStatus": "OPEN_PREGAME",
                "startsBefore": int((now + BOARD_HORIZON).timestamp() * 1000),
                "limit": BOARD_PAGE_LIMIT,
            },
        )
        self.requests += 1
        by_event: dict[str, list[dict]] = {}
        for market in markets:
            slim = {k: v for k, v in market.items() if k not in _DROPPED_MARKET_FIELDS}
            by_event.setdefault(str(market.get("eventId")), []).append(slim)
        starts_before = now + BOARD_HORIZON
        events = [
            e
            for e in self._events
            if (start := event_start(e)) is not None and now < start <= starts_before
        ]
        return {
            "fetched_at": fetched.isoformat(),
            "events": events,
            "markets_by_event": by_event,
            "requests": self.requests,
        }


def snapshot_file() -> Path:
    """Next to the ProphetX snapshot (``nfr.venues.prophetx.snapshot_path``), which both the
    executor and the runner already resolve to the same shared directory."""

    root = os.environ.get("PAPER_ARTIFACT_DIR") or str(
        Path(os.environ.get("DATA_DIR") or "data") / "derived"
    )
    return Path(root) / SNAPSHOT_FILE


def write_board(data: dict, path: Path | None = None) -> None:
    """Atomic replace, so the runner never reads a torn file."""

    path = path or snapshot_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":")))
    os.replace(tmp, path)


def read_board(path: Path | None = None, *, now: datetime | None = None) -> dict | None:
    """The executor's latest Novig board, or None if absent, unreadable or too old."""

    now = now or datetime.now(UTC)
    try:
        data = json.loads((path or snapshot_file()).read_text())
        fetched = datetime.fromisoformat(data["fetched_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if fetched.tzinfo is None or not (
        -SNAPSHOT_MAX_AHEAD_SECONDS <= (now - fetched).total_seconds() <= SNAPSHOT_MAX_AGE_SECONDS
    ):
        return None
    return data


def request_file() -> Path:
    return snapshot_file().with_name(BOARD_REQUEST_FILE)


def request_board(path: Path | None = None) -> datetime | None:
    """Runner: ask the executor for a fresh board now (atomic flag rewrite; never raises).

    Returns the request time, or None if the flag could not be written; the runner then uses
    whatever board is still fresh, or the public catalog. Nothing is trusted from the file:
    the executor only reads its modification time.
    """

    now = datetime.now(UTC)
    path = path or request_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(now.isoformat() + "\n")
        os.replace(temporary, path)
    except OSError:
        return None
    return now


def request_stamp(path: Path | None = None) -> int | None:
    """The request flag's modification time in ns, or None if it does not exist."""

    try:
        return (path or request_file()).stat().st_mtime_ns
    except OSError:
        return None


async def wait_for_board(
    requested_at: datetime | None,
    *,
    now: datetime,
    path: Path | None = None,
    timeout: float = BOARD_WAIT_SECONDS,
    poll: float = 0.1,
) -> dict | None:
    """The runner's board: the one written after ``requested_at`` if it lands within
    ``timeout``, else whatever :func:`read_board` still accepts (fresh enough) or None.

    Only the file's modification time is polled; the 5 MB board is parsed once.
    """

    if requested_at is not None:
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            try:
                written = (path or snapshot_file()).stat().st_mtime
            except OSError:
                written = None
            if written is not None and written >= requested_at.timestamp():
                break
            await asyncio.sleep(poll)
    if path is None:
        return await asyncio.to_thread(read_board, now=now)
    return await asyncio.to_thread(read_board, path, now=now)


async def board_loop(
    board: NovigBoard,
    *,
    idle: float = BOARD_IDLE_SECONDS,
    min_gap: float = BOARD_MIN_GAP_SECONDS,
    poll: float = BOARD_REQUEST_POLL_SECONDS,
    request_path: Path | None = None,
    board_path: Path | None = None,
) -> None:
    """Executor background task: read the board when the runner asks (:func:`request_board`)
    and at least every ``idle`` seconds; failures back off, never raise."""

    seen = request_stamp(request_path)
    last: float | None = None
    while True:
        stamp = request_stamp(request_path)
        since = None if last is None else monotonic() - last
        if since is None or since >= idle or (stamp != seen and since >= min_gap):
            seen, last = stamp, monotonic()
            try:
                data = await board.snapshot()
                await asyncio.to_thread(write_board, data, board_path)
                board.last_error = None
            except Exception as error:  # noqa: BLE001 - paper prices never stop the executor
                board.last_error = f"{type(error).__name__}: {str(error)[:80]}"
                logger.warning("novig board read failed: %s", board.last_error)
                await asyncio.sleep(BOARD_RETRY_SECONDS)
        await asyncio.sleep(poll)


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
