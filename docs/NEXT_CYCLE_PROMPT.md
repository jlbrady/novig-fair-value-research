# Next-cycle prompt — Cycle 11: does any other market family clear the allowance stack?

Subordinate to `docs/KALSHI_GUIDING_PROMPT_UPDATED_2.md` and its Autonomous Progress
Protocol. If anything here conflicts with the governing prompt, the governing prompt wins.
Do not repeat completed discovery and do not weaken any mapping, settlement, fee, freshness,
liquidity, sequence, cost or live-trading gate.

## Cycle 10 outcome (read first; it supersedes the Cycle 9 and Cycle 10 questions)

Cycle 10 executed both remaining escapes and rejected both, on economics rather than data
quality. Detail and evidence: `docs/CYCLE10_REPORT.md`,
`docs/evidence/kalshi_maker_fees_evidence.md`, `data/derived/settlement_calibration.json`,
`data/derived/maker_arithmetic.json`, `data/derived/passive_fill_measurement.json`.

* **Outcome calibration cannot revise the allowance stack here.** 12 matched contract sides
  carry a valid pregame reference and none has settled. Resolving a systematic error of 0.02
  needs about 2,401 settled sides (0.01: 9,604; 0.005: 38,416) at the recorded confidence.
* **Maker fees are documented, not free.** `fees = round up(M x 0.0175 x C x P x (1-P))` with
  `M` defaulting to 0, per the primary fee schedule effective 2026-07-07; all mapped sports
  series report `quadratic_with_maker_fees`.
* **Passive entry fills and clears the fee and still fails.** For the recovered 1.729-cent NFL
  dislocation, a resting NO buy at 0.50 nets +1.29 cents per contract at the conservative
  maker fee (+1.73 at zero fee); 1,323 pregame prints (323,404 contracts) would have filled
  it, with zero aggressive NO buyers competing. The 0.045 allowance stack still leaves
  −3.21 to −2.77 cents and must fall 61.6–71.3% to break even.
* **The binding constraint is the allowance stack.** Fees, fills, mapping, freshness and
  sequence integrity are no longer the limiter on this universe.

## The cycle

### Q1 (zero external cost, mandatory first) — structural family screen

**Executed 2026-09-18.** Result: 5,000 open markets across 49 series screened; no family is
structurally advantaged, and the wide ones are the illiquid ones. See
`data/derived/family_screen.json` and Q1b below. Do not repeat the screen; extend it only if a
new market population (a different close window, or a newly listed family) appears.

Over saved discovery and capture artifacts only, build `research/family_screen.py` and
`data/derived/family_screen.json` covering every series already observed. For each: tick
structure and price step, `fee_type`/`fee_multiplier`, maker-fee applicability, two-sidedness,
displayed depth, open interest/volume, time-to-start coverage, and whether an exact sharp
source counterpart was ever matched. Rank by the *executable* dislocation each family could
plausibly host against the recorded requirement (about 0.049 maker / 0.063 taker per $1
payout). State plainly which families cannot qualify on structure alone (for example a
one-cent tick grid with a five-cent requirement) and which are untested for want of a
matched source or a captured book.

### Q2 (bounded external, only if Q1 identifies a structural path) — one candidate test

**Not triggered.** Q1 and its provider-coverage follow-up found no family that is both wide
enough and matched to a sharp source, so there is no candidate worth a capture under the
current budgets. Reopen only if a wide family gains a matched sharp source.

At most one bounded capture using the existing recorder, with its enforced budgets unchanged
(≤30 Owls requests, ≤40 Kalshi REST GETs, one WebSocket connection, ≤15,000 decision rows,
≤20 minutes). Choose the candidate from Q1's ranking, never from positional convenience. The
run must produce at least one measured executable dislocation at or above the requirement,
or state that it produced none. A no-finding window is a result, not a failure to be
retried with a bigger budget.

### Q3 (cheap, bounded) — remaining evidence gaps

* Extract per-series Maker and Taker multipliers from the retained fee schedule table
  (`data/reference/kalshi_fee_schedule.pdf`) with a careful two-column parse, cross-checked
  against public `GET /series/{ticker}` metadata. This decides whether the maker fee for a
  mapped series is `M = 0` or the series multiplier.
* Make one bounded attempt at authoritative exceptional-settlement bounds. If blocked, keep
  the disposition UNRESOLVED and invent nothing.
* Re-run `research/outcome_calibration.py` if any matched contract has settled; report Brier
  and log loss with the explicit power statement.

### Q1b (executed) — provider coverage for the wide families

`research/provider_market_coverage.py` polled NFL, MLB, NBA, NHL, EPL and ATP once each. The
provider publishes full-game, first-half and first-quarter game markets plus alternate lines,
but **no player-prop family** and **no second-half or later-quarter market**. Result: NFL
receiving/rushing/passing-yard and anytime-touchdown series are closed until a different sharp
source is licensed; 2H/2Q series are closed at this provider by construction; the matched
period families are the tight ones. NBA, NHL and EPL returned zero events in that poll, so
their coverage is unmeasured rather than established - re-poll once those leagues are in
season before drawing a conclusion about them.

