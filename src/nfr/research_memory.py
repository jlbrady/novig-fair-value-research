"""Durable, machine-readable institutional memory.

Prose reports are good for narrative and bad for the question the research loop keeps asking:
*have we already tested this, what happened, and is re-testing it justified?* This registry
is the structured answer, and it enforces the rules that keep it honest:

* a conclusion needs evidence — ``supported`` requires evidence for, ``rejected`` requires
  evidence against, and both require a scope and a conclusion time;
* a scope is mandatory, so no conclusion can drift beyond the population actually tested;
* re-testing a rejected or inconclusive configuration without a stated justification is
  refused, which is what stops expensive dead ends from being repeated by accident;
* superseding is a link, not a deletion, so the history of what was believed stays readable.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DEFAULT_PATH = Path("docs") / "RESEARCH_MEMORY.json"
STATUSES = {
    "planned",
    "running",
    "supported",
    "rejected",
    "inconclusive",
    "superseded",
}
TERMINAL = {"supported", "rejected", "inconclusive"}
SCOPE_KEYS = (
    "sport",
    "market_family",
    "venue",
    "provider",
    "period",
    "execution_assumption",
    "price_regime",
)


class MemoryError(RuntimeError):
    """A record was refused because it would make the memory unreliable."""


def _iso(moment: datetime | None = None) -> str:
    return (moment or datetime.now(tz=UTC)).astimezone(UTC).isoformat().replace("+00:00", "Z")


@dataclass
class Experiment:
    id: str
    title: str
    hypothesis: str
    status: str
    scope: dict[str, str] = field(default_factory=dict)
    evidence_for: list[str] = field(default_factory=list)
    evidence_against: list[str] = field(default_factory=list)
    artifacts: list[str] = field(default_factory=list)
    source: str | None = None
    strategy_id: str | None = None
    strategy_version: str | None = None
    costs: dict[str, str] = field(default_factory=dict)
    attempted_at: str | None = None
    concluded_at: str | None = None
    next_experiment: str | None = None
    superseded_by: str | None = None
    retests: str | None = None
    justification: str | None = None
    notes: str | None = None

    def validate(self) -> None:
        if not self.id or not self.title or not self.hypothesis:
            raise MemoryError("id, title and hypothesis are required")
        if self.status not in STATUSES:
            raise MemoryError(f"status must be one of {sorted(STATUSES)}")
        unknown = set(self.scope) - set(SCOPE_KEYS)
        if unknown:
            raise MemoryError(f"unknown scope keys: {sorted(unknown)}")
        if not self.scope:
            raise MemoryError(
                "a scope is required so a conclusion cannot be generalised beyond its "
                f"population; use any of {list(SCOPE_KEYS)}"
            )
        if self.status in TERMINAL:
            if not self.concluded_at:
                raise MemoryError(f"{self.status} needs concluded_at")
            if self.status == "supported" and not self.evidence_for:
                raise MemoryError("a supported conclusion needs evidence_for")
            if self.status == "rejected" and not self.evidence_against:
                raise MemoryError("a rejected conclusion needs evidence_against")
        if self.status == "superseded" and not self.superseded_by:
            raise MemoryError("superseded needs superseded_by")

    def scope_label(self) -> str:
        return ", ".join(f"{key}={value}" for key, value in sorted(self.scope.items()))


class ResearchMemory:
    """Append-only-by-supersession registry of what has been tested and learned."""

    def __init__(self, path: Path | str = DEFAULT_PATH) -> None:
        self.path = Path(path)
        self.entries: dict[str, Experiment] = {}
        self._load()

    # -- io --------------------------------------------------------------------

    def _load(self) -> None:
        if not self.path.exists():
            return
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        for raw in payload.get("experiments", []):
            entry = Experiment(**raw)
            self.entries[entry.id] = entry

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "generated_at": _iso(),
            "experiments": [asdict(entry) for entry in self.ordered()],
        }
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        os.replace(temporary, self.path)

    def ordered(self) -> list[Experiment]:
        return sorted(self.entries.values(), key=lambda entry: entry.id)

    # -- writing ---------------------------------------------------------------

    def record(self, experiment: Experiment) -> Experiment:
        if experiment.id in self.entries:
            raise MemoryError(f"{experiment.id!r} is already recorded; supersede it instead")
        experiment.validate()
        if experiment.retests:
            self.assert_retestable(experiment.retests, experiment.justification)
        self.entries[experiment.id] = experiment
        self.save()
        return experiment

    def assert_retestable(self, previous_id: str, justification: str | None) -> None:
        """Re-testing a closed configuration requires a stated reason."""

        previous = self.entries.get(previous_id)
        if previous is None:
            raise MemoryError(f"cannot re-test unknown experiment {previous_id!r}")
        if previous.status in {"rejected", "inconclusive"} and not (justification or "").strip():
            raise MemoryError(
                f"{previous_id!r} was {previous.status}; re-testing it needs a justification "
                "(new data, changed market structure, or a materially different method)"
            )

    def supersede(self, old_id: str, new_id: str) -> None:
        if old_id not in self.entries or new_id not in self.entries:
            raise MemoryError("both experiments must exist before superseding")
        self.entries[old_id].status = "superseded"
        self.entries[old_id].superseded_by = new_id
        self.save()

    def conclude(
        self,
        experiment_id: str,
        status: str,
        evidence: Iterable[str],
        *,
        concluded_at: str | None = None,
        next_experiment: str | None = None,
    ) -> Experiment:
        entry = self.entries.get(experiment_id)
        if entry is None:
            raise MemoryError(f"unknown experiment {experiment_id!r}")
        if entry.status in {"supported", "rejected"}:
            raise MemoryError(
                f"{experiment_id!r} is already closed; record a new experiment instead"
            )
        entry.status = status
        entry.concluded_at = concluded_at or _iso()
        if status == "rejected":
            entry.evidence_against = list(evidence)
        else:
            entry.evidence_for = list(evidence)
        entry.next_experiment = next_experiment or entry.next_experiment
        entry.validate()
        self.save()
        return entry

    # -- reading ---------------------------------------------------------------

    def rejected(self) -> list[Experiment]:
        return [entry for entry in self.ordered() if entry.status == "rejected"]

    def open_questions(self) -> list[Experiment]:
        return [
            entry
            for entry in self.ordered()
            if entry.status in {"planned", "running", "inconclusive"}
        ]

    def next_experiments(self) -> list[str]:
        seen: list[str] = []
        for entry in self.ordered():
            if entry.next_experiment and entry.next_experiment not in seen:
                seen.append(entry.next_experiment)
        return seen

    def summary(self) -> dict[str, Any]:
        by_status: dict[str, int] = {}
        for entry in self.ordered():
            by_status[entry.status] = by_status.get(entry.status, 0) + 1
        return {
            "path": str(self.path),
            "experiments": len(self.entries),
            "by_status": by_status,
            "rejected": [
                {
                    "id": entry.id,
                    "title": entry.title,
                    "scope": entry.scope,
                    "why": entry.evidence_against,
                }
                for entry in self.rejected()
            ],
            "open": [
                {"id": entry.id, "title": entry.title, "status": entry.status}
                for entry in self.open_questions()
            ],
            "next_experiments": self.next_experiments(),
        }
