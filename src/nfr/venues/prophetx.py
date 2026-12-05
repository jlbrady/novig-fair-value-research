"""ProphetX prices for paper trading only (docs/VENUE_VERIFICATION_NOVIG_PROPHETX.md §8-9).

ProphetX has no public market-data feed: prices are read with the owner's trading key, which
only the executor container mounts (``secrets/live/prophetx.json``). The executor runs
:class:`ProphetXReader` beside its trading loop and writes a **price snapshot** (market data
only, never a credential or token) that the runner's census reads from the shared data volume.

The reader can do exactly two things (owner approval 2026-12-02; ``tests/test_safety.py``):

* one session login (``POST`` to :data:`LOGIN_PATH`; the token stays in memory);
* ``GET`` of the read endpoints in :data:`READ_PATHS`, each through
  ``nfr.safety.assert_read_only``.

No order, cancel, deposit, withdrawal, transfer, websocket or refresh route exists anywhere in
the code. Requests are paced one per :data:`REQUEST_SPACING_SECONDS` (the key allows one
request per second per endpoint). ``PROPHETX_PAPER_PRICES=0`` in the server ``.env`` turns
the reader off.

Pricing (docs.prophetx.co): ``price`` is the American odds a taker gets on that outcome and
``value`` the USD **stake** available at it, so contracts = stake / price per $1 payout.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import os
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from nfr.safety import assert_read_only
from nfr.venues.odds import american_to_probability, stake_to_contracts

logger = logging.getLogger(__name__)

BASE_URL = "https://cash.api.prophetx.co/partner"
LOGIN_PATH = "/auth/login"
READ_PATHS = frozenset(
    {"/mm/get_tournaments", "/mm/get_sport_events", "/v4/mm/get_multiple_markets"}
)
DEFAULT_KEY_PATH = "/run/secrets/live/prophetx.json"
PAPER_PRICES_SWITCH = "PROPHETX_PAPER_PRICES"
# ProphetX's self-serve tier: "please send only 1 requests/second" (429 text). It is per KEY,
# across endpoints: on 2026-12-05 get_multiple_markets and get_order each got 429s although each
# was paced 1.1 s on its own, while the reader and the live trader shared the key. KeyPacer
# spaces every request of the key (both clients), with order calls first.
REQUEST_SPACING_SECONDS = 1.1
# Prices are re-read continuously (latency, 2026-12-03): a pass is ~2-3 paced price reads, the
# game lists (no prices) are reused for EVENT_LIST_REFRESH_SECONDS.
# Every 10 s, not 3 (2026-12-04): each pass decodes several MB of market JSON (~1.3 CPU-seconds
# on the 1-vCPU server); at 3 s that held the server at ~60% CPU. Prices stay well inside the
# 30 s live gate (nfr.live.multi_venue.PROPHETX_MAX_QUOTE_AGE_SECONDS).
SNAPSHOT_EVERY_SECONDS = 10.0
SNAPSHOT_RETRY_SECONDS = 30.0  # after a failed pass (outage)
# After a 429 the pass is retried soon (2, 4, 8 ... s, at most SNAPSHOT_RETRY_SECONDS): a 30 s wait
# left the snapshot older than the 30 s live gate, taking ProphetX out of best-venue selection.
SNAPSHOT_RATE_LIMIT_RETRY_SECONDS = 2.0
EVENT_LIST_REFRESH_SECONDS = 300.0
SNAPSHOT_MAX_AGE_SECONDS = 90  # the census ignores an older snapshot
TOKEN_MARGIN_SECONDS = 120  # log in again this long before the session expires
TOURNAMENT_REFRESH_SECONDS = 1800
EVENTS_PER_MARKETS_CALL = 50  # documented cap of get_multiple_markets
HORIZON_SECONDS = 7 * 24 * 3600  # pregame events within a week (the census prices days ahead)
# Our league code -> ProphetX tournament name (GET /mm/get_tournaments, 2026-12-02). Only
# leagues whose game-line settlement terms were read from ProphetX's CFTC filings.
PROPHETX_TOURNAMENTS = {
    "NFL": "NFL",
    "NBA": "NBA",
    "NHL": "NHL",
    "NCAAF": "College Football",
    "NCAAB": "College Basketball",
}
MAIN_SUB_TYPES = {"moneyline": "MONEY", "spread": "SPREAD", "total": "TOTAL"}
WOMENS_MARKERS = ("women", "(w)", " wbb", "lady ")


class ProphetXReadError(RuntimeError):
    pass


class ProphetXRateLimited(ProphetXReadError):
    """HTTP 429: the snapshot loop backs off instead of asking again."""


class ProphetXLoginError(ProphetXReadError):
    """The session login failed: the whole snapshot stops (no burst of retried logins)."""


def session_expiry(value: Any, now: float) -> float:
    """Epoch seconds of the session's expiry from ``access_expire_time``.

    Measured 2026-12-02: epoch seconds (expiry - now = 1200). Milliseconds and a plain
    duration are accepted too; anything else is a login error, never a crash.
    """

    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise ProphetXLoginError("login expiry is not a number") from error
    if number > 1e12:  # epoch milliseconds
        return number / 1000
    if number < 1e9:  # a duration in seconds
        return now + number
    return number


def key_path() -> Path:
    return Path(os.environ.get("PROPHETX_KEY_PATH") or DEFAULT_KEY_PATH)


def snapshot_path() -> Path:
    root = os.environ.get("PAPER_ARTIFACT_DIR") or str(
        Path(os.environ.get("DATA_DIR") or "data") / "derived"
    )
    return Path(root) / "prophetx_snapshot.json"


# -- pure normalization ---------------------------------------------------------------------


def _dec(value: Any) -> Decimal | None:
    try:
        out = Decimal(str(value))
    except (ArithmeticError, ValueError, TypeError):
        return None
    return out if out.is_finite() else None


def _best(levels: Any) -> dict | None:
    """The best (first) priced level of one outcome's ladder, with a positive stake."""

    for level in levels or []:
        if not isinstance(level, dict):
            continue
        price, stake = _dec(level.get("price")), _dec(level.get("value"))
        if price is None or stake is None or stake <= 0:
            continue
        try:
            american_to_probability(price)
        except ValueError:
            continue
        return {
            "price": str(price),
            "value": str(stake),
            "strike_id": str(level.get("strike_id") or ""),
            "outcome_id": level.get("outcome_id"),
            "competitor_id": level.get("competitor_id"),
            "name": level.get("name"),
            "strike": None if level.get("strike") is None else str(level.get("strike")),
        }
    return None


