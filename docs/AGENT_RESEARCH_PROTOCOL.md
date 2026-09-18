# Agent research and handoff protocol

Adopted 2026-09-18 from the user-supplied "Persistent Subagent Knowledge and Handoff
Protocol" and the multi-agent mission brief. Subordinate to
`docs/KALSHI_GUIDING_PROMPT_UPDATED_2.md`: if anything here conflicts with the governing
prompt (gates, budgets, safety rules), the governing prompt wins.

Purpose: subagent work must leave reusable project knowledge behind. A finding that exists
only inside an ephemeral worker conversation is a finding the project does not have.

## 1. Durable artifacts

Every worker task that produces materially useful information writes one concise report to a
repository-controlled path:

```text
docs/agent_research/
├── INDEX.md
├── economics/
├── freshness/
├── mapping/
├── replay/
├── red_team/
└── settlement/
```

File naming: `docs/agent_research/<area>/<YYYY-MM-DD>_<slug>.md`. Do not create files for
trivial tasks or findings with no future value.

## 2. Required report format

```text
# Title

## Metadata
Worker role:
Date:
Repository commit / git SHA:
Branch:
Task:
Status:
Relevant project phase:

## Question Investigated
## Evidence Inspected
## Findings              (VERIFIED FACT / EMPIRICAL OBSERVATION / INFERENCE / HYPOTHESIS / UNKNOWN)
## Important Negative Findings
## Assumptions
## Unresolved Questions
## Risks / Failure Modes
## Recommended Next Action
## Reusable Artifacts
## Conclusion
## Reuse Status          (CURRENT / PARTIALLY_SUPERSEDED / SUPERSEDED / INVALIDATED)
```

## 3. Evidence over narrative

Prefer `VERIFIED: capture/raw/… contained refreshedAt=… and was received at …` over
`Owls seemed stale`. Keep raw input + script + configuration + result + interpretation so a
future worker can reproduce the number. Record the git commit when a result depends on code
state and the capture timestamp when it depends on an API observation.

## 4. Briefing a worker: prior reports are included automatically

Before spawning any worker, generate the whole task text:

```bash
.venv/bin/python research/agent_brief.py --area <area> --task "<one-line task>" \
    --emit task --report-path docs/agent_research/<area>/<YYYY-MM-DD>_<slug>.md \
    --budget "<requests/time>" --question "<bounded question>" \
    --out docs/agent_research/briefs/<YYYY-MM-DD>_<slug>.md
```

`--out` writes the same text to a durable path and names that path at the top of the message, so a
worker whose spawn payload arrives empty or truncated - observed on 2026-09-18, when a red-team
worker received an empty `NEW_TASK` and recovered from the archived copy - can still read the
authoritative brief. Paste the command's output verbatim as the worker's task message; do not
retype or paraphrase the report paths. Because the task is generated from
`docs/agent_research/INDEX.md` and the reports it points at, it always carries:

Implementation workers (a worker whose task is to write code) additionally need an explicit
write scope, because the default worker rule is read-only:

```bash
... --write-scope "research/slate_runner.py, tests/test_slate_runner.py"
```

The generated task then permits edits only inside that list, still forbids commits and git
mutations, and requires the worker's durable report as its only other output. The parent
commits the result after review. Do not grant a write scope wider than the files the task
actually needs.

- the governing prompt path and the gate list the worker must not weaken;
- the relevant prior report paths, each with its recorded question, result and reuse status;
- the unresolved questions those reports left behind;
- the worker's required durable report path, required report sections and evidence labels.

If a task text was assembled by hand for any reason, prove it carries the paths before spawning:

```bash
.venv/bin/python research/agent_brief.py --area <area> --check /tmp/worker_task.md
```

`--check` exits non-zero and lists every missing index path. A worker that never sees the prior
report paths will rediscover old information, and a paraphrased brief is how that happens.

## 5. Worker constraints (mandatory in every task text)

Workers share one filesystem with the parent, so the brief must state the constraints
explicitly:

- default is **read-only**: no edits to existing files, no commits, no `git` mutations;
- a worker may write **only** its own new report path, and only that path;
- external requests only when the task says so, inside a stated request/time budget;
- never place orders, change subscriptions, purchase data, or touch credentials;
- report evidence, interpretation, inference and recommendation as separate categories.

Historical failure to record: in Cycle 9 two workers exceeded a read-only brief and wrote and
committed code (`b7c047e`). The claims survived review, so the work was integrated, but the
process was wrong. Keep ownership disjoint and integrate deliberately.

## 6. Parent integration

A worker report is provenance, not project truth. After a worker finishes the parent must:

1. review the evidence rather than the conclusion;
2. resolve contradictions with a discriminating test, never by vote;
3. update canonical documents when justified (`EXPERIMENT_LOG.md`, `DECISION_LOG.md`,
   `ASSUMPTIONS.md`, cycle reports, governing-prompt state sections);
4. add or update the row in `docs/agent_research/INDEX.md`;
5. mark superseded or invalidated reports instead of deleting them.

## 7. Contradictions and reuse status

If new evidence contradicts a durable report, write a new report recording: existing
conclusion, new evidence, reason for disagreement, which evidence is stronger, and the
experiment that would resolve it. Then set statuses to `CURRENT`,
`PARTIALLY_SUPERSEDED`, `SUPERSEDED` or `INVALIDATED`. Preserve provenance; do not silently
overwrite an older conclusion.

## 8. Bootstrap rule for any new worker or model

Start from `docs/agent_research/INDEX.md` and the report paths in the generated brief, then
ask: what is already known, what evidence supports it, what remains unresolved, and what new
information would justify reopening the conclusion. Repeat prior work only for intentional
independent replication, changed data, changed rules, materially changed implementation, weak
prior evidence, or a specific red-team challenge — and label it `INDEPENDENT REPLICATION`.

## 9. Model independence

The durable record must be readable by any model or human and must not depend on hidden
conversation state. The repository carries the project's memory; agents are replaceable.

## 10. Shared-worktree hazards (learned 2026-09-18)

Sibling agents share one filesystem and commit anything they find in the working tree. Two
consequences, both observed:

- Do not leave placeholder text in a tracked file while a long run finishes. A concurrent commit
  captured the board-census report with `PLACEHOLDER_RESULTS` markers in it before the run
  completed; the fill-in commit had to follow. Write placeholders to untracked scratch paths, or
  write tracked prose only when the numbers exist.
- Treat a file you are editing as shared. Re-read it before committing, stage explicit paths
  rather than `-A`, and re-check that your own edits survived after another agent's commit
  (one concurrent commit picked up an uncommitted edit of the parent's, which is fine, but the
  parent cannot then rewrite history as if it were the sole author).
