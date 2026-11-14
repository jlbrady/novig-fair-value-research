"""Research memory must refuse conclusions it cannot support, and block silent re-testing."""

import pytest

from nfr.research_memory import Experiment, MemoryError, ResearchMemory


def rejected(id="E001", **overrides):
    entry = Experiment(
        id=id,
        title="Pregame census raw edge after costs",
        hypothesis="Positive raw edge survives fees and allowances.",
        status="rejected",
        scope={"sport": "multi", "venue": "kalshi", "execution_assumption": "taker"},
        evidence_against=["raw edge max 0.00293 against a 0.005 fee floor"],
        artifacts=["data/derived/longer_window_analysis.json"],
        concluded_at="2026-09-18T02:00:00Z",
        next_experiment="Target source moves of at least one Kalshi tick.",
    )
    for key, value in overrides.items():
        setattr(entry, key, value)
    return entry


def test_records_survive_a_restart(tmp_path):
    path = tmp_path / "memory.json"
    memory = ResearchMemory(path)
    memory.record(rejected())
    reloaded = ResearchMemory(path)
    assert [entry.id for entry in reloaded.ordered()] == ["E001"]
    assert reloaded.entries["E001"].status == "rejected"
    assert reloaded.entries["E001"].scope["venue"] == "kalshi"


def test_duplicate_ids_are_refused(tmp_path):
    memory = ResearchMemory(tmp_path / "m.json")
    memory.record(rejected())
    with pytest.raises(MemoryError, match="already recorded"):
        memory.record(rejected(title="A different idea"))


def test_a_conclusion_needs_evidence_a_scope_and_a_time(tmp_path):
    memory = ResearchMemory(tmp_path / "m.json")
    with pytest.raises(MemoryError, match="evidence_against"):
        memory.record(rejected(evidence_against=[]))
    with pytest.raises(MemoryError, match="concluded_at"):
        memory.record(rejected(concluded_at=None))
    with pytest.raises(MemoryError, match="scope is required"):
        memory.record(rejected(scope={}))
    with pytest.raises(MemoryError, match="evidence_for"):
        memory.record(rejected(status="supported", evidence_against=[]))


def test_rejected_configuration_cannot_be_retested_silently(tmp_path):
    memory = ResearchMemory(tmp_path / "m.json")
    memory.record(rejected())
    with pytest.raises(MemoryError, match="needs a justification"):
        memory.record(rejected(id="E002", retests="E001"))
    with pytest.raises(MemoryError, match="unknown experiment"):
        memory.record(rejected(id="E003", retests="E999", justification="fresh data"))

    justified = memory.record(
        rejected(
            id="E004",
            retests="E001",
            justification="new pre-kickoff window with sub-2s source-to-book latency",
            status="planned",
            evidence_against=[],
            concluded_at=None,
        )
    )
    assert justified.justification.startswith("new pre-kickoff window")


def test_superseding_keeps_the_history_readable(tmp_path):
    memory = ResearchMemory(tmp_path / "m.json")
    memory.record(rejected())
    memory.record(
        rejected(
            id="E010",
            status="planned",
            evidence_against=[],
            concluded_at=None,
            notes="wider universe under the same fee model",
        )
    )
    memory.supersede("E001", "E010")
    assert memory.entries["E001"].status == "superseded"
    assert memory.entries["E001"].superseded_by == "E010"
    assert memory.rejected() == []


def test_concluding_a_planned_experiment_sets_its_evidence(tmp_path):
    memory = ResearchMemory(tmp_path / "m.json")
    memory.record(
        Experiment(
            id="E020",
            title="Prospective edge",
            hypothesis="A qualifying edge survives prospectively.",
            status="planned",
            scope={"venue": "kalshi", "execution_assumption": "taker"},
        )
    )
    entry = memory.conclude("E020", "inconclusive", ["no qualifying observation yet"])
    assert entry.status == "inconclusive"
    assert entry.concluded_at is not None
    with pytest.raises(MemoryError, match="unknown experiment"):
        memory.conclude("E404", "rejected", [])


def test_summary_reports_what_was_tested_what_failed_and_what_is_next(tmp_path):
    memory = ResearchMemory(tmp_path / "m.json")
    memory.record(rejected())
    memory.record(
        Experiment(
            id="E030",
            title="Prospective paper record",
            hypothesis="Repeatable edge appears prospectively.",
            status="planned",
            scope={"venue": "kalshi"},
        )
    )
    summary = memory.summary()
    assert summary["experiments"] == 2
    assert summary["by_status"] == {"planned": 1, "rejected": 1}
    assert summary["rejected"][0]["id"] == "E001"
    assert summary["rejected"][0]["why"] == ["raw edge max 0.00293 against a 0.005 fee floor"]
    assert [entry["id"] for entry in summary["open"]] == ["E030"]
    assert "Target source moves of at least one Kalshi tick." in summary["next_experiments"]
