You are taking over an existing Codex work session from GPT-5.6 Sol.

Do not restart the project, redesign the architecture, or repeat completed investigation merely because you are a different model.

Your first task is to reconstruct the exact current state of the work from the repository.

Before making changes:

1. Read the governing project prompt/specification in full, especially:

   * the current-state section,
   * current goal,
   * current work cycle,
   * blockers,
   * evidence requirements,
   * autonomous progress protocol,
   * and Begin Work instructions.

2. Inspect the repository state:

   * `git status`
   * recent commits/history
   * current diff and uncommitted changes
   * relevant status/progress/research documents
   * TODOs and current-cycle notes
   * recent raw data/captures/results where relevant
   * tests and existing implementation related to the current task.

3. Determine:

   * what GPT-5.6 Sol already completed,
   * what evidence was established,
   * what hypotheses were rejected or remain unresolved,
   * what task was actively in progress,
   * and the highest-value next action.

Treat existing validated work as authoritative unless you find concrete contradictory evidence.

Do not redo completed API discovery, research, captures, tests, or implementation simply to familiarize yourself with the project.

Do not weaken existing safety, cost, evidence, settlement, freshness, mapping, or live-trading gates.

Do not modify:

* my Codex model/provider configuration,
* global Codex configuration,
* AGENTS.md solely for DeepSeek optimization,
* GPT-5.6 Sol configuration,
* credentials or account configuration,

unless the project's actual task independently requires it.

After reconstructing state, briefly state:

* **Where the project currently stands**
* **What was last being worked on**
* **What remains uncertain**
* **Next highest-value action**

Then immediately execute that next action.

Continue autonomously under the project's existing Autonomous Progress Protocol. Completing one checklist item or bounded experiment is not a reason to stop. Reassess and continue to the next highest-information, lowest-cost task until either:

1. a genuine hard blocker requires human action and no other materially useful work remains, or
2. significant meaningful progress has been achieved as defined by the governing project prompt.

Prefer repository evidence, tests, existing captures, authoritative documentation, and bounded empirical experiments over assumptions.

Preserve the existing project direction established by GPT-5.6 Sol unless evidence justifies changing it.
