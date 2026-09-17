from decimal import Decimal
from hashlib import sha256

from nfr.domain import Mapping, Market, SettlementReview


def rules_hash(payload):
    return sha256(
        (payload.get("rules_primary", "") + "\n" + payload.get("rules_secondary", "")).encode()
    ).hexdigest()


def parse_market(payload, review, observed_terms_hash=None, observed_provider_rules_hash=None):
    """A reviewed contract proposition is required; titles/ticker substrings never approve semantics."""
    if (
        review["market_ticker"] != payload["ticker"]
        or review["event_ticker"] != payload["event_ticker"]
    ):
        raise ValueError("review ticker mismatch")
    market = Market.model_validate(review["canonical_market"])
    settlement = SettlementReview.model_validate(review.get("settlement_review", {}))
    approved = (
        bool(review.get("approved"))
        and bool(payload.get("rules_primary"))
        and review.get("rules_hash") == rules_hash(payload)
        and settlement.usable
        and settlement.terms_hash == observed_terms_hash
        and settlement.provider_rules_hash == observed_provider_rules_hash
    )
    return market, review["yes_side"], approved


def match(
    external,
    venue,
    event_ticker,
    market_ticker,
    yes_side,
    reviewed,
    contract_rules_hash,
    series_ticker="UNVERIFIED",
    settlement_review=None,
):
    reason = "reviewed exact contract proposition"
    valid = reviewed and external == venue
    if not reviewed:
        reason = "rules/proposition unreviewed or changed"
    elif external != venue:
        reason = "event/market semantics mismatch"
    elif (
        external.event.league != "NFL"
        or external.market_type not in {"MONEY", "SPREAD"}
        or external.period != "FULL_GAME"
        or external.event.period != "FULL_GAME"
        or external.event.rules != "INCLUDING_OVERTIME"
        or external.participant_id is not None
        or yes_side not in {"HOME", "AWAY"}
        or (external.market_type == "MONEY" and external.strike is not None)
        or (
            external.market_type == "SPREAD"
            and (
                external.strike is None
                or not external.strike.is_finite()
                or abs(external.strike) % 1 != Decimal(".5")
            )
        )
    ):
        valid, reason = False, "unsupported universe/proposition"
    settlement = SettlementReview.model_validate(settlement_review or {})
    if not settlement.usable:
        valid, reason = False, "full settlement review unresolved or unsupported"
    return Mapping(
        market=external,
        kalshi_series_ticker=series_ticker,
        kalshi_event_ticker=event_ticker,
        kalshi_market_ticker=market_ticker,
        yes_side=yes_side,
        rules_hash=contract_rules_hash,
        settlement_review=settlement,
        validated=valid,
        reason=reason,
    )
