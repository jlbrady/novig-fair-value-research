"""Execution guard: what this build may sign and send to a venue (docs/SAFETY.md, docs/LIVE_TRADING.md).

Real-money execution was added on 2026-12-01 as the owner's own reviewed change. It is
*gated*, never implicit. An order reaches Kalshi only when every layer below agrees:

1. Build: ``nfr.kalshi.Signer`` signs ``GET`` anywhere and exactly one write,
   ``POST /trade-api/v2/portfolio/events/orders`` (create order). No cancel, amend, transfer,
   withdrawal, key or subaccount route can be signed; ``tests/test_safety.py`` fails the
   build if a second write call site or route appears.
2. Credentials: only the ``executor`` container receives the trade key
   (``KALSHI_TRADE_KEY_ID`` + ``secrets/live/``). The API and runner get no venue
   credential (docker-compose.backend.yml); the old full-access ``KALSHI_API_KEY_ID`` is
   blanked everywhere.
3. Server switch: the executor sends nothing unless ``LIVE_EXECUTION_ENABLED=1`` is set in
   the server's ``.env`` (``live_execution_enabled``).
4. Arm switch: real-money trading defaults to OFF. The owner turns it on from the website
   with the site password (``nfr.live.control``); turning it off needs no password.
5. Risk limits (``nfr.live.limits``): $10 per order, $100 realized loss per UTC day, 50 open
   positions, one per game, and automatic disarm on any unexpected venue response.

Paper trading is unaffected by all of this and keeps running.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

# "gated-live": able to trade real money only through the layers above. Paper is unchanged.
EXECUTION_MODE = "gated-live"
ALLOWED_SIGNED_METHODS = frozenset({"GET", "POST"})
# The one venue write this build can authenticate: Kalshi Create Order (V2). Exact path, no
# prefixes, no parameters.
ORDER_CREATE_PATH = "/trade-api/v2/portfolio/events/orders"
ALLOWED_SIGNED_WRITES = frozenset({("POST", ORDER_CREATE_PATH)})
LIVE_SWITCH_VARIABLE = "LIVE_EXECUTION_ENABLED"

# Multi-venue live trading (owner request 2026-12-02, docs/LIVE_MULTI_VENUE.md). Each venue's
# client may send exactly one write, its order-create route, and only when the venue is named
# in the server's LIVE_VENUES (default: Kalshi alone, i.e. unchanged). Exact paths, no
# prefixes; cancel, batch, key, subaccount and funds routes stay unsignable everywhere (the one
# exception, a read: NOVIG_SUBACCOUNT_BALANCE_PATH below).
LIVE_VENUES_VARIABLE = "LIVE_VENUES"
KNOWN_LIVE_VENUES = frozenset({"kalshi", "novig", "prophetx"})
DEFAULT_LIVE_VENUES = frozenset({"kalshi"})
NOVIG_ORDER_CREATE_PATH = "/v3/orders"
PROPHETX_ORDER_CREATE_PATH = "/partner/v4/mm/submit_order"
# Which paper strategy the executor mirrors. Anything but exactly the best-venue strategy id
# means the Kalshi-only strategy (the behaviour before multi-venue trading).
LIVE_MIRROR_VARIABLE = "LIVE_MIRROR_STRATEGY"
KALSHI_MIRROR = "ssd-paper-ev"
BEST_MIRROR = "ssd-paper-ev-best"
VENUE_ORDER_WRITES = {
    "novig": ("POST", NOVIG_ORDER_CREATE_PATH),
    "prophetx": ("POST", PROPHETX_ORDER_CREATE_PATH),
}

# The one Novig subaccount route this build may sign (owner request 2026-12-03, Live page):
# a GET of one subaccount's balance, addressed by its trading key ID (a canonical UUID).
# Opening, labelling, funding or transferring to a subaccount, its keys and the subaccount
# list stay unsignable (``assert_novig_read``; tests/test_safety.py).
NOVIG_SUBACCOUNT_BALANCE_PATH = "/v3/account/subaccounts/{key_id}/balance"
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


class LiveTradingDisabled(PermissionError):
    """Raised for any attempt to authenticate a venue request this build does not allow."""


def assert_signable(method: str, path: str) -> None:
    """Allow ``GET`` on any path and only the allow-listed writes; refuse everything else."""

    verb = str(method).upper()
    route = str(path).split("?")[0]
    if verb == "GET":
        return
    if (verb, route) not in ALLOWED_SIGNED_WRITES:
        raise LiveTradingDisabled(
            f"refusing to sign {verb} {route}: the only venue write this build allows is "
            f"POST {ORDER_CREATE_PATH}"
        )


def assert_read_only(method: str) -> None:
    """For read-only clients (research, settlement): refuse every write outright."""

    if str(method).upper() != "GET":
        raise LiveTradingDisabled(
            f"read-only client: refusing to sign a {str(method).upper()} venue request"
        )


def novig_subaccount_balance_path(key_id: str) -> str:
    """The subaccount balance route for one trading key ID (must be a canonical UUID)."""

    key = str(key_id).strip().lower()
    if not _UUID.fullmatch(key):
        raise LiveTradingDisabled("a Novig subaccount is addressed by a lowercase UUID key ID")
    return NOVIG_SUBACCOUNT_BALANCE_PATH.format(key_id=key)


def assert_novig_read(method: str, path: str) -> None:
    """Novig signed reads: ``GET`` only, no percent-encoded path, and no subaccount route but
    one subaccount's balance (``NOVIG_SUBACCOUNT_BALANCE_PATH``)."""

    assert_read_only(method)
    route = str(path).split("?")[0]
    if "%" in route:
        raise LiveTradingDisabled(f"refusing to sign GET {route}: encoded Novig paths are refused")
    if "subaccount" not in route.lower():
        return
    prefix, suffix = NOVIG_SUBACCOUNT_BALANCE_PATH.split("{key_id}")
    if not (
        route.startswith(prefix)
        and route.endswith(suffix)
        and _UUID.fullmatch(route[len(prefix) : -len(suffix)])
    ):
        raise LiveTradingDisabled(
            f"refusing to sign GET {route}: the only Novig subaccount read this build allows is "
            f"GET {NOVIG_SUBACCOUNT_BALANCE_PATH}"
        )


