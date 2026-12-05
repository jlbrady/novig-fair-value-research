"""Points -> probability: Pinnacle's probability for a spread or total line it does not quote.

Used only to score a paper trade's close (``nfr.trade_close``) when the trade's own line has
left Pinnacle's closing ladder. Nothing prices, sizes or places a trade with it.

Model (``config/line_conversion.json``, fitted by ``research/fit_line_conversion.py`` on
Pinnacle's own ladders and validated out of sample, by game, in that file):

* The outcome X is a whole number: the home margin for a spread, the game total for a total.
  A line is a half-point threshold x; a spread's HOME side at home point ``s`` wins when
  ``X > -s``, a total's OVER at ``t`` when ``X > t``.
* P(X = k) is proportional to ``exp(-((k - mu) / sigma)^2 / 2) * w(k)``. ``sigma = a + b *
  game total`` per league and market type; ``w`` are key-number weights read from Pinnacle's
  adjacent lines (NFL 3 and 7, ...), keyed by ``|k|`` for spreads; a spread has no ties
  (``w(0) = 0``).
* ``mu`` is solved so the anchor line (a line Pinnacle does quote) has its de-vigged
  probability; the target line's probability is then read off the same distribution.
* A whole-number anchor (Pinnacle's main line at, say, 215) can push: its de-vigged price is
  "wins, given no push", ``P(X > x | X != x)``, and is solved as such. Whole-number anchors
  have their own validated distance (``push_max_points``).

Pure standard library: the production image has no numpy.
"""

from __future__ import annotations

import json
import math
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

CONFIG = Path("config/line_conversion.json")
SIGMA_BOUNDS = (0.3, 60.0)
# The distribution is summed over mu +/- this many sigmas.
SPAN_SIGMAS = 9
BISECTION_STEPS = 80


@lru_cache(maxsize=1)
def _config(path: str = str(CONFIG)) -> dict:
    return json.loads(Path(path).read_text())


def version(path: Path = CONFIG) -> str:
    return _config(str(path))["version"]


def threshold(market_type: str, strike: Decimal) -> float:
    """The outcome threshold x of a line: P(HOME / OVER wins) = P(X > x)."""

    return -float(strike) if market_type == "SPREAD" else float(strike)


def sigma_for(params: dict, game_total: Decimal | float | None) -> float:
    if game_total is None:
        sigma = float(params["sigma"])
    else:
        sigma = float(params["a"]) + float(params["b"]) * float(game_total)
    return min(max(sigma, SIGMA_BOUNDS[0]), SIGMA_BOUNDS[1])


def _weight(params: dict, spread: bool, k: int) -> float:
    if spread and k == 0:
        return 0.0
    weights = params.get("weights") or {}
    return float(weights.get(str(abs(k) if spread else k), 1.0))


def survival(
    x: float, mu: float, sigma: float, params: dict, spread: bool, given_no_push: bool = False
) -> float:
    """P(X > x) under the weighted discrete normal; ``given_no_push``: P(X > x | X != x)."""

    low = math.floor(mu - SPAN_SIGMAS * sigma)
    high = math.ceil(mu + SPAN_SIGMAS * sigma)
    if not spread:
        # A total is never negative: with mu far below zero the mass piles up at 0.
        low = max(low, 0)
        high = max(high, low + 1)
    # Relative to the largest exponent, so a centre far outside the range never underflows.
    exponents = [(k, -0.5 * ((k - mu) / sigma) ** 2) for k in range(low, high + 1)]
    peak = max(exponent for _, exponent in exponents)
    above = total = 0.0
    for k, exponent in exponents:
        if given_no_push and k == x:
            continue
        mass = math.exp(exponent - peak) * _weight(params, spread, k)
        total += mass
        if k > x:
            above += mass
    return above / total if total > 0 else math.nan


def is_push_line(strike: Decimal | float) -> bool:
    """A whole-number line: the outcome can land on it (a push)."""

    return Decimal(str(strike)) % 1 == 0


