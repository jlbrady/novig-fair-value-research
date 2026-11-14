"""Bridge from scored observations into the prospective ledger.

This is the only sanctioned way a decision reaches the prospective record. Two protections
matter more than the mapping itself:

* **Anti-contamination.** Only observations that arrive *after* prospective recording began
  may be considered. A historical capture or a replay therefore cannot be relabelled as
  prospective evidence, no matter how it is fed in.
* **Fail closed.** Missing executable price, missing fee evidence, an invalid external
  reference or a non-positive net edge produce a recorded *rejection*, never a trade. The
  feed never assumes execution because a price existed.

Unscored and rejected observations are recorded, not dropped: a rejection is evidence, and
the dashboard has to be able to explain why nothing qualified.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from nfr.prospective import LedgerError, ProspectiveLedger

QUALIFYING_DECISIONS = {"TRADE_CANDIDATE"}
DEFAULT_STRATEGY_ID = "nfr-pipeline"


def _moment(value: Any) -> datetime:
    if isinstance(value, datetime):
        moment = value
    else:
        moment = datetime.fromisoformat(str(value))  # 3.11+ accepts a trailing Z
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _decimal(value: Any) -> Decimal | None:
    if value in (None, "", "UNSCORED"):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


@dataclass
class FeedResult:
    recorded: bool
    decision_key: str
    decision: str
    reason: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "recorded": self.recorded,
            "decision_key": self.decision_key,
            "decision": self.decision,
            "reason": self.reason,
        }


class ProspectiveFeed:
    """Turns scored rows into prospective decisions, or explains why it will not."""

    def __init__(
        self,
        ledger: ProspectiveLedger,
        prospective_since: datetime | str,
        strategy_id: str = DEFAULT_STRATEGY_ID,
    ) -> None:
        self.ledger = ledger
        self.prospective_since = _moment(prospective_since)
        self.strategy_id = strategy_id

    def consider(self, row: Mapping[str, Any], window: str | None = None) -> FeedResult:
        observed_at = _moment(row["timestamp"])
        key = self.decision_key(row, window)
        if observed_at < self.prospective_since:
            return FeedResult(
                recorded=False,
                decision_key=key,
                decision="not_recorded",
                reason=(
                    "observation precedes prospective recording; it belongs to the replay/"
                    "backtest ledger, not the prospective one"
                ),
            )

        record, refusal = self._map(row, observed_at, key)
        if refusal is not None:
            return FeedResult(recorded=False, decision_key=key, decision="rejected", reason=refusal)
        try:
            self.ledger.record_decision(**record)
        except LedgerError as error:
            return FeedResult(
                recorded=False,
                decision_key=key,
                decision=record["decision"],
                reason=f"not recorded: {error}",
            )
        return FeedResult(
            recorded=True,
            decision_key=key,
            decision=record["decision"],
            reason=record["reason"],
        )

    # -- mapping ---------------------------------------------------------------

    def decision_key(self, row: Mapping[str, Any], window: str | None) -> str:
        """Identity of proposition + strategy version + window, so repeats cannot duplicate."""

        stamp = _moment(row["timestamp"])
        bucket = window or stamp.strftime("%Y-%m-%dT%H")
        market = row.get("kalshi_market_ticker") or "unknown-market"
        side = row.get("kalshi_contract_side") or "unknown-side"
        version = row.get("strategy_version") or "unversioned"
        return f"{market}|{side}|{self.strategy_id}@{version}|{bucket}"

    def _map(
        self, row: Mapping[str, Any], observed_at: datetime, key: str
    ) -> tuple[dict[str, Any], str | None]:
        fair = row.get("fair_value") or {}
        probability = _decimal(fair.get("probability"))
        valid_reference = bool(fair.get("valid")) and probability is not None
        executable_price = _decimal(row.get("best_ask"))
        fee = _decimal(row.get("fee_per_contract"))
        net_edge = _decimal(row.get("estimated_net_edge"))
        quantity = _decimal(row.get("evaluated_contracts")) or Decimal(0)
        reasons = list(row.get("research_reasons") or row.get("reasons") or [])

        if not valid_reference:
            decision, reason = (
                "rejected",
                (f"external reference not usable: {fair.get('reason') or 'invalid reference'}"),
            )
        elif executable_price is None:
            decision, reason = "rejected", "no executable Kalshi price was recorded"
        elif fee is None:
            decision, reason = (
                "rejected",
                ("fee evidence unavailable; failing closed rather than assuming a cost"),
            )
        elif net_edge is None:
            decision, reason = "rejected", "net edge could not be computed"
        elif row.get("decision") not in QUALIFYING_DECISIONS:
            decision, reason = "rejected", "; ".join(reasons) or str(row.get("decision"))
        elif net_edge <= 0 or quantity <= 0:
            decision, reason = (
                "rejected",
                (
                    f"net edge {net_edge} with size {quantity} does not clear the requirement "
                    f"{row.get('required_threshold')}"
                ),
            )
        else:
            decision, reason = "qualified", "cleared fee, allowances and required threshold"

        uncertainty = _decimal(row.get("model_risk_allowance")) or _decimal(fair.get("uncertainty"))
        record: dict[str, Any] = {
            "decided_at": observed_at.isoformat(),
            "decision_key": key,
            "market_id": str(row.get("kalshi_market_ticker") or "unknown-market"),
            "selection": str(row.get("kalshi_contract_side") or "unknown-side").upper(),
            "strategy_id": self.strategy_id,
            "strategy_version": str(row.get("strategy_version") or "unversioned"),
            "fair_probability": str(probability if probability is not None else 0),
            "executable_price": str(executable_price if executable_price is not None else 0),
            "modeled_fee_per_contract": str(fee if fee is not None else 0),
            "latency_allowance": str(_decimal(row.get("latency_allowance")) or 0),
            "uncertainty_allowance": str(uncertainty if uncertainty is not None else 0),
            "expected_value_per_contract": str(net_edge if net_edge is not None else 0),
            "decision": decision,
            "reason": reason,
            "assumed_execution": "taker",
            "quantity": str(quantity if decision == "qualified" else 0),
            "source_observation_ids": [
                value for value in (row.get("decision_id"), row.get("canonical_event_id")) if value
            ],
            "edge_basis": row.get("edge_basis"),
            "book_state": row.get("book_state"),
            "liquidity": dict(row.get("liquidity_metrics") or {}),
            "fair_value_method": fair.get("method"),
            "required_threshold": row.get("required_threshold"),
        }
        return record, None