### Q4 — documentation and regression

Tests for new analysis, full suite, lint/format clean, updated experiment log, decision log,
assumptions, governing-prompt state and a cycle report with §33's sections plus the
protocol's end-of-run sections.

## Success, rejection and inconclusive criteria

* **Success:** Q1 produces a reproducible ranking with a numbers-based verdict, and either a
  qualifying family is identified and tested, or the negative answer is documented as the
  project's conclusion at this venue and access level.
* **Rejection (a successful outcome):** no observed family can host a dislocation above the
  requirement at acceptable cost; record it and stop spending quota on observation.
* **Inconclusive:** a family is structurally plausible but no matched source or captured book
  exists to test it; state exactly what single piece of missing evidence would decide it.
* **Failure:** weakening a gate, scoring a sub-tick or stale-reference edge as a candidate,
  converting fill evidence into a fill-probability model, fabricating a settlement bound, or
  exceeding a stated budget.

## Do not

* Do not repeat completed discovery, endpoint verification, fee derivation or the Cycle 9/10
  captures.
* Do not relax the 120s reference or 60s book policies; propose changes in the decision log
  with evidence instead.
* Do not shrink the allowance stack because nothing passes it, and do not treat a handful of
  settled outcomes as calibration.
* Do not treat consecutive observations as independent samples, prints as fills, or displayed
  ladder size as executable size.
* Do not place orders, change subscriptions, buy data or services, deploy infrastructure,
  build a sports-prediction model, or enable any autonomous trading loop.

## Stop conditions and handoff

Continue autonomously under the governing prompt's protocol until a genuine hard blocker
requiring user action (credentials, spending, legal/account acceptance, or a subjective
product decision) or significant meaningful progress stops the run. Report Completed, Tests,
Findings, Current Hypotheses, Problems/Uncertainties, Decisions, Next Highest-Value Step,
User Action Required and Cost/Resource Usage, then Why I Stopped, Autonomous Cycles
Completed, Remaining Uncertainties and Recommended Resume Point.

---

# Cycle 12 prompt — unattended slate runner and review surface

Subordinate to `docs/KALSHI_GUIDING_PROMPT_UPDATED_2.md`. Read
`docs/AUTONOMOUS_SLATE_OPERATION.md` first: it is the operating guidance this cycle must
implement, including the cadence tiers, budget arithmetic, escalation ladder, quiet-down
rule and dashboard minimum. Read `docs/AGENT_RESEARCH_PROTOCOL.md` before spawning any
worker.

## Objective

Turn the existing bounded recorder into an unattended, budget-guarded **slate runner** that
watches the right markets at the right cadence, escalates only when evidence justifies it,
runs the settlement pass, and publishes a read-only dashboard — then run one real slate
window under it and report what the population shows.

Non-negotiable framing: the runner is a monitor and evidence accumulator. The measured state
is a best raw edge of +1.47 cents across 226 scored sides against a 5.5–6.5 cent requirement,
and no forward information from the sharp reference. Nothing in this cycle may be described
as producing opportunities.

## Workstreams

### W1 — Slate runner (primary)

Deliverable: `research/slate_runner.py` plus tests.

Required behaviour:

1. Daily discovery pass: Kalshi events for the tracked series and one Owls board per league,
   matched by deterministic aliases and exact start date/minute, then revalidated against
   milestones, rules hash, terms provenance and the live fee regime.
2. Tiered polling exactly as `docs/AUTONOMOUS_SLATE_OPERATION.md` §3, with the cadence table
   recorded in each run artifact.
3. One WebSocket subscription per window covering every selected ticker; sequence validation
   per sid; re-snapshot after reconnect; exchange-wide lifecycle frames filtered to selected
   markets before scoring.
4. Trigger-based scoring plus a heartbeat snapshot; observation cap and heartbeat interval
   configurable and recorded.
5. Hard budget guard: monthly Owls ceiling, per-window request ceilings, wall-clock ceiling;
   refuse to start rather than exceed; record ceilings and actuals.
6. Escalation ladder §6 with a dry-run mode that logs what it would do without changing
   cadence.
7. Settlement pass per §7, writing `data/derived/matched_market_results.json` and invoking
   `research/outcome_calibration.py`.
8. Quiet-down rule §8, recorded in the artifact when triggered.
9. Per-run artifact per §11 (git SHA, budgets, windows, selection reasons, frame counts,
   replay mismatches, escalations).

Acceptance criteria: deterministic given the same inputs; every existing gate untouched; no
order-capable code path; tests cover budget refusal, cadence selection by time-to-start,
lifecycle filtering, reconnect invalidation, escalation thresholds in dry-run, quiet-down
trigger, and window-boundary recording; full suite and lint green.

### W2 — Review surface (secondary, parallel)