def _ladders(entry: dict) -> list[list]:
    return [side for side in (entry.get("selections") or []) if isinstance(side, list)]


def _first(levels: list) -> dict:
    return next((x for x in levels if isinstance(x, dict)), {})


def normalize_event(event: dict, markets: list[dict]) -> dict | None:
    """One event's full-game moneyline, spread and total lines, by canonical side (pure).

    Spread ``strike`` is the **home** handicap (as Novig and the canonical market); total
    ``strike`` is the line. Anything ambiguous is dropped, never guessed.
    """

    competitors = event.get("competitors") or []
    home = [c for c in competitors if c.get("side") == "home"]
    away = [c for c in competitors if c.get("side") == "away"]
    if len(home) != 1 or len(away) != 1:
        return None
    home_id, away_id = home[0].get("id"), away[0].get("id")
    lines: list[dict] = []
    for market in markets or []:
        kind = MAIN_SUB_TYPES.get(str(market.get("sub_type") or ""))
        if kind is None or str(market.get("status") or "").lower() != "active":
            continue
        entries = (
            [market]
            if kind == "MONEY"
            else [m for m in market.get("market_strikes") or [] if isinstance(m, dict)]
        )
        for entry in entries:
            if str(entry.get("status") or market.get("status") or "").lower() != "active":
                continue
            ladders = _ladders(entry)
            if len(ladders) != 2:
                continue
            sides: dict[str, list] = {}
            strike: str | None = None
            for levels in ladders:
                head = _first(levels)
                if kind == "TOTAL":
                    name = str(head.get("name") or "").strip().lower()
                    side = (
                        "OVER"
                        if name.startswith("over")
                        else ("UNDER" if name.startswith("under") else None)
                    )
                    strike = None if head.get("strike") is None else str(head.get("strike"))
                else:
                    competitor = head.get("competitor_id")
                    side = (
                        "HOME"
                        if competitor == home_id
                        else ("AWAY" if competitor == away_id else None)
                    )
                    if kind == "SPREAD" and side == "HOME" and head.get("strike") is not None:
                        strike = str(head.get("strike"))
                if side is None or side in sides:
                    sides = {}
                    break
                sides[side] = levels
            if len(sides) != 2 or (kind != "MONEY" and strike is None):
                continue
            lines.append(
                {
                    "market_type": kind,
                    "strike": None if kind == "MONEY" else str(Decimal(strike)),
                    "market_id": market.get("id"),
                    "sides": {side: _best(levels) for side, levels in sides.items()},
                }
            )
    return {
        "event_id": event.get("event_id"),
        "name": event.get("name"),
        "scheduled": event.get("scheduled"),
        "status": event.get("status"),
        "home_team": home[0].get("name"),
        "away_team": away[0].get("name"),
        "lines": lines,
    }


