"""Application services: the only place research results become durable records.

See ``docs/PERSISTENCE_AND_API_SPEC.md`` section 5 for the frozen interfaces. The
quantitative layer stays free of storage: it hands a finished scan row to
``record.record_scan``, and an explicit paper decision to ``trading.open_demo_trade``.
"""

from nfr.services.performance import series, summary
from nfr.services.record import (
    RowOutcome,
    ScanSummary,
    expire_silent_opportunities,
    record_row,
    record_scan,
)
from nfr.services.trading import close_demo_trade, open_demo_trade, settle_demo_trade

__all__ = [
    "RowOutcome",
    "ScanSummary",
    "close_demo_trade",
    "expire_silent_opportunities",
    "open_demo_trade",
    "record_row",
    "record_scan",
    "series",
    "settle_demo_trade",
    "summary",
]