def solve_mu(
    x0: float, s0: float, sigma: float, params: dict, spread: bool, push: bool = False
) -> float | None:
    """The centre that gives the anchor line probability ``s0``; ``None`` if unreachable."""

    def at(mu: float) -> float:
        return survival(x0, mu, sigma, params, spread, given_no_push=push)

    low, high = x0 - 12 * sigma, x0 + 12 * sigma
    if not at(low) < s0 < at(high):
        return None
    for _ in range(BISECTION_STEPS):
        mid = (low + high) / 2
        if at(mid) < s0:
            low = mid
        else:
            high = mid
    return (low + high) / 2


def max_points(params: dict, anchor_strike: Decimal | float) -> Decimal:
    """The validated conversion distance from this anchor (whole-number anchors separately)."""

    key = "push_max_points" if is_push_line(anchor_strike) else "max_points"
    return Decimal(str(params.get(key, 0)))


def model_for(league: str, market_type: str, config: dict | None = None) -> dict | None:
    models = (config or _config())["models"]
    return models.get(f"{str(league).upper()}:{market_type}")


def convert_probability(
    params: dict,
    market_type: str,
    *,
    anchor_strike: Decimal,
    anchor_probability: float,
    target_strike: Decimal,
    game_total: Decimal | float | None,
) -> float | None:
    """HOME / OVER probability at ``target_strike`` given it at ``anchor_strike``."""

    spread = market_type == "SPREAD"
    sigma = sigma_for(params, game_total)
    mu = solve_mu(
        threshold(market_type, anchor_strike),
        float(anchor_probability),
        sigma,
        params,
        spread,
        push=is_push_line(anchor_strike),
    )
    if mu is None:
        return None
    return survival(threshold(market_type, target_strike), mu, sigma, params, spread)


def convert(
    league: str,
    market_type: str,
    *,
    anchor_strike: Decimal,
    anchor_probability: Decimal,
    target_strike: Decimal,
    game_total: Decimal | None,
    config: dict | None = None,
) -> Decimal | None:
    """Converted probability, or ``None`` without a validated model or beyond its range."""

    if market_type not in ("SPREAD", "TOTAL"):
        return None
    params = model_for(league, market_type, config)
    if params is None:
        return None
    if abs(Decimal(target_strike) - Decimal(anchor_strike)) > max_points(params, anchor_strike):
        return None
    value = convert_probability(
        params,
        market_type,
        anchor_strike=Decimal(anchor_strike),
        anchor_probability=float(anchor_probability),
        target_strike=Decimal(target_strike),
        game_total=game_total,
    )
    if value is None or not math.isfinite(value):
        return None
    return Decimal(str(round(value, 10)))


def push_probability(
    league: str,
    market_type: str,
    *,
    strike: Decimal,
    first_side_probability: Decimal | float,
    game_total: Decimal | float | None,
    config: dict | None = None,
) -> Decimal | None:
    """P(the result lands exactly on a whole-number line), from Pinnacle's price on that line.

    ``first_side_probability`` is the de-vigged HOME / OVER price of the same whole-number line,
    i.e. P(win | no push). ``None`` without a model whose whole-number anchors validated
    (``push_max_points`` > 0): the push mass is the difference of the two half-point lines
    either side, which that validation predicts out of sample.
    """

    if market_type not in ("SPREAD", "TOTAL") or not is_push_line(strike):
        return None
    params = model_for(league, market_type, config)
    if params is None or max_points(params, strike) <= 0:
        return None
    spread = market_type == "SPREAD"
    sigma = sigma_for(params, game_total)
    x = threshold(market_type, Decimal(strike))
    mu = solve_mu(x, float(first_side_probability), sigma, params, spread, push=True)
    if mu is None:
        return None
    mass = survival(x - 0.5, mu, sigma, params, spread) - survival(
        x + 0.5, mu, sigma, params, spread
    )
    if not math.isfinite(mass) or not 0 <= mass < 1:
        return None
    return Decimal(str(round(mass, 6)))