def is_womens(event: dict) -> bool:
    text = " ".join(
        str(x or "")
        for x in [event.get("name"), event.get("display_name")]
        + [c.get("name") for c in event.get("competitors") or []]
    ).lower()
    return any(marker in text for marker in WOMENS_MARKERS)


@dataclass(frozen=True)
class ProphetXAsk:
    side: str
    strike_id: str
    ask: Decimal
    size_contracts: Decimal
    american: Decimal


def selection_ask(selection: dict | None, side: str) -> ProphetXAsk | None:
    """The price to buy ``side`` from one best-level entry (American price + USD stake)."""

    if not selection:
        return None
    try:
        american = Decimal(str(selection["price"]))
        stake = Decimal(str(selection.get("value") if selection.get("value") is not None else 0))
        strike_id = str(selection["strike_id"])
    except (KeyError, ArithmeticError, ValueError):
        return None
    try:
        price = american_to_probability(american)
    except ValueError:
        return None
    if stake <= 0:
        return None
    return ProphetXAsk(
        side=side,
        strike_id=strike_id,
        ask=price,
        size_contracts=stake_to_contracts(stake, price),
        american=american,
    )


def read_snapshot(path: Path | None = None, *, now: datetime | None = None) -> dict | None:
    """The executor's latest snapshot, or None if absent, unreadable or too old."""

    now = now or datetime.now(UTC)
    try:
        data = json.loads((path or snapshot_path()).read_text())
        fetched = datetime.fromisoformat(data["fetched_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if fetched.tzinfo is None or (now - fetched).total_seconds() > SNAPSHOT_MAX_AGE_SECONDS:
        return None
    return data


def write_snapshot(data: dict, path: Path | None = None) -> None:
    """Atomic replace, so the census never reads a torn file."""

    path = path or snapshot_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, sort_keys=True))
    os.replace(tmp, path)


# -- the executor-side reader ---------------------------------------------------------------


class KeyPacer:
    """One request per ``spacing`` seconds for a whole ProphetX key (reader and trader).

    Each caller reserves its slot before sleeping, so concurrent callers never send together.
    ``urgent`` callers (an order, its balance check and its confirmation) are placed after the
    last slot already *sent* (or another urgent one), ahead of queued routine reads; a routine
    read whose slot an urgent one has claimed re-queues behind it when it wakes.
    """

    def __init__(self, spacing: float = REQUEST_SPACING_SECONDS, *, sleep=asyncio.sleep):
        self.spacing, self._sleep = spacing, sleep
        self._slots: dict[int, tuple[float, bool]] = {}  # id -> (monotonic slot, urgent)
        self._ids = itertools.count()

    async def wait(self, *, urgent: bool = False) -> None:
        while True:
            now = time.monotonic()
            for key, (slot, _) in list(self._slots.items()):
                if slot < now - self.spacing:
                    del self._slots[key]
            binding = [
                slot
                for slot, is_urgent in self._slots.values()
                if not urgent or is_urgent or slot <= now
            ]
            slot = max([now] + [other + self.spacing for other in binding])
            key = next(self._ids)
            self._slots[key] = (slot, urgent)
            if slot > now:
                await self._sleep(slot - now)
            if urgent:
                return
            claimed = any(
                other_key != key and is_urgent and abs(other - slot) < self.spacing
                for other_key, (other, is_urgent) in self._slots.items()
            )
            if not claimed:
                return
            del self._slots[key]


