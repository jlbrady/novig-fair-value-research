"""Default API scoping: existing endpoints keep returning exactly what they did (Kalshi rows,
no best-venue strategy) unless a caller asks for a ``venue`` or ``strategy_id`` explicitly.

While the store holds no non-Kalshi market (venues disabled), every listing keeps its original
query unchanged, including its cost: the venue clause is added only once a venue row exists.
"""

from __future__ import annotations

from sqlalchemy import and_, func, select

from nfr.persistence.models import DemoTradeRow, MarketRow

DEFAULT_VENUE = "kalshi"
VENUES = ("kalshi", "novig", "prophetx", "all")
# Strategies hidden from default trade, performance and CLV views (opt in by strategy_id).
OPT_IN_STRATEGIES = ("ssd-paper-ev-best",)
# Research paper strategies (nfr.paper_research; owner 2026-12-07). Eight filters of the same
# best-venue candidates, so they would multiply every game in any view: hidden from every view,
# whatever the venue, unless a caller names one by strategy_id. The trade closing-line report
# shows them in their own section (by_research_strategy).
RESEARCH_STRATEGY_IDS = (
    "ssd-paper-lead",
    "ssd-paper-persist",
    "ssd-paper-steam",
    "ssd-paper-fresh",
    "ssd-paper-late",
    "ssd-paper-early",
    "ssd-paper-mid",
    "ssd-paper-major",
    "ssd-paper-no-longshot",
    "ssd-paper-pct",
    "ssd-paper-within6h",
)


def other_venues_present(session) -> bool:
    return (
        session.scalar(select(MarketRow.market_id).where(MarketRow.venue != DEFAULT_VENUE).limit(1))
        is not None
    )


def market_venue_clause(session, venue: str | None):
    """A ``MarketRow.venue`` filter, or None when it would not change the result."""

    venue = (venue or DEFAULT_VENUE).lower()
    if venue == "all":
        return None
    if venue == DEFAULT_VENUE and not other_venues_present(session):
        return None
    return MarketRow.venue == venue


def trade_strategy_clause(
    strategy_id: str | None, venue: str | None = None, *, valid_only: bool = True
):
    """Default views hide the opt-in strategies. An explicit non-Kalshi venue includes them:
    Novig and ProphetX are traded only by the best-venue strategy, and ``all`` asks for
    everything (the website's "All books").

    Every view shows valid trades only (owner, 2026-12-08: "remove the invalid bets"): a trade
    with an ``entry_audit`` flag (nfr.services.trade_integrity) stays in the database, flag and
    all, but counts nowhere; ``valid_only=False`` selects the same scope with flagged trades
    (the closing-line report's excluded rows)."""

    if strategy_id:
        scope = DemoTradeRow.strategy_id == strategy_id
    elif venue and venue.lower() != DEFAULT_VENUE:
        scope = DemoTradeRow.strategy_id.not_in(RESEARCH_STRATEGY_IDS)
    else:
        scope = DemoTradeRow.strategy_id.not_in(OPT_IN_STRATEGIES + RESEARCH_STRATEGY_IDS)
    return and_(scope, DemoTradeRow.entry_audit.is_(None)) if valid_only else scope


def trade_venue_clause(venue: str | None):
    if not venue or venue == "all":
        return None
    return func.coalesce(DemoTradeRow.venue, DEFAULT_VENUE) == venue.lower()
