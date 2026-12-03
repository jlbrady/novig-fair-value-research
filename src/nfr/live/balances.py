"""Each book's balances for the live page (owner request 2026-12-03); read-only GETs.

A background task in the executor reads, once a minute:

- Kalshi: the total and each exchange shard's balance (``GET /portfolio/balance``, the read the
  executor already makes before sending an order);
- ProphetX: the account balance (``GET /v4/mm/get_balance``, read before every ProphetX order);
- Novig: the main (cash) wallet (``GET /v3/account/balance``) and the trading subaccount
  (a GET of ``nfr.safety.NOVIG_SUBACCOUNT_BALANCE_PATH`` for ``NOVIG_TRADE_KEY_ID``, the one
  subaccount route the build allows, owner request 2026-12-03), both with the owner's
  management key.

Nothing here can move money; a failed read is shown on the page and never disarms anything
(the trading path keeps its own balance checks and disarms).
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from decimal import ROUND_DOWN, Decimal
from typing import Any

logger = logging.getLogger(__name__)

BALANCE_EVERY_SECONDS = 60.0


def _money(value: Decimal | None) -> str | None:
    """Cents, rounded down: the page never shows more money than the book holds."""

    return None if value is None else str(value.quantize(Decimal("0.01"), rounding=ROUND_DOWN))


def _problem(error: Exception) -> str:
    return f"{type(error).__name__}: {str(error)[:120]}"


class BalanceWatch:
    """The latest balance per book, ``{"kalshi": {...}, "prophetx": {...}, "novig": {...}}``.

    ``kalshi``: an object with ``balances()`` -> ``(total, {shard: amount})``;
    ``prophetx``: one with ``balance()`` -> ``Decimal | None``;
    ``novig``: one with ``account_balance()`` and ``subaccount_balance(key_id)`` ->
    ``Decimal | None`` (management key); ``novig_subaccount``: the trading key ID.
    Any of them may be ``None`` (no key or not built): that book shows why.
    """

    def __init__(
        self, *, kalshi=None, prophetx=None, novig=None, novig_subaccount=None, problems=None
    ):
        self.kalshi, self.prophetx, self.novig = kalshi, prophetx, novig
        self.novig_subaccount = (novig_subaccount or "").strip() or None
        self.problems = dict(problems or {})
        self.books: dict[str, dict[str, Any]] = {}

    async def refresh(self, now: datetime | None = None) -> dict[str, dict[str, Any]]:
        now = now or datetime.now(UTC)
        stamp = now.isoformat()
        self.books["kalshi"] = await self._read_kalshi(stamp)
        self.books["prophetx"] = await self._read_one(self.prophetx, "balance", "prophetx", stamp)
        novig = await self._read_one(self.novig, "account_balance", "novig", stamp)
        novig["wallet"] = novig.pop("total")
        novig.update(await self._read_novig_subaccount(stamp))
        self.books["novig"] = novig
        return self.books

    async def _read_novig_subaccount(self, stamp: str) -> dict[str, Any]:
        """The trading subaccount, kept apart from the wallet: either read may fail alone."""

        entry = {"subaccount": None, "subaccount_read_at": None, "subaccount_error": None}
        if self.novig is None:
            entry["subaccount_error"] = self.problems.get("novig") or "no novig key loaded"
        elif self.novig_subaccount is None:
            entry["subaccount_error"] = "no trading key ID (NOVIG_TRADE_KEY_ID) on the server"
        else:
            try:
                value = await self.novig.subaccount_balance(self.novig_subaccount)
            except Exception as error:  # noqa: BLE001 - shown on the page
                entry["subaccount_error"] = _problem(error)
            else:
                entry.update(subaccount=_money(value), subaccount_read_at=stamp)
                if value is None:
                    entry["subaccount_error"] = "balance missing from the response"
                return entry
        previous = self.books.get("novig") or {}
        if previous.get("subaccount_read_at"):
            entry["subaccount"] = previous.get("subaccount")
            entry["subaccount_read_at"] = previous["subaccount_read_at"]
        return entry

    async def _read_kalshi(self, stamp: str) -> dict[str, Any]:
        entry = {"total": None, "shards": {}, "read_at": None, "error": None}
        if self.kalshi is None:
            entry["error"] = self.problems.get("kalshi") or "no Kalshi trade key loaded"
            return self._keep("kalshi", entry)
        try:
            total, shards = await self.kalshi.balances()
        except Exception as error:  # noqa: BLE001 - shown on the page; trading has its own check
            entry["error"] = _problem(error)
            return self._keep("kalshi", entry)
        entry.update(
            total=_money(total),
            shards={str(i): _money(amount) for i, amount in sorted(shards.items())},
            read_at=stamp,
        )
        return entry

    async def _read_one(self, client, method: str, book: str, stamp: str) -> dict[str, Any]:
        entry = {"total": None, "read_at": None, "error": None}
        if client is None:
            entry["error"] = self.problems.get(book) or f"no {book} key loaded"
            return self._keep(book, entry)
        try:
            value = await getattr(client, method)()
        except Exception as error:  # noqa: BLE001 - shown on the page
            entry["error"] = _problem(error)
            return self._keep(book, entry)
        entry.update(total=_money(value), read_at=stamp)
        if value is None:
            entry["error"] = "balance missing from the response"
        return entry

    def _keep(self, book: str, entry: dict) -> dict:
        """On a failed read keep the last good figures (with their read time) and the error."""

        previous = self.books.get(book) or {}
        if book == "novig":
            previous = {**previous, "total": previous.get("wallet")}
        if previous.get("read_at"):
            for key in ("total", "shards", "read_at"):
                if key in previous and (key != "shards" or "shards" in entry):
                    entry[key] = previous[key]
        return entry


async def balance_loop(watch: BalanceWatch, every: float = BALANCE_EVERY_SECONDS) -> None:
    """Refresh forever; never raises (a failed read is recorded per book)."""

    while True:
        try:
            await watch.refresh()
        except Exception:  # pragma: no cover - refresh catches per book
            logger.exception("balance refresh failed")
        await asyncio.sleep(every)
