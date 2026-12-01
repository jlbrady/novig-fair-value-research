"""Paper-only execution guard. This build cannot place, amend or cancel a venue order.

Layers, each sufficient on its own (docs/SAFETY.md):

1. No order path: nothing in ``src``, ``research`` or ``scripts`` issues a write request to
   Kalshi; ``tests/test_safety.py`` fails the build if one appears.
2. ``nfr.kalshi.Signer`` refuses to sign anything but ``GET``, so even new code cannot
   authenticate an order request without first changing this module.
3. The deployed containers receive no Kalshi credentials (docker-compose.backend.yml blanks
   them and no longer mounts ``secrets/``): production reads only public market data.
4. ``EXECUTION_MODE`` is reported by ``/api/v1/system/health`` so the dashboard shows it.

Moving to real-money trading is a deliberate owner decision: a reviewed change to this module,
a new execution component, and newly issued, limited credentials. Never a configuration flip.
"""

from __future__ import annotations

import os
from pathlib import Path

EXECUTION_MODE = "paper"
ALLOWED_SIGNED_METHODS = frozenset({"GET"})


class LiveTradingDisabled(PermissionError):
    """Raised for any attempt to authenticate a non-read venue request."""


def assert_read_only(method: str) -> None:
    if str(method).upper() not in ALLOWED_SIGNED_METHODS:
        raise LiveTradingDisabled(
            f"{EXECUTION_MODE}-only build: refusing to sign a {str(method).upper()} venue request"
        )


def credential_exposure(environ=None) -> dict[str, bool]:
    """Which spend-capable credentials this process could use (values are never read out)."""

    env = os.environ if environ is None else environ
    key_path = (env.get("KALSHI_PRIVATE_KEY_PATH") or "").strip()
    return {
        "kalshi_key_id": bool((env.get("KALSHI_API_KEY_ID") or "").strip()),
        "kalshi_private_key": bool(key_path) and Path(key_path).is_file(),
        "odds_api_key": bool((env.get("ODDS_API_KEY") or "").strip()),
    }
