"""The prospective paper ledger: the system's most trusted performance dataset.

Rules this module enforces, because they are easy to break accidentally and expensive to
break silently:

* a decision is persisted **before** its outcome is known, with everything needed to
  reconstruct why it was made;
* only ``prospective`` decisions may enter. Replayed, backtested and synthetic results are
  kept elsewhere on purpose, so they can never be promoted into prospective evidence;
* a rejected observation is still evidence: it is recorded with its reason;
* no fill is inferred. A maker fill must carry explicit evidence, otherwise it stays
  unfilled or is recorded as ``uncertain``;
* repeated observations of the same proposition/strategy/window cannot open a second
  position (``decision_key`` is unique);
* settlement cannot precede the decision.

Storage is an append-only JSONL ledger under ``data/prospective/`` rather than the frozen
research store, so protecting the prospective record needs no schema change and the two
ledgers cannot be confused.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

PROVENANCE = "prospective"
QUALIFICATIONS = {"qualified", "rejected"}
EXECUTIONS = {"taker", "maker", "unspecified"}
FILL_STATUSES = {"filled", "partial", "unfilled", "uncertain"}

REQUIRED_DECISION_FIELDS = (
    "decided_at",
    "decision_key",
    "market_id",
    "selection",
    "strategy_id",
    "strategy_version",
    "fair_probability",
    "executable_price",
    "modeled_fee_per_contract",
    "latency_allowance",
    "uncertainty_allowance",
    "expected_value_per_contract",
    "decision",
    "reason",
    "assumed_execution",
    "quantity",
)


class LedgerError(RuntimeError):
    """A record was refused because it would corrupt the prospective record."""


def _now() -> datetime:
    return datetime.now(tz=UTC)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _parse(value: Any, label: str) -> datetime:
    if isinstance(value, datetime):
        moment = value
    else:
        try:
            moment = datetime.fromisoformat(str(value))  # 3.11+ accepts a trailing Z
        except (TypeError, ValueError) as error:
            raise LedgerError(f"{label} is not an ISO-8601 timestamp: {value!r}") from error
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _decimal(value: Any, label: str) -> Decimal:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as error:
        raise LedgerError(f"{label} is not a decimal: {value!r}") from error
    if not number.is_finite():
        raise LedgerError(f"{label} is not finite: {value!r}")
    return number


@dataclass
class Position:
    decision: dict[str, Any]
    filled_quantity: Decimal = Decimal(0)
    fees_paid: Decimal = Decimal(0)
    settlement: dict[str, Any] | None = None
    fill_status: str = "unfilled"
    uncertainty: list[str] = field(default_factory=list)

    @property
    def realized_net_pnl(self) -> Decimal | None:
        if self.settlement is None or self.filled_quantity <= 0:
            return None
        return _decimal(self.settlement["realized_net_pnl"], "realized_net_pnl")


class ProspectiveLedger:
    """Append-only prospective decisions, fills and settlements."""

    def __init__(self, root: Path | str = Path("data/prospective"), clock=_now) -> None:
        self.root = Path(root)
        self.clock = clock
        self.decisions_path = self.root / "decisions.jsonl"
        self.fills_path = self.root / "fills.jsonl"
        self.settlements_path = self.root / "settlements.jsonl"

    # -- io --------------------------------------------------------------------

    def _append(self, path: Path, record: Mapping[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(dict(record), sort_keys=True, separators=(",", ":"))
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    @staticmethod
    def _read(path: Path) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        records = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                records.append(json.loads(line))
        return records

    def decisions(self) -> list[dict[str, Any]]:
        return self._read(self.decisions_path)

    def fills(self) -> list[dict[str, Any]]:
        return self._read(self.fills_path)

    def settlements(self) -> list[dict[str, Any]]:
        return self._read(self.settlements_path)

    # -- writing ---------------------------------------------------------------

    def record_decision(self, **record: Any) -> dict[str, Any]:
        """Persist a decision before its outcome exists. Idempotent per key."""

        missing = [name for name in REQUIRED_DECISION_FIELDS if record.get(name) is None]
        if missing:
            raise LedgerError(f"decision is missing required fields: {', '.join(missing)}")
        provenance = record.get("provenance", PROVENANCE)
        if provenance != PROVENANCE:
            raise LedgerError(
                f"this ledger only accepts {PROVENANCE!r} decisions; {provenance!r} belongs "
                "in the replay or synthetic ledger"
            )
        decision = str(record["decision"])
        if decision not in QUALIFICATIONS:
            raise LedgerError(f"decision must be one of {sorted(QUALIFICATIONS)}")
        execution = str(record["assumed_execution"])
        if execution not in EXECUTIONS:
            raise LedgerError(f"assumed_execution must be one of {sorted(EXECUTIONS)}")
        key = str(record["decision_key"])
        if any(row["decision_key"] == key for row in self.decisions()):
            raise LedgerError(f"decision_key {key!r} already recorded")
        decided_at = _parse(record["decided_at"], "decided_at")
        if decided_at > self.clock():
            raise LedgerError(
                "decided_at is in the future; a prospective decision cannot "
                "use information that did not exist yet"
            )
        quantity = _decimal(record["quantity"], "quantity")
        if quantity < 0:
            raise LedgerError("quantity must not be negative")
        edge = _decimal(record["expected_value_per_contract"], "expected_value_per_contract")
        if decision == "qualified" and (quantity <= 0 or edge <= 0):
            raise LedgerError(
                "a qualified decision needs positive quantity and positive expected value"
            )
        payload = {name: record[name] for name in REQUIRED_DECISION_FIELDS}
        payload.update({k: v for k, v in record.items() if k not in REQUIRED_DECISION_FIELDS})
        payload["provenance"] = PROVENANCE
        payload["decided_at"] = _iso(decided_at)
        payload["quantity"] = str(quantity)
        payload["expected_value_per_contract"] = str(edge)
        payload["recorded_at"] = _iso(self.clock())
        self._append(self.decisions_path, payload)
        return payload

    def record_fill(self, **record: Any) -> dict[str, Any]:
        """Record an execution attempt. Fills are never inferred from price alone."""

        decision = self._require_decision(record.get("decision_key"))
        status = str(record.get("status", ""))
        if status not in FILL_STATUSES:
            raise LedgerError(f"status must be one of {sorted(FILL_STATUSES)}")
        if decision["decision"] != "qualified":
            raise LedgerError("a rejected decision cannot be filled")
        if (
            status == "filled"
            and decision["assumed_execution"] == "maker"
            and not record.get("evidence")
        ):
            raise LedgerError(
                "a maker fill needs explicit evidence; a touched price is not a fill. "
                "Record it as 'uncertain' instead"
            )
        quantity = _decimal(record.get("quantity", 0), "quantity")
        requested = _decimal(decision["quantity"], "quantity")
        already = self.filled_quantity(str(record["decision_key"]))
        if quantity < 0 or already + quantity > requested:
            raise LedgerError("fill quantity exceeds the decision's authorised size")
        filled_at = _parse(record.get("filled_at", self.clock()), "filled_at")
        if filled_at < _parse(decision["decided_at"], "decided_at"):
            raise LedgerError("filled_at precedes the decision")
        payload = dict(record)
        payload["status"] = status
        payload["quantity"] = str(quantity)
        payload["filled_at"] = _iso(filled_at)
        payload["recorded_at"] = _iso(self.clock())
        self._append(self.fills_path, payload)
        return payload

    def settle(self, **record: Any) -> dict[str, Any]:
        """Settle a filled position and compute realized P/L after modelled costs."""

        key = str(record.get("decision_key"))
        decision = self._require_decision(key)
        if any(row["decision_key"] == key for row in self.settlements()):
            raise LedgerError(f"{key!r} is already settled")
        quantity = self.filled_quantity(key)
        if quantity <= 0:
            raise LedgerError("nothing was filled, so there is nothing to settle")
        settled_at = _parse(record.get("settled_at", self.clock()), "settled_at")
        if settled_at < _parse(decision["decided_at"], "decided_at"):
            raise LedgerError("settled_at precedes the decision")
        settlement_price = _decimal(record["settlement_price"], "settlement_price")
        entry_price = _decimal(record.get("entry_price", decision["executable_price"]), "price")
        fee = _decimal(record.get("fee_per_contract", decision["modeled_fee_per_contract"]), "fee")
        stake = quantity * entry_price
        fees = quantity * fee
        payout = quantity * settlement_price
        realized = payout - stake - fees
        payload = {
            "decision_key": key,
            "settled_at": _iso(settled_at),
            "settlement_price": str(settlement_price),
            "filled_quantity": str(quantity),
            "entry_price": str(entry_price),
            "fee_per_contract": str(fee),
            "stake": str(stake),
            "fees": str(fees),
            "payout": str(payout),
            "realized_net_pnl": str(realized),
            "recorded_at": _iso(self.clock()),
        }
        if record.get("note"):
            payload["note"] = record["note"]
        self._append(self.settlements_path, payload)
        return payload

    # -- reading ---------------------------------------------------------------

    def _require_decision(self, key: Any) -> dict[str, Any]:
        for row in self.decisions():
            if row["decision_key"] == key:
                return row
        raise LedgerError(f"no decision recorded for {key!r}")

    def filled_quantity(self, key: str) -> Decimal:
        total = Decimal(0)
        for row in self.fills():
            if row["decision_key"] == key and row["status"] in {"filled", "partial"}:
                total += _decimal(row["quantity"], "quantity")
        return total

    def positions(self) -> list[Position]:
        settlements = {row["decision_key"]: row for row in self.settlements()}
        positions = []
        for decision in self.decisions():
            key = decision["decision_key"]
            fills = [row for row in self.fills() if row["decision_key"] == key]
            status = fills[-1]["status"] if fills else "unfilled"
            position = Position(
                decision=decision,
                filled_quantity=self.filled_quantity(key),
                settlement=settlements.get(key),
                fill_status=status,
                uncertainty=[row["note"] for row in fills if row.get("note")],
            )
            if position.filled_quantity > 0:
                position.fees_paid = position.filled_quantity * _decimal(
                    decision["modeled_fee_per_contract"], "fee"
                )
            positions.append(position)
        return positions

    def open_positions(self) -> list[Position]:
        return [
            position
            for position in self.positions()
            if position.settlement is None and position.filled_quantity > 0
        ]

    def rejections(self) -> list[dict[str, Any]]:
        return [row for row in self.decisions() if row["decision"] == "rejected"]

    def performance(self) -> dict[str, Any]:
        """Realized P/L, per strategy version, plus the drawdown of the realized curve."""

        settled = sorted(
            ((row, self._require_decision(row["decision_key"])) for row in self.settlements()),
            key=lambda pair: pair[0]["settled_at"],
        )
        cumulative = Decimal(0)
        peak = Decimal(0)
        drawdown = Decimal(0)
        by_version: dict[str, Decimal] = {}
        curve = []
        for settlement, decision in settled:
            realized = _decimal(settlement["realized_net_pnl"], "realized_net_pnl")
            cumulative += realized
            peak = max(peak, cumulative)
            drawdown = max(drawdown, peak - cumulative)
            version = f"{decision['strategy_id']}@{decision['strategy_version']}"
            by_version[version] = by_version.get(version, Decimal(0)) + realized
            curve.append({"settled_at": settlement["settled_at"], "cumulative": str(cumulative)})
        settled_keys = {row["decision_key"] for row in self.settlements()}
        open_keys = {position.decision["decision_key"] for position in self.open_positions()}
        return {
            "provenance": PROVENANCE,
            "decisions": len(self.decisions()),
            "rejected": len(self.rejections()),
            "settled": len(settled_keys),
            "open": len(open_keys),
            "unfilled": sum(1 for row in self.fills() if row["status"] == "unfilled"),
            "uncertain_fills": sum(1 for row in self.fills() if row["status"] == "uncertain"),
            "realized_net_pnl": str(cumulative),
            "realized_by_strategy_version": {k: str(v) for k, v in sorted(by_version.items())},
            "max_drawdown": str(drawdown),
            "curve": curve,
        }


def summarise(ledger: ProspectiveLedger, limit: int = 10) -> dict[str, Any]:
    """Compact view for operators: recent decisions and any uncertainty."""

    decisions: Iterable[dict[str, Any]] = ledger.decisions()
    recent = list(decisions)[-limit:]
    return {
        "performance": ledger.performance(),
        "recent_decisions": [
            {
                "decision_key": row["decision_key"],
                "decided_at": row["decided_at"],
                "decision": row["decision"],
                "reason": row["reason"],
                "expected_value_per_contract": row["expected_value_per_contract"],
                "assumed_execution": row["assumed_execution"],
            }
            for row in recent
        ],
    }