class ProphetXReader:
    """Login + GET reads only, paced; produces market-data snapshots (no network in tests)."""

    def __init__(
        self,
        http,
        credentials: dict[str, str],
        *,
        sleep=asyncio.sleep,
        clock=time.time,
        base_url: str = BASE_URL,
    ) -> None:
        if set(credentials) != {"access_key", "secret_key"}:
            raise ProphetXReadError("ProphetX credentials must hold access_key and secret_key")
        self._http = http
        self._credentials = credentials
        self._sleep = sleep
        self._clock = clock
        self._base = base_url
        self._token: str | None = None
        self._token_expires = 0.0
        # The paper price loop and the live trader share this session: one login at a time,
        # so a second login can never replace the token an order is about to use.
        self._login_lock = asyncio.Lock()
        self._tournaments: dict[str, int] = {}
        self._tournaments_at = 0.0
        self._events: dict[str, tuple[float, list[dict]]] = {}  # league -> (read at, events)
        self.pacer = KeyPacer(sleep=sleep)  # shared with the live trader (nfr.live.prophetx_trader)
        self.requests = 0
        self.last_error: str | None = None

    async def _login(self) -> None:
        await self.pacer.wait()  # the login is a request on the key like any other
        response = await self._http.post(self._base + LOGIN_PATH, json=self._credentials)
        self.requests += 1
        if response.status_code != 200:
            raise ProphetXLoginError(f"login HTTP {response.status_code}")
        try:
            data = (response.json() or {}).get("data") or {}
        except ValueError as error:
            raise ProphetXLoginError("login response was not JSON") from error
        token, expires = data.get("access_token"), data.get("access_expire_time")
        if not token or not expires:
            raise ProphetXLoginError("login response carried no session")
        self._token_expires = session_expiry(expires, self._clock())
        self._token = str(token)

    def _expired(self) -> bool:
        return self._token is None or self._clock() > self._token_expires - TOKEN_MARGIN_SECONDS

    async def _ensure_session(self) -> None:
        if not self._expired():
            return
        async with self._login_lock:
            if self._expired():  # another caller may have logged in while this one waited
                await self._login()

    async def bearer(self) -> str:
        """The session token, logging in first if needed. Shared with the live ProphetX trader
        (``nfr.live.prophetx_trader``) so the account keeps one login call site and session."""

        await self._ensure_session()
        if self._token is None:  # pragma: no cover - _login raises instead
            raise ProphetXLoginError("no ProphetX session")
        return self._token

    def drop_session(self) -> None:
        """Forget the token (after a 401) so the next call logs in again."""

        self._token = None

    async def _pace(self, path: str) -> None:
        """A routine read's slot on the key-wide pacer (``path`` kept for callers' clarity)."""

        await self.pacer.wait()

    async def _get(self, path: str, params: dict) -> Any:
        assert_read_only("GET")
        if path not in READ_PATHS:
            raise ProphetXReadError(f"not a ProphetX read endpoint: {path}")
        await self._ensure_session()
        await self._pace(path)
        response = await self._http.get(
            self._base + path, params=params, headers={"Authorization": f"Bearer {self._token}"}
        )
        self.requests += 1
        if response.status_code == 401:
            self._token = None
        if response.status_code == 429:
            raise ProphetXRateLimited(f"{path} HTTP 429")
        if response.status_code != 200:
            raise ProphetXReadError(f"{path} HTTP {response.status_code}")
        try:
            # Off the event loop: the market responses are several MB, and the executor's
            # trading cycle shares this loop.
            body = await asyncio.to_thread(response.json)
        except ValueError as error:
            raise ProphetXReadError(f"{path} returned a non-JSON body") from error
        return (body or {}).get("data")

    async def tournaments(self) -> dict[str, int]:
        if self._tournaments and self._clock() - self._tournaments_at < TOURNAMENT_REFRESH_SECONDS:
            return self._tournaments
        data = await self._get("/mm/get_tournaments", {"has_active_events": "true"})
        by_name = {t.get("name"): t.get("id") for t in (data or {}).get("tournaments") or []}
        self._tournaments = {
            league: int(by_name[name])
            for league, name in PROPHETX_TOURNAMENTS.items()
            if by_name.get(name) is not None
        }
        self._tournaments_at = self._clock()
        return self._tournaments

    async def league_events(self, league: str, tournament_id: int) -> list[dict]:
        """A league's listed events (ids, teams, start; no prices), reused for
        EVENT_LIST_REFRESH_SECONDS."""

        cached = self._events.get(league)
        if cached and self._clock() - cached[0] < EVENT_LIST_REFRESH_SECONDS:
            return cached[1]
        data = await self._get("/mm/get_sport_events", {"tournament_id": tournament_id})
        events = list((data or {}).get("sport_events") or [])
        self._events[league] = (self._clock(), events)
        return events

    async def snapshot(self, now: datetime | None = None) -> dict:
        """Every listed league's pregame events (within the horizon) and their main lines.

        Prices come from ``get_multiple_markets`` for up to 50 events per request across
        leagues; each event carries ``fetched_at``, when its prices were read. The snapshot's
        ``fetched_at`` is the oldest of those (the census and the live gate judge that)."""

        now = now or datetime.now(UTC)
        started_at = datetime.now(UTC)
        out: dict[str, Any] = {"leagues": {}, "errors": []}
        wanted: list[tuple[str, dict]] = []
        for league, tournament_id in (await self.tournaments()).items():
            out["leagues"][league] = []
            try:
                listed = await self.league_events(league, tournament_id)
            except (ProphetXLoginError, ProphetXRateLimited):
                raise  # no per-league retry of a failed login; a 429 backs the loop off
            except ProphetXReadError as error:
                out["errors"].append({"league": league, "error": str(error)[:80]})
                continue
            for event in listed:
                if event.get("status") != "not_started" or is_womens(event):
                    continue
                try:
                    start = datetime.fromisoformat(str(event["scheduled"]))
                except (KeyError, ValueError, TypeError):
                    continue
                if start.tzinfo is None:
                    continue  # an unzoned time cannot be compared; skip, never guess
                if 0 <= (start - now).total_seconds() <= HORIZON_SECONDS:
                    wanted.append((league, event))
        stamps = []
        for i in range(0, len(wanted), EVENTS_PER_MARKETS_CALL):
            chunk = wanted[i : i + EVENTS_PER_MARKETS_CALL]
            read_at = datetime.now(UTC)
            try:
                markets = await self._get(
                    "/v4/mm/get_multiple_markets",
                    {"event_ids": ",".join(str(e["event_id"]) for _, e in chunk)},
                )
            except (ProphetXLoginError, ProphetXRateLimited):
                raise
            except ProphetXReadError as error:
                for league in sorted({league for league, _ in chunk}):
                    out["errors"].append({"league": league, "error": str(error)[:80]})
                continue
            stamps.append(read_at)
            for league, event in chunk:
                item = normalize_event(event, (markets or {}).get(str(event["event_id"])) or [])
                if item is not None:
                    item["fetched_at"] = read_at.isoformat()
                    out["leagues"][league].append(item)
        if wanted and not stamps:
            # Every price read failed: raise, so the loop backs off and the last good snapshot
            # ages out (the census reports it stale) instead of an empty one looking fresh.
            raise ProphetXReadError(f"every price read failed: {out['errors'][:1]}")
        # The oldest price read in this pass (the pass start if nothing was read).
        out["fetched_at"] = min(stamps, default=started_at).isoformat()
        out["requests"] = self.requests
        return out


