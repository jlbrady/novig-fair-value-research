"""The single handoff from a finished quantitative scan to the durable store.

Call site: ``research/board_census.py::run``. The census writer is where a scan concludes
"market X, price Y, fair Z, edge Q" (``research.board_census.dislocation_rows``) for every
matched contract side. The quantitative functions stay storage-free and independently
testable; this module takes their finished rows and hands them to
``nfr.services.record.record_scan``, returning a JSON-safe summary for the run artifact.

The row contract is flat and frozen in ``docs/PERSISTENCE_AND_API_SPEC.md`` section 4a. This
module deliberately adds no arithmetic, no threshold and no SQL: a mapping or a gate change
here would be a defect, not an integration.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

DEFAULT_MODEL_ID = "kalshi-fair-value"


def _dump(summary: Any) -> dict[str, Any]:
    if hasattr(summary, "model_dump"):
        return summary.model_dump(mode="json")
    if isinstance(summary, Mapping):
        return dict(summary)
    return {"summary": str(summary)}


def persist_scan_rows(
    rows: Iterable[Mapping[str, Any]],
    *,
    environment: str = "live",
    model_id: str = DEFAULT_MODEL_ID,
    model_version: str | None = None,
    database_url: str | None = None,
    session: Any = None,
    skip_unchanged: bool = False,
) -> dict[str, Any]:
    """Record finished scan rows through the service layer and return a JSON-safe summary.

    ``session`` wins when supplied (caller owns the transaction); otherwise ``database_url``
    selects a store, and otherwise the configured ``DATABASE_URL`` default is used. The
    service layer owns identity, upsert and append-only semantics — this function never
    touches a repository or a session directly.
    """

    from nfr.services.record import record_scan

    materialized = [dict(row) for row in rows]

    def run(scoped: Any = None) -> dict[str, Any]:
        return _dump(
            record_scan(
                materialized,
                session=scoped,
                model_id=model_id,
                model_version=model_version,
                environment=environment,
                skip_unchanged=skip_unchanged,
            )
        )

    if session is not None:
        return run(session)
    if database_url:
        from nfr.persistence.db import session_scope

        with session_scope(database_url) as scoped:
            return run(scoped)
    return run()
