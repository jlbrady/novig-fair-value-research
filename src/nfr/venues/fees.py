"""Per-venue fee models for the best-venue paper strategy (``config/venue_fees.yaml``).

Fees are always computed at the **actual** position quantity. A schedule whose
``fee_verified`` is false still prices observations but refuses entries
(``docs/ARCHITECTURE.md``: an unknown or unverified fee schedule refuses candidates).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from pathlib import Path

import yaml

from nfr.config import Strategy
from nfr.kalshi import fee_per_contract as kalshi_fee_per_contract

CONFIG = Path("config/venue_fees.yaml")
ONE = Decimal(1)
CENT = Decimal("0.01")


@dataclass(frozen=True)
class VenueFees:
    venue: str
    model: str
    fee_verified: bool
    source: str
    schedule_version: str
    fee_reviewed_on: str | None = None
    coefficient: Decimal | None = None
    rate: Decimal | None = None
    rounding: Decimal | None = None
    whole_contracts: bool = False
    settlement_confirmed_leagues: tuple[str, ...] | str = field(default=())

    def league_confirmed(self, league: str | None) -> bool:
        if self.settlement_confirmed_leagues == "all":
            return True
        return str(league or "").upper() in {
            str(x).upper() for x in self.settlement_confirmed_leagues
        }


def _dec(value) -> Decimal | None:
    return None if value in (None, "") else Decimal(str(value))


def load_venue_fees(path: Path | str = CONFIG) -> dict[str, VenueFees]:
    raw = yaml.safe_load(Path(path).read_text()) or {}
    out = {}
    for venue, spec in raw.items():
        leagues = spec.get("settlement_confirmed_leagues") or ()
        out[venue] = VenueFees(
            venue=venue,
            model=str(spec["model"]),
            fee_verified=spec.get("fee_verified") is True,
            source=str(spec.get("source") or ""),
            schedule_version=str(spec.get("schedule_version") or ""),
            fee_reviewed_on=str(spec.get("fee_reviewed_on") or "") or None,
            coefficient=_dec(spec.get("coefficient")),
            rate=_dec(spec.get("rate")),
            rounding=_dec(spec.get("rounding")),
            whole_contracts=spec.get("whole_contracts") is True,
            settlement_confirmed_leagues=leagues if leagues == "all" else tuple(leagues),
        )
    return out


@dataclass(frozen=True)
class FeeQuote:
    per_contract: Decimal
    basis: str  # "charged_at_fill" | "expected_commission_at_robust_fair"


def fee_for(
    fees: VenueFees,
    *,
    price: Decimal,
    quantity: Decimal,
    robust_fair: Decimal | None = None,
    kalshi_multiplier: Decimal = ONE,
) -> FeeQuote | None:
    """Fee per $1-payout contract at the real position size, or None if not computable."""

    price, quantity = Decimal(price), Decimal(quantity)
    if quantity <= 0 or not Decimal(0) < price < ONE:
        return None
    if fees.model == "kalshi_quadratic":
        strategy = Strategy(fee_multiplier=Decimal(kalshi_multiplier))
        fee = kalshi_fee_per_contract(price, quantity, strategy)
        return None if fee is None else FeeQuote(fee, "charged_at_fill")
    if fees.model == "quadratic_taker":
        if fees.coefficient is None:
            return None
        total = fees.coefficient * price * (ONE - price) * quantity
        step = fees.rounding or Decimal("0.00001")
        total = (total / step).to_integral_value(rounding=ROUND_CEILING) * step
        return FeeQuote(total / quantity, "charged_at_fill")
    if fees.model == "commission_on_net_winnings":
        # Expected commission r × q × (1 − P) per contract, at the conservative robust q.
        if fees.rate is None or robust_fair is None:
            return None
        return FeeQuote(
            fees.rate * Decimal(robust_fair) * (ONE - price), "expected_commission_at_robust_fair"
        )
    return None


def settlement_fee(
    fees: VenueFees, *, stake: Decimal, payout: Decimal, quoted_total: Decimal
) -> Decimal:
    """Fee actually charged at settlement: the real commission on net winnings for a
    commission venue (nothing on a loss, void or push), otherwise the fill fee as quoted."""

    if fees.model == "commission_on_net_winnings" and fees.rate is not None:
        # Rounded to the cent: the owner's three ProphetX fills (2026-12-02) were charged
        # $0.01 on $0.60 net and $0.02 on $0.97 net (2% = 0.012 and 0.0194).
        commission = fees.rate * max(Decimal(0), Decimal(payout) - Decimal(stake))
        return commission.quantize(CENT, rounding=ROUND_HALF_UP)
    return Decimal(quoted_total)
