from decimal import Decimal

from nfr.domain import FairValue


def estimate(quotes, side, now, risk):
    if not quotes:
        raise ValueError("no quotes")
    market = quotes[0].market
    groups, probs, ages = {}, {}, {}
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
    sides = {"OVER", "UNDER"} if market.market_type == "TOTAL" else {"HOME", "AWAY"}
    for source, pair in sorted(groups.items()):
        if len(pair) != 2 or {q.side for q in pair} != sides:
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
        probs[source] = implied[side] / sum(implied.values())
    p = sum(probs.values()) / len(probs) if probs else Decimal(".5")
    disagreement = max(probs.values()) - min(probs.values()) if probs else Decimal(0)
    if disagreement > risk.max_source_disagreement:
        valid, reason = False, "source disagreement"
    return FairValue(
        market=market,
        side=side,
        probability=p,
        uncertainty=max(risk.uncertainty_floor, disagreement / 2),
        source_probabilities=probs,
        source_ages=ages,
        quotes=tuple(quotes),
        valid=valid and bool(probs),
        reason=reason,
    )
