"""Durable research store: SQLAlchemy models, input records and repositories.

See docs/PERSISTENCE_AND_API_SPEC.md for the frozen interface and units.
"""

from nfr.persistence.db import drop_all, engine_for, init_db, session_factory, session_scope
from nfr.persistence.models import (
    Base,
    DemoTradeRow,
    EventRow,
    MarketRow,
    ObservationRow,
    OpportunityRow,
)
from nfr.persistence.records import (
    DemoTradeRecord,
    EventRecord,
    MarketRecord,
    ObservationRecord,
    OpportunityFilters,
    OpportunityRecord,
    TradeFilters,
    TradeSettlement,
)
from nfr.persistence.repositories import (
    EventRepository,
    MarketRepository,
    ObservationRepository,
    OpportunityRepository,
    TradeRepository,
)

__all__ = [
    "Base",
    "DemoTradeRecord",
    "DemoTradeRow",
    "EventRecord",
    "EventRepository",
    "EventRow",
    "MarketRecord",
    "MarketRepository",
    "MarketRow",
    "ObservationRecord",
    "ObservationRepository",
    "ObservationRow",
    "OpportunityFilters",
    "OpportunityRecord",
    "OpportunityRepository",
    "OpportunityRow",
    "TradeFilters",
    "TradeRepository",
    "TradeSettlement",
    "drop_all",
    "engine_for",
    "init_db",
    "session_factory",
    "session_scope",
]