def paper_prices_enabled(environ=None) -> bool:
    """On unless the owner set ``PROPHETX_PAPER_PRICES=0`` (approved 2026-12-02)."""

    env = os.environ if environ is None else environ
    return (env.get(PAPER_PRICES_SWITCH) or "").strip() != "0"


def load_reader(http, environ=None) -> tuple[ProphetXReader | None, str | None]:
    """A reader from the executor-only credentials file, or (None, reason)."""

    if not paper_prices_enabled(environ):
        return None, f"off ({PAPER_PRICES_SWITCH}=0)"
    path = key_path()
    if not path.is_file():
        return None, "no ProphetX key file"
    try:
        raw = json.loads(path.read_text())
        creds = {"access_key": str(raw["access_key"]), "secret_key": str(raw["secret_key"])}
    except (OSError, ValueError, KeyError, TypeError):
        return None, "ProphetX key file unreadable"
    return ProphetXReader(http, creds), None


def rate_limit_retry_seconds(consecutive: int) -> float:
    """Wait before retrying after the ``consecutive``-th 429 in a row: 2, 4, 8 ... capped."""

    return min(SNAPSHOT_RETRY_SECONDS, SNAPSHOT_RATE_LIMIT_RETRY_SECONDS * 2 ** (consecutive - 1))


async def snapshot_loop(reader: ProphetXReader, *, every: float = SNAPSHOT_EVERY_SECONDS):
    """Executor background task: refresh the snapshot forever; failures back off, never raise."""

    limited = 0  # consecutive 429s
    while True:  # pragma: no cover - exercised on the server
        started = time.monotonic()
        try:
            data = await reader.snapshot()
            await asyncio.to_thread(write_snapshot, data)
            reader.last_error = None
            limited = 0
        except ProphetXRateLimited as error:
            limited += 1
            reader.last_error = f"{type(error).__name__}: {str(error)[:80]}"
            delay = rate_limit_retry_seconds(limited)
            logger.warning("prophetx snapshot rate-limited; retrying in %.0f s", delay)
            await asyncio.sleep(delay)
            continue
        except Exception as error:  # noqa: BLE001 - paper prices never stop the executor
            limited = 0
            reader.last_error = f"{type(error).__name__}: {str(error)[:80]}"
            logger.warning("prophetx snapshot failed: %s", reader.last_error)
            await asyncio.sleep(SNAPSHOT_RETRY_SECONDS)  # outage: back off
        await asyncio.sleep(max(0.5, every - (time.monotonic() - started)))
