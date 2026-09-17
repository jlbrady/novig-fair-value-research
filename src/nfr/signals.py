from decimal import Decimal
from hashlib import sha256

from nfr.domain import BookState, SettlementReview
from nfr.kalshi import fee_per_contract
from nfr.settlement import payout_bounds
from nfr.storage import dumps

D = Decimal


def evaluate(fair, mapping, book, side, ticks, now, risk, strategy):
    reasons = []
    contract_side = "yes" if side == mapping.yes_side else "no"
    if (
        not mapping.validated
        or mapping.market != fair.market
        or mapping.kalshi_market_ticker != book.market_id
        or strategy.mapping_version != mapping.version
    ):
        reasons.append("UNVALIDATED_MAPPING")

    def freshness_timestamp(q):
        return (
            q.observed_refresh_timestamp
            if q.freshness_basis == "provider_event_refresh"
            else q.source_timestamp
        )

    reference_stale = any(
        freshness_timestamp(q) is None
        or (
            q.provider_freshness_age_seconds is not None
            and q.provider_freshness_age_seconds
            + D(str((now - q.received_timestamp).total_seconds()))
            > risk.reference_max_age_seconds
        )
        or (q.source_timestamp is not None and q.source_timestamp > q.received_timestamp)
        or freshness_timestamp(q) > q.received_timestamp
        or q.received_timestamp > q.processed_timestamp
        or q.processed_timestamp > now
        or D(str((now - freshness_timestamp(q)).total_seconds())) > risk.reference_max_age_seconds
        for q in fair.quotes
    )
    if reference_stale:
        reasons.append("STALE_OR_INVALID_REFERENCE_TIMING")
    if not fair.valid or fair.side != side:
        reasons.append("INVALID_REFERENCE:" + fair.reason)
    if book.state != BookState.READY:
        reasons.append("BOOK_" + book.state)
    if (
        book.last_received is None
        or (now - book.last_received).total_seconds() < 0
        or D(str((now - book.last_received).total_seconds())) > risk.book_max_age_seconds
    ):
        reasons.append("STALE_BOOK")
    if (
        book.market_status != "active"
        or book.event_status != "OPEN_PREGAME"
        or now >= fair.market.event.scheduled_start
    ):
        reasons.append("NOT_OPEN_PREGAME")
    fee_recent = (
        strategy.fee_reviewed_on is not None
        and 0 <= (now.date() - strategy.fee_reviewed_on).days <= 30
    )
    if (
        not strategy.fee_verified
        or not fee_recent
        or strategy.fee_series_ticker == "UNVERIFIED"
        or strategy.fee_series_ticker != mapping.kalshi_series_ticker
        or strategy.fee_event_ticker != mapping.kalshi_event_ticker
    ):
        reasons.append("UNVERIFIED_FEE")
    bid, ask, size = book.prices(contract_side)
    fee = fee_per_contract(ask, risk.min_contracts, strategy) if ask is not None else None
    if fee is None:
        reasons.append("UNKNOWN_FEE_MODEL")
    if ask is None or size < risk.min_contracts:
        reasons.append("INSUFFICIENT_LIQUIDITY")
    if ask is not None and (ask not in ticks or (bid is not None and bid >= ask)):
        reasons.append("ILLEGAL_TICK_OR_CROSSED_BOOK")
    liquidity = book.liquidity_metrics(contract_side, ticks)
    participation_capacity = size * risk.max_displayed_participation
    if ask is not None and participation_capacity < risk.min_contracts:
        reasons.append("DISPLAYED_PARTICIPATION_LIMIT")
    if (
        liquidity.get("near_touch_contracts") is not None
        and liquidity["near_touch_contracts"] * risk.max_displayed_participation
        < risk.min_contracts
    ):
        reasons.append("NEAR_TOUCH_DEPTH_LIMIT")
    if (
        liquidity.get("spread_ticks") is not None
        and liquidity["spread_ticks"] > risk.max_spread_ticks
    ):
        reasons.append("SPREAD_TOO_WIDE")
    settlement = SettlementReview.model_validate(mapping.settlement_review)
    bounds = payout_bounds(fair.probability, settlement)
    if bounds is None:
        reasons.append("UNRESOLVED_SETTLEMENT")
    conditional_binary_edge = fair.probability - ask if ask is not None else None
    raw_edge = bounds[0] - ask if bounds is not None and ask is not None else None
    total_allowance = (
        fair.uncertainty
        + (fee or D(0))
        + strategy.latency_allowance
        + strategy.adverse_selection_allowance
        + strategy.model_risk_allowance
    )
    net_edge = raw_edge - total_allowance if raw_edge is not None and fee is not None else None
    if net_edge is None or net_edge <= strategy.required_net_edge:
        reasons.append("EDGE_BELOW_THRESHOLD")
    conditional_allowance = total_allowance
    conditional_net = (
        conditional_binary_edge - conditional_allowance
        if conditional_binary_edge is not None and fee is not None
        else None
    )
    record = {
        "timestamp": now,
        "canonical_event_id": fair.market.event.canonical_event_id,
        "canonical_market": fair.market,
        "side": side,
        "kalshi_event_ticker": mapping.kalshi_event_ticker,
        "kalshi_market_ticker": mapping.kalshi_market_ticker,
        "kalshi_contract_side": contract_side,
        "best_bid": bid,
        "best_ask": ask,
        "available_contracts": size,
        "liquidity_metrics": liquidity,
        "displayed_participation_capacity_contracts": participation_capacity,
        "trailing_volume_status": "UNMEASURED",
        "fee_per_contract": fee,
        "conditional_binary_edge": conditional_binary_edge,
        "conditional_estimated_net_edge": conditional_net,
        "conditional_settlement_assumption": "normal binary resolution; exceptional payouts not priced",
        "expected_payout_bounds": bounds,
        "edge_basis": "conservative_expected_payout_lower_bound" if bounds else "UNSCORED",
        "evaluated_contracts": risk.min_contracts,
        "raw_edge": raw_edge,
        "estimated_net_edge": net_edge,
        "required_threshold": strategy.required_net_edge,
        "latency_allowance": strategy.latency_allowance,
        "adverse_selection_allowance": strategy.adverse_selection_allowance,
        "model_risk_allowance": strategy.model_risk_allowance,
        "fair_value": fair,
        "mapping": mapping,
        "book_state": book.state,
        "book_levels": book.records,
        "book_received_timestamp": book.last_received,
        "market_status": book.market_status,
        "event_status": book.event_status,
        "risk_config": risk,
        "strategy_config": strategy,
        "ticks": sorted(ticks),
        "strategy_version": strategy.version,
        "mapping_version": mapping.version,
        "decision": "NO_TRADE" if reasons else "TRADE_CANDIDATE",
        "reasons": reasons or ["EDGE_EXCEEDS_COSTS_AND_ASSUMPTIONS"],
    }
    research_reasons = list(reasons)
    if strategy.research_normal_settlement and mapping.semantics_validated:
        research_reasons = [
            r
            for r in reasons
            if r not in {"UNVALIDATED_MAPPING", "UNRESOLVED_SETTLEMENT", "EDGE_BELOW_THRESHOLD"}
        ]
        if conditional_net is None or conditional_net <= strategy.required_net_edge:
            research_reasons.append("CONDITIONAL_EDGE_BELOW_THRESHOLD")
        record["research_decision"] = (
            "NO_RESEARCH_CANDIDATE" if research_reasons else "CONDITIONAL_RESEARCH_CANDIDATE"
        )
        record["research_reasons"] = research_reasons
    else:
        record["research_decision"] = "NOT_ENABLED"
    record["decision_id"] = sha256(dumps(record).encode()).hexdigest()
    return record