Deliverable: `research/dashboard.py` that regenerates a static page plus `latest.json` from
persisted artifacts, and tests for its pure transforms.

Acceptance criteria: reads only `data/derived/*` and `data/raw/*`; makes no network calls and
imports no HTTP client; renders every panel in §9 with an explicit "no data yet" state;
never renders credentials, tokens, balances or account identifiers; deterministic output for
the same inputs; runs in under a second on current artifacts.

### W3 — Independent operations review (verification)

Deliverable: a durable report under `docs/agent_research/code_review/` in the protocol format.

Mandate: adversarially review W1 for (a) any path that could exceed a stated budget or the
12 requests/second aggregate ceiling, (b) any path that could score a stale-price or
sub-tick edge, (c) reconnect/gap handling that could leave a book tradeable while
unsynchronized, (d) duplicate or overlapping windows that double-count evidence, (e) any
accidental order-capable surface, (f) time-source or timezone errors in the cadence and
window logic. Report findings with file:line, severity, and a minimal resolving test.

## Worker briefs

Every worker task must be emitted through the brief generator so prior report paths are
attached by construction, and the emitted text is what gets spawned:

```bash
.venv/bin/python research/agent_brief.py --emit task --area experiments \
  --task "implement the unattended slate runner" \
  --question "Implement research/slate_runner.py per docs/AUTONOMOUS_SLATE_OPERATION.md sections 2-8 and 11, with tests: tiered cadence, budget refusal, lifecycle filtering, reconnect invalidation, escalation dry-run, quiet-down, window recording." \
  --budget "zero external requests in tests; one bounded live dry-run window afterwards" \
  --write-scope "research/slate_runner.py, tests/test_slate_runner.py" \
  --report-path docs/agent_research/experiments/2026-09-18_slate_runner.md

.venv/bin/python research/agent_brief.py --emit task --area experiments \
  --task "build the read-only review dashboard" \
  --question "Implement research/dashboard.py per docs/AUTONOMOUS_SLATE_OPERATION.md section 9: static HTML plus latest.json from persisted artifacts only, all five panels, explicit no-data states, no network and no secrets, with tests for the pure transforms." \
  --budget "zero external requests" \
  --write-scope "research/dashboard.py, tests/test_dashboard.py" \
  --report-path docs/agent_research/experiments/2026-09-18_dashboard.md

.venv/bin/python research/agent_brief.py --emit task --area red_team \
  --task "operational review of the slate runner" \
  --question "Review research/slate_runner.py against docs/AUTONOMOUS_SLATE_OPERATION.md: budget and aggregate-rate overruns, stale or sub-tick scoring, unsynchronized book paths, duplicate windows, order-capable surfaces, and cadence timezone errors. Report file:line, severity and resolving tests." \
  --budget "zero external requests" \
  --report-path docs/agent_research/red_team/2026-09-18_slate_runner_review.md
```

## One live window

After W1 passes review, run exactly one bounded slate window (default: the next MLB or EPL
slate, ≤ 4 hours, ≤ 1,500 Owls requests, one WebSocket, dry-run escalation disabled) and
publish the run artifact plus the dashboard. Report matched sides, scored sides, best raw
edge per family, escalation events, budget actuals, and any data-quality incident.

This window has one specific evidential job: the population negative is measured almost
entirely outside the pre-kickoff regime (110 rows, 10 sides, 2.14 side-hours inside six
hours of start), and 1 of 226 scored sides ever cleared its own fee. The window must
therefore report, for the near-kickoff population it observes: scored sides inside six
hours, side-hours accumulated, how many sides clear their own fee, how many clear fee +
0.005, and how many clear fee + 0.045 — with the same per-family breakdown the census uses,
so the result is directly comparable to `data/derived/board_census.json`.

## Success, rejection and inconclusive criteria

- **Success:** the runner completes a real slate window unattended within budget, artifacts
  and dashboard reproduce deterministically, and every recorded decision replays
  byte-for-byte.
- **Rejection:** the runner cannot enforce a budget or a gate without manual intervention,
  or the window cannot be completed read-only.
- **Inconclusive:** no matched side appears in the window (record it and let the quiet-down
  rule apply).
- **Failure:** exceeding a ceiling, scoring a stale/sub-tick edge, opening a socket for an
  unvalidated mapping, or adding any order-capable code.

## Do not

Repeat completed discovery, endpoint verification, fee derivation or captures; relax the
120s/60s policies; shrink the allowance stack; convert fills into fill probabilities; treat
escaped thresholds as candidates; add order, cancellation, subscription-change or paid-feed
capability; deploy to the cloud; or run 24/7 flat cadence.

## Stop conditions and reporting

Same protocol as Cycle 11, plus the quiet-down rule as an explicit outcome: if three
consecutive slate windows produce no side above 2 cents raw edge and no data-quality
incident, record the quiet-down, drop to the >3 h tier, and report that as the cycle result
rather than extending observation.
