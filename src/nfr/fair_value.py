import math
from decimal import Decimal

from nfr.domain import FairValue
from nfr.three_way import OUTCOMES as THREE_WAY_OUTCOMES
from nfr.three_way import is_three_way_league, split_side

DEVIG_METHODS = ("proportional", "power", "shin")


def _power(implied):
    """q_i = p_i**k with k solving sum(q_i) = 1 (shrinks longshots more than proportional)."""
    low, high = 0.5, 4.0
    for _ in range(100):
        mid = (low + high) / 2
        if sum(value**mid for value in implied) > 1.0:
            low = mid
        else:
            high = mid
    k = (low + high) / 2
    return [value**k for value in implied]


def _shin(implied):
    """Shin's model: the overround is attributed to informed money, solved for z."""
    total = sum(implied)

    def probabilities(z):
        return [
            (math.sqrt(z * z + 4 * (1 - z) * value * value / total) - z) / (2 * (1 - z))
            for value in implied
        ]

    low, high = 0.0, 0.5
    for _ in range(100):
        mid = (low + high) / 2
        if sum(probabilities(mid)) > 1.0:
            low = mid
        else:
            high = mid
    return probabilities((low + high) / 2)


def devig(implied_by_side, side):
    """``side``'s fair probability under each method in ``DEVIG_METHODS``.

    ``implied_by_side`` maps every outcome of one market (two, or three for a soccer 1X2) to
    its raw implied probability (1 / decimal odds). Power and Shin are the standard n-outcome
    forms, so a three-way market is de-vigged jointly. Without an overround every method
    returns the same proportional value.
    """
    sides = sorted(implied_by_side)
    values = [float(implied_by_side[name]) for name in sides]
    index = sides.index(side)
    total = sum(values)
    result = {"proportional": implied_by_side[side] / sum(implied_by_side.values())}
    if total <= 1.0 or len(values) not in (2, 3):
        result.update(power=result["proportional"], shin=result["proportional"])
        return result
    result["power"] = Decimal(str(_power(values)[index]))
    result["shin"] = Decimal(str(_shin(values)[index]))
    return result


def estimate(quotes, side, now, risk):
    if not quotes:
        raise ValueError("no quotes")
    market = quotes[0].market
    groups, probs, ages = {}, {}, {}
    by_method: dict[str, list[Decimal]] = {method: [] for method in DEVIG_METHODS}
    reason = "fresh two-sided source"
    valid = True
    for q in quotes:
        if (
            q.provider_metadata.get("freshness", {}).get("stale") is True
            or q.provider_metadata.get("available") is False
        ):
            valid, reason = False, "provider reports stale/unavailable"
        if q.provider_freshness_age_seconds is not None and (
            q.provider_freshness_age_seconds < 0
            or q.provider_freshness_age_seconds
            + Decimal(str((now - q.received_timestamp).total_seconds()))
            > risk.reference_max_age_seconds
        ):
            valid, reason = False, "provider freshness exceeds limit"
        if (q.provider_metadata.get("event_observation", {}).get("freshness") or {}).get(
            "stale"
        ) is True:
            valid, reason = False, "event reports stale"
        if q.market != market or q.is_live or q.status != "OPEN":
            valid, reason = False, "invalid/mixed market quotes"
        groups.setdefault(q.source, []).append(q)
    families = {
        source: next((q.source_family for q in pair if q.source_family), source)
        for source, pair in groups.items()
    }
    if len(set(families.values())) != len(families):
        valid, reason = False, "correlated source families"
    # By league, never by which quotes arrived: a soccer moneyline missing its draw quote
    # must fail as incomplete, not be priced as a two-way market.
    three_way = market.market_type == "MONEY" and is_three_way_league(market.event.league)
    if three_way:
        # Soccer 1X2: the three outcomes are de-vigged together; a NO side (NOT_X) is the
        # complement of outcome X under each method (see nfr.three_way).
        sides = set(THREE_WAY_OUTCOMES)
        outcome, negated = split_side(side)
    else:
        sides = {"OVER", "UNDER"} if market.market_type == "TOTAL" else {"HOME", "AWAY"}
        outcome, negated = side, False
    for source, pair in sorted(groups.items()):
        if len(pair) != len(sides) or {q.side for q in pair} != sides:
            valid, reason = False, "missing/duplicate side"
            continue
        if (
            len({q.provider_event_id for q in pair}) != 1
            or len({q.source_timestamp for q in pair}) != 1
        ):
            valid, reason = False, "incoherent source pair"
            continue
        if any(
            (
                q.observed_refresh_timestamp
                if q.freshness_basis == "provider_event_refresh"
                else q.source_timestamp
            )
            is None
            for q in pair
        ):
            valid, reason = False, "missing provider timestamp"
            continue
        age = max(
            Decimal(
                str(
                    (
                        now
                        - (
                            q.observed_refresh_timestamp
                            if q.freshness_basis == "provider_event_refresh"
                            else q.source_timestamp
                        )
                    ).total_seconds()
                )
            )
            for q in pair
        )
        ages[source] = age
        if (
            age < 0
            or age > risk.reference_max_age_seconds
            or any(q.received_timestamp > now or q.processed_timestamp > now for q in pair)
        ):
            valid, reason = False, "stale/future external data"
        implied = {q.side: 1 / q.odds_decimal for q in pair}
        probability = implied[outcome] / sum(implied.values())
        probs[source] = 1 - probability if negated else probability
        for method, value in devig(implied, outcome).items():
            by_method[method].append(1 - value if negated else value)
    p = sum(probs.values()) / len(probs) if probs else Decimal(".5")
    disagreement = max(probs.values()) - min(probs.values()) if probs else Decimal(0)
    if disagreement > risk.max_source_disagreement:
        valid, reason = False, "source disagreement"
    method_probabilities = {
        method: sum(values) / len(values) for method, values in by_method.items() if values
    }
    return FairValue(
        market=market,
        side=side,
        method_probabilities=method_probabilities,
        robust_probability=min(method_probabilities.values()) if method_probabilities else None,
        probability=p,
        uncertainty=max(risk.uncertainty_floor, disagreement / 2),
        source_probabilities=probs,
        source_ages=ages,
        quotes=tuple(quotes),
        valid=valid and bool(probs),
        reason=reason,
    )
