"""Worker-brief generation: prior report paths must reach the worker task. Offline."""

from research.agent_brief import GATES, build_brief, parse_index, select

INDEX_TEXT = """# Agent research index

| Date | Area | Question | Result | Status | Report |
| --- | --- | --- | --- | --- | --- |
| 2026-09-18 | settlement | How often does the venue settle at a fair price? | WTA 4%; team sports none in sample | CURRENT | [settlement/a.md](settlement/a.md) |
| 2026-09-18 | red_team | Can the fee rejection be falsified? | Not falsified | SUPERSEDED | [red_team/b.md](red_team/b.md) |
"""

REPORT = """# A settlement report

## Findings
Something concrete.

## Unresolved Questions

- Whether the provider disagrees on the same game.
- Whether two pages per series biases the sample.

## Conclusion
The venue's payout behaviour is bounded by this sample.
"""


def write(tmp_path, name, text):
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_index_rows_are_parsed_in_order_with_report_paths():
    rows = parse_index(INDEX_TEXT)
    assert [row["area"] for row in rows] == ["settlement", "red_team"]
    assert rows[0]["path"] == "settlement/a.md"
    assert rows[0]["status"] == "CURRENT"


def test_area_and_status_filters_are_independent():
    rows = parse_index(INDEX_TEXT)
    assert [row["area"] for row in select(rows, ["settlement"])] == ["settlement"]
    assert [row["status"] for row in select(rows, [], ["current"])] == ["CURRENT"]
    assert select(rows, ["mapping"]) == []


def test_brief_carries_report_paths_unresolved_questions_and_gates(tmp_path):
    write(tmp_path, "settlement/a.md", REPORT)
    rows = select(parse_index(INDEX_TEXT), ["settlement"])
    brief = build_brief(rows, root=tmp_path, task="red-team the settlement evidence")

    assert "red-team the settlement evidence" in brief
    assert "docs/KALSHI_GUIDING_PROMPT_UPDATED_2.md" in brief
    assert "settlement/a.md" in brief
    assert "Whether the provider disagrees on the same game." in brief
    assert "The venue's payout behaviour is bounded by this sample." in brief
    for gate in GATES:
        assert gate in brief
    # The area not selected must not leak into the brief.
    assert "red_team/b.md" not in brief


def test_brief_reports_a_missing_report_instead_of_failing(tmp_path):
    rows = select(parse_index(INDEX_TEXT), ["settlement"])
    brief = build_brief(rows, root=tmp_path, task="t")
    assert "MISSING FILE" in brief


def test_empty_selection_says_so_and_keeps_the_gates(tmp_path):
    brief = build_brief([], root=tmp_path, task="t", areas=["mapping"])
    assert "No indexed prior report matches" in brief
    assert GATES[0] in brief
