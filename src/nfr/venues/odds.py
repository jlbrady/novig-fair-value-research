"""Price and size conversions shared by the venue adapters (pure functions)."""

from __future__ import annotations

from decimal import Decimal

ONE = Decimal(1)
HUNDRED = Decimal(100)


def american_to_probability(odds: Decimal | int | str) -> Decimal:
    """Price per $1 of payout for American odds: −150 → 0.6, +150 → 0.4."""

    value = Decimal(str(odds))
    if value == 0 or -HUNDRED < value < HUNDRED:
        raise ValueError(f"invalid American odds {odds}")
    if value < 0:
        return -value / (-value + HUNDRED)
    return HUNDRED / (value + HUNDRED)


def stake_to_contracts(stake: Decimal, price: Decimal) -> Decimal:
    """$1-payout contracts bought by ``stake`` dollars at ``price`` (decimal odds 1/price)."""

    price = Decimal(price)
    if not Decimal(0) < price < ONE:
        raise ValueError("price must be in (0, 1)")
    return Decimal(stake) / price
