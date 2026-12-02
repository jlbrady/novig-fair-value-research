"""ProphetX, fixtures only (docs/VENUE_VERIFICATION_NOVIG_PROPHETX.md §2).

Market data needs an affiliate key issued by request, the market-data API has no results
endpoint, and no fee rate is published, so ProphetX is **not wired into the runner**. This
module normalizes recorded ``get_markets`` selections for tests and for the day those gaps
close. It has no network client and no write path.

* ``price`` is American odds; every outcome is a buy-only instrument (no back/lay).
* ``value`` is the USD **stake** available at that price, so contracts = stake / price.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from nfr.venues.odds import american_to_probability, stake_to_contracts


@dataclass(frozen=True)
class ProphetXAsk:
    side: str
    strike_id: str
    ask: Decimal
    size_contracts: Decimal
    american: Decimal


def selection_ask(selection: dict, side: str) -> ProphetXAsk | None:
    """The best price to buy ``side`` from one selection entry (price + available stake)."""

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