def live_execution_enabled(environ=None) -> bool:
    """The server-side switch. Anything but exactly ``1`` means off."""

    env = os.environ if environ is None else environ
    return (env.get(LIVE_SWITCH_VARIABLE) or "").strip() == "1"


def credential_exposure(environ=None) -> dict[str, bool]:
    """Which spend-capable credentials this process could use (values are never read out)."""

    env = os.environ if environ is None else environ
    key_path = (env.get("KALSHI_PRIVATE_KEY_PATH") or "").strip()
    trade_path = (env.get("KALSHI_TRADE_KEY_PATH") or "").strip()
    novig_path = (env.get("NOVIG_KEY_PATH") or "").strip()
    return {
        "kalshi_key_id": bool((env.get("KALSHI_API_KEY_ID") or "").strip()),
        "kalshi_private_key": bool(key_path) and Path(key_path).is_file(),
        "kalshi_trade_key_id": bool((env.get("KALSHI_TRADE_KEY_ID") or "").strip()),
        "kalshi_trade_key": bool(trade_path) and Path(trade_path).is_file(),
        # Paper-only venues (nfr.venues): GET-only use, but the keys can trade.
        "novig_key_id": bool((env.get("NOVIG_KEY_ID") or "").strip()),
        "novig_key": bool(novig_path) and Path(novig_path).is_file(),
        "prophetx_api_key": bool((env.get("PROPHETX_API_KEY") or "").strip()),
        "odds_api_key": bool((env.get("ODDS_API_KEY") or "").strip()),
    }


def live_venues(environ=None) -> frozenset[str]:
    """Venues the executor may send real orders to: ``LIVE_VENUES`` (comma-separated).

    Unset means Kalshi only (the behaviour before multi-venue trading). Unknown names are
    ignored, never guessed; an empty or all-unknown value means no venue at all.
    """

    env = os.environ if environ is None else environ
    raw = env.get(LIVE_VENUES_VARIABLE)
    if raw is None:
        return DEFAULT_LIVE_VENUES
    names = {part.strip().lower() for part in raw.split(",") if part.strip()}
    return frozenset(names & KNOWN_LIVE_VENUES)


def assert_venue_write(venue: str, method: str, path: str) -> None:
    """A Novig/ProphetX client may sign exactly its venue's order-create route (else raise)."""

    allowed = VENUE_ORDER_WRITES.get(venue)
    if allowed is None or (str(method).upper(), path) != allowed:
        raise LiveTradingDisabled(
            f"refusing to send {str(method).upper()} {path} to {venue}: the only write allowed "
            f"there is {allowed[0] + ' ' + allowed[1] if allowed else 'none'}"
        )


def live_mirror_strategy(environ=None) -> str:
    """``ssd-paper-ev-best`` only if ``LIVE_MIRROR_STRATEGY`` is exactly that, else Kalshi's."""

    env = os.environ if environ is None else environ
    value = (env.get(LIVE_MIRROR_VARIABLE) or "").strip()
    return BEST_MIRROR if value == BEST_MIRROR else KALSHI_MIRROR
