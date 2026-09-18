"""Worker-brief generation: prior report paths must reach the worker task. Offline."""

from research.agent_brief import (
    GATES,
    REPORT_SECTIONS,
    build_brief,
    build_task,
    main,
    parse_index,
    select,
    verify_task_text,
)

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


def test_emitted_task_carries_every_relevant_report_path_and_skeleton(tmp_path):
    write(tmp_path, "settlement/a.md", REPORT)
    rows = select(parse_index(INDEX_TEXT), ["settlement"])
    task = build_task(
        rows,
        root=tmp_path,
        task="bound the settlement tail",
        areas=["settlement"],
        report_path="docs/agent_research/settlement/2026-09-18_tail.md",
        budget="2 public GETs, 10 minutes",
        question="Does the provider disagree on the same game?",
    )

    # The point of task mode: every relevant prior report path is present by construction.
    assert verify_task_text(task, rows, root=tmp_path) == []
    # A worker that never sees the path will rediscover the work, so the path must be literal.
    assert str(tmp_path / "settlement/a.md") in task
    assert "red_team/b.md" not in task
    assert "docs/agent_research/settlement/2026-09-18_tail.md" in task
    assert "2 public GETs, 10 minutes" in task
    assert "Does the provider disagree on the same game?" in task
    for section in REPORT_SECTIONS:
        assert section in task
    for gate in GATES:
        assert gate in task


def test_task_default_report_path_is_derived_from_area_and_task(tmp_path):
    task = build_task([], root=tmp_path, task="Red team the fee bound!", areas=["red_team"])
    expected = str(tmp_path / "red_team" / "<YYYY-MM-DD>_red_team_the_fee_bound.md")
    assert expected in task


def test_verify_task_text_flags_a_paraphrased_brief(tmp_path):
    rows = select(parse_index(INDEX_TEXT), ["settlement"])
    paraphrased = (
        "# Worker task\n\nRead the settlement report already in the repository, "
        "then bound the tail.\n"
    )
    missing = verify_task_text(paraphrased, rows, root=tmp_path)
    assert missing == [str(tmp_path / "settlement/a.md")]


def test_worker_task_builder_covers_the_real_index(tmp_path):
    """The live index is the source of truth: a task for any area lists its reports."""
    from pathlib import Path

    from research.agent_brief import ROOT, load_rows

    rows = load_rows()
    if not rows:
        return
    by_area = {}
    for row in rows:
        by_area.setdefault(row["area"], []).append(row)
    for area, area_rows in by_area.items():
        task = build_task(area_rows, root=Path(ROOT), task=f"any {area} task", areas=[area])
        assert verify_task_text(task, area_rows, root=Path(ROOT)) == []


def test_out_archives_the_task_and_names_the_authoritative_copy(tmp_path):
    """A spawn payload can arrive empty (observed 2026-09-18); the archived copy recovers it."""
    write(tmp_path, "settlement/a.md", REPORT)
    index = write(tmp_path, "INDEX.md", INDEX_TEXT)
    out = tmp_path / "briefs" / "2026-09-18_task.md"

    code = main(
        [
            "--index",
            str(index),
            "--root",
            str(tmp_path),
            "--area",
            "settlement",
            "--task",
            "red-team the settlement evidence",
            "--emit",
            "task",
            "--out",
            str(out),
        ]
    )

    assert code == 0
    text = out.read_text()
    assert f"Authoritative copy of this task: `{out}`" in text
    rows = select(parse_index(INDEX_TEXT), ["settlement"])
    assert verify_task_text(text, rows, root=tmp_path) == []


def test_write_scope_replaces_the_read_only_rule_for_implementation_workers(tmp_path):
    write(tmp_path, "settlement/a.md", REPORT)
    write(tmp_path, "INDEX.md", INDEX_TEXT)
    task = build_task(
        parse_index(INDEX_TEXT),
        root=tmp_path,
        task="implement the slate runner",
        areas=["settlement"],
        write_scope="research/slate_runner.py, tests/test_slate_runner.py",
    )
    assert "Write scope: you may create or edit only these paths" in task
    assert "research/slate_runner.py, tests/test_slate_runner.py" in task
    assert "Read-only by default" not in task


def test_default_worker_rule_stays_read_only():
    from pathlib import Path

    task = build_task(
        parse_index(INDEX_TEXT),
        root=Path("docs/agent_research"),
        task="review only",
        areas=["settlement"],
    )
    assert "Read-only by default" in task
