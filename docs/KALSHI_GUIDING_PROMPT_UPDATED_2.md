# Kalshi Guiding Prompt and Current Goal

## Adoption and current evidence — 2026-09-17

This is the current governing prompt, superseding both PROJECT_PROMPT.md and KALSHI_GUIDING_PROMPT.md. The Autonomous Progress Protocol below applies. The retained earlier state/checklist must be read alongside the newer evidence here; do not repeat completed cycles.

Preserve the user's existing direction: multisport normal-settlement conditional research, explicit exceptional-payout assumptions, separate unconditional execution approval, The Odds API incorporation stopped, and demo integration/trades deferred until a later authorized phase. Current profiles cover NFL/MLB/NBA/NHL/NCAAF/EPL/UCL/ATP/WTA; observed exact matches cover NFL/MLB/EPL/WTA. No market is trade-approved.

MULTISPORT_RESEARCH_REPORT.md records five matched contracts, five snapshots, 92 real deltas, zero sequence errors and 850 exact decision-input replays. The server shares sequences across a multi-market subscription and sequenced control messages: use one orderbook subscription containing all selected tickers with subscription-level routing, rather than the inherited per-market subscription instruction below. MLB's observed fee multiplier was 0.5; other selected series were 1. All conditional net edges were negative and event refresh ages failed the provisional 120-second research policy. Account precision and event-refresh semantics remain unverified.

The subsequent offline analysis capability deduplicates decision IDs, groups consecutive economic states, counts candidate episodes and measures receipt-time forward bid/reference diagnostics without future backfill. The saved sample reduces to 43 consecutive states across ten contract sides; these remain correlated, not independent trials. No candidate episodes or valid reference markouts exist. See OBSERVATION_ANALYSIS_REPORT.md. Tests now pass: 98.

Recorder status (2026-09-17 evening, LONGER_WINDOW_OBSERVATION_REPORT.md): the quota-budgeted recorder is implemented, repaired and exercised on four windows. Kalshi `market_lifecycle_v2` was shown to be an exchange-wide stream (2,337 unrelated frames in 54 seconds) that previously exhausted the observation budget; scoring now triggers only on frames naming a selected market/event. Candidate selection ranks dated mappings by observed provider event-refresh age before revalidation. Two freshness-first windows produced the project's first valid reference marks (1,005 of 1,566 rows, then 1,324 of 2,926), event-refresh advances (46–63s observed intervals bounded by poll cadence), two MLB source price changes, and the first positive conditional raw edges (+0.00232 NFL YES, +0.0018 MLB YES) — all far below 0.01–0.02/contract fees, so conditional net edges stayed −0.048 to −0.072 and no candidate episode exists. The only reference movement in the 23:11 window was a ±0.00232 Pinnacle move that produced no Kalshi top-of-book change, while a matched MLB market repriced 69 times by one cent. Raw-frame ladder replay and full-input decision replay matched 100% in both windows. The public Owls reference does not document the per-event `refreshedAt` field used as the research freshness basis; that gate remains provisional and unchanged.

Next bounded work cycle: keep observing matched pregame events with freshness-first selection and enforced budgets, now targeting source fair-value moves of at least one Kalshi tick so post-move Kalshi response and discrepancy persistence become measurable; extend the summary to report edge-bucket versus subsequent bid movement. In parallel, close the settlement/account-precision and provider-refresh-semantics gaps that still block unconditional scoring. Do not weaken the 120s reference or 60s book gates, do not convert sub-tick raw edges into candidates, and do not repeat completed discovery or paid reads.

Unattended operation (2026-09-18, `docs/AUTONOMOUS_SLATE_OPERATION.md`): any scheduled or
unattended run must follow that guidance — slate-following windows, tiered cadence keyed to
time-to-start, a hard monthly request ceiling with per-window limits, WebSocket-first books
with exchange-wide lifecycle frames filtered to selected markets, the escalation ladder, the
settlement pass, the quiet-down rule after three unproductive windows, and the read-only
dashboard contract (artifacts only, no network, no credentials or balances). The runner is a
monitor and evidence accumulator, never a candidate factory: three independent measurements
have rejected the taker framing on this universe (best raw edge +1.47 cents across 226 scored
matched sides against a 5.5–6.5 cent requirement; a 1.729-cent recovered move below the
1.750-cent taker fee alone; no forward information from the sharp reference). Flat 24/7
polling is prohibited as it would exceed the provider allowance without adding evidence.

Cross-repository convergence (2026-09-18, permanent success criterion): the backend must
progressively converge with the independently running SillySportsDash frontend into one
working product while the quantitative research loop continues in parallel. This repository
is authoritative for quantitative semantics and for the frontend-facing contract: events,
markets, observations, fair probability, market implied probability,
`probability_edge = fair_probability − market_implied_probability`, expected return (net of
fees, rounding and allowances per $1 payout), opportunity lifecycle, demo/paper trades,
settlement, P&L, performance metrics and API enums. The frontend consumes these; it does not
redefine them. Maintain `api/openapi.json` generated from the live FastAPI app (never
hand-maintained), `docs/API_CONTRACT.md` for human-readable semantics and units,
`docs/INTEGRATION_STATUS.md` for the rolling convergence state, and a deterministic
integration dataset covering active/historical/multi-observation opportunities and
open/won/lost/push demo trades with performance summary and series. Frontend requests found
in its `docs/API_CONTRACT_REQUESTS.md` are product requirements to be classified ACCEPT /
CLIENT-DERIVED / REPLACE / DEFER — never automatic schema changes. Do not contort the domain
model for UI convenience, and do not stop the research loop merely because the frontend is
not ready.

---

Updated 2026-09-17 after migration and the first live integration audit.

## Governing specification

This file supersedes `docs/PROJECT_PROMPT.md` as the guiding execution prompt. It retains the original research specification below and adds current facts, corrected venue semantics and the next bounded work cycle. If an inherited instruction conflicts with this current-state section, this section governs. Historical memos under `docs/archive/novig/` are provenance, not current API, fee, liquidity or execution guidance.

Read this file in full before continuing. Supporting context: `docs/SOURCE_RESEARCH.md`, `docs/RESEARCH_BET_CATEGORIES.md`, `docs/RESEARCH_DATA_SOURCES.md`, `docs/API_VERIFICATION.md`, `docs/ARCHITECTURE.md` and `docs/LIVE_INTEGRATION_AUDIT.md`. Verify changing technical/economic facts against current official sources. Preserve user changes and completed work.

## Durable project goal

Determine whether sharp external prices can identify repeatable, executable positive expected profit on Kalshi after settlement compatibility, taker fees and rounding, freshness, latency, uncertainty, liquidity, adverse selection and exposure constraints. Build evidence that can reject the hypothesis as readily as support it. The first milestone is a reliable, replayable read-only research pipeline; it is not live trading.

## Immediate goal and completion criteria

Establish whether at least one exact NFL pregame half-point main-spread proposition can support a defensible Owls/Pinnacle-to-Kalshi comparison. Resolve exceptional settlement economics before approving candidate signals. Produce a reproducible audit of exact event/line overlap, complete rules, fee parameters/account precision and bounded synchronized book/source capture. If compatibility cannot be established, record a concrete rejection and keep the market excluded; do not force a match or fabricate payout probabilities.

A completed protocol handshake, normalized quote or synthetic candidate does not satisfy this goal. Unresolved settlement, fee, timestamp or sequence state must produce NO_TRADE or an explicitly unscored diagnostic observation.

## Autonomous Progress Protocol

Operate autonomously toward the durable project goal. Do not stop merely because the current checklist, experiment or work cycle has been completed.

The default operating loop is:

```text
inspect current state
        ↓
identify the largest remaining uncertainty
        ↓
choose the highest-information, lowest-cost next action
        ↓
execute it
        ↓
validate and test the result
        ↓
update evidence, experiments and decisions
        ↓
reassess the largest remaining uncertainty
        ↓
continue
```

Repeat this loop without requesting user input until either a genuine hard blocker requiring human intervention is reached or significant, meaningful progress has been achieved as defined below.

### Default authority

Within the constraints of this document, independently make and execute ordinary technical and research decisions that are:

- within the existing project scope;
- reversible;
- local to the repository or existing development environment;
- zero-cost or within resources already approved by the user;
- read-only with respect to trading venues unless explicitly authorized otherwise;
- consistent with the project's security, evidence, validation and risk requirements.

Without asking permission, this includes:

- reading and modifying repository code and documentation;
- adding, fixing and improving tests;
- debugging and targeted refactoring that directly supports the research goal;
- inspecting existing raw, normalized and derived data;
- running bounded analyses, deterministic replays and local experiments;
- running existing authenticated read-only API calls within established access, rate limits and explicit request budgets;
- performing narrowly scoped current-documentation verification when changing technical or economic facts matter;
- creating fixtures, mocks, parsers, probes and diagnostics;
- choosing the next bounded experiment;
- rejecting or abandoning a line of investigation when evidence shows it is incompatible, low-value or falsified;
- moving immediately to the next highest-value uncertainty after completing a task or work cycle.

Do not ask the user to choose between reasonable technical alternatives when one can be selected using the governing principles, existing evidence and reversible implementation. Make the best evidence-based choice, record material decisions in the decision log, and continue.

### Do not treat a partial blocker as a stopping condition

When one path is blocked, first determine whether useful progress can continue elsewhere.

Examples:

```text
credential missing
→ finish interfaces, typed models, fixtures, mocks, tests, replay logic,
  documentation or another independent experiment

provider data stale or unavailable
→ investigate timestamp semantics, existing captures, mapping, settlement,
  fees, replay infrastructure or another bounded challenger market

no exact market overlap in one sample
→ record the negative result and test the next justified bounded sample,
  event, line or staged challenger market

API or documentation ambiguity
→ inspect authoritative docs, existing responses, tests and conservative
  fail-closed behavior before escalating

one hypothesis falsified
→ preserve the negative result and move to the next highest-value hypothesis
```

A blocker is not a reason to stop unless it blocks **all materially useful next steps** toward the current goal or the remaining unblocked work would be trivial busywork rather than meaningful uncertainty reduction.

### Hard blockers requiring human intervention

Stop and request user action only when meaningful forward progress requires something that cannot legitimately, safely or practically be performed without the user, such as:

- supplying, creating, approving, rotating or changing credentials that are not already available;
- completing KYC, CAPTCHA, MFA, identity verification, geolocation verification or another human-only authentication step;
- accepting legal agreements, account terms or disclosures;
- changing account settings that require the account holder;
- authorizing a paid subscription, purchase or material new expense;
- authorizing an unusually expensive model or research run outside the existing resource policy;
- authorizing real-money order placement, cancellation, live trading or materially increased capital exposure;
- making an irreversible or materially destructive external change;
- resolving a genuinely subjective project objective that cannot be inferred from the governing specification or existing decisions.

Before declaring a hard blocker, explicitly check whether another unblocked task can materially reduce uncertainty or advance the current milestone. Complete all useful independent work that can reasonably be performed before handing control back.

When a hard blocker remains, report it in this form:

```text
HARD BLOCKER

What is blocked:
Why human action is strictly required:
What was completed before stopping:
Exact user action required:
What work resumes immediately afterward:
```

Do not label ordinary uncertainty, an inconvenient API, a negative result, missing overlap in one sample, or the end of a checklist as a hard blocker.

### Significant meaningful-progress stop condition

Stopping is also permitted when a substantial research or engineering milestone has been reached and another iteration would constitute a materially new phase rather than a continuation of the present investigation.

Significant, meaningful progress requires at least one of the following:

- a major previously unresolved uncertainty has been resolved;
- a central hypothesis has gained or lost substantial evidentiary support;
- a new end-to-end research capability has been implemented and validated;
- a material API, data, settlement, fee, timestamp or market-semantics assumption has been verified or falsified;
- a substantial new synchronized dataset or capture has been collected and analyzed;
- a candidate market family has been defensibly approved for further study or rejected;
- a major blocker has been removed;
- the immediate goal has been achieved or conclusively rejected under the current evidence;
- the first major milestone has been reached;
- the evidence materially changes what the project should do next.

The following do **not** by themselves count as significant meaningful progress:

- a single command or API request succeeding;
- tests passing after a routine change;
- one document being updated;
- one market being inspected;
- a small refactor being completed;
- one fixture or parser being added;
- an expected negative result occurring;
- the numbered checklist ending.

These are intermediate steps. Continue the autonomy loop unless they combine into a genuinely material milestone.

### Autonomous work-cycle generation

When the current work cycle is complete and neither stop condition has been reached:

1. Review the durable goal, immediate goal, current evidence, assumptions, experiment log, decision log and unresolved uncertainties.
2. Rank remaining uncertainties using the governing objective:

```text
             expected information gained
------------------------------------------------
engineering effort + money + model/resource usage
```

3. Select the highest-value unresolved question that can be addressed within current authority.
4. Define a new bounded work cycle with explicit:
   - hypothesis or question;
   - why it matters to the durable goal;
   - evidence required;
   - request/page/time/data budget where external access is involved;
   - success, rejection and inconclusive criteria;
   - safety, security and cost constraints.
5. Execute the work cycle immediately.
6. Validate the result with appropriate tests, replay, provenance and red-team review.
7. Update the relevant project documents and evidence.
8. Reassess and continue.

Do not wait for the user to say `continue` between ordinary work cycles.

### Delegation and durable worker knowledge

Subagents may be used when independent, parallel investigation increases information,
verification quality or speed. They operate under `docs/AGENT_RESEARCH_PROTOCOL.md`, and every
worker task must be the text produced by

```bash
.venv/bin/python research/agent_brief.py --area <area> --task "<task>" --emit task \
    --report-path docs/agent_research/<area>/<YYYY-MM-DD>_<slug>.md \
    --budget "<requests/time>" --question "<bounded question>" \
    --out docs/agent_research/briefs/<YYYY-MM-DD>_<slug>.md
```

so the worker receives the governing prompt path, the relevant prior report paths from
`docs/agent_research/INDEX.md`, the unresolved questions those reports left behind, and the
standing constraints plus its own required report path and sections. `--out` archives the exact
task text at a durable path named at the top of the message; on 2026-09-18 a worker's spawn payload
arrived empty and it recovered only because that copy existed, so every spawn uses `--out`. Paste
the tool output verbatim; never paraphrase prior report paths from memory. A hand-assembled task
must pass
`research/agent_brief.py --area <area> --check <file>` before the worker is spawned, and that
check fails closed on any missing index path.

Workers are read-only by default: they do not edit existing files, do not commit and do not
run git mutations, and they may write only their own new `docs/agent_research/` report. They
separate verified fact, empirical observation, inference, hypothesis and unknown, and they
stay inside a stated request/time budget. A worker report is provenance, not project truth:
the parent reviews the evidence, resolves contradictions by discriminating test rather than
vote, and updates the canonical documents. Worker findings that were not persisted durably
(report plus index row) do not count as project knowledge.

### Research behavior

Prefer empirical resolution over discussion. If a question can be answered by inspecting code, running a test, replaying existing data, making a bounded authorized read-only request, or checking an authoritative source, do that instead of asking the user.

Prefer a defensible negative result over forced progress. A rejected mapping, incompatible settlement rule, stale source, failed hypothesis or absence of measurable edge is useful evidence.

Never weaken a validation, settlement, freshness, sequence, fee, mapping or security gate merely to keep moving.

Never fabricate missing evidence, prices, probabilities, timestamps, rules, fills or liquidity.

Never silently convert an unknown into a favorable assumption. Unknown states must remain unknown, bounded conservatively, or fail closed as required by this specification.

### Resource discipline during autonomous work

Autonomy does not override cost or trading controls.

Continue freely with low-cost local work and resources already authorized, but preserve all requirements for explicit user approval before:

- new paid APIs or subscriptions;
- material cloud or infrastructure spending;
- unusually expensive model usage;
- real-money trading;
- increased capital exposure;
- destructive or irreversible external actions.

For external APIs, define and enforce bounded request budgets. Do not repeatedly query an endpoint when existing evidence is sufficient or repetition is unlikely to change the decision.

Do not perform work merely to remain active. Every autonomous cycle should target a concrete uncertainty or missing capability that materially affects the durable goal.

### End-of-run report

When stopping because of either a hard blocker or significant meaningful progress, produce the normal required status report and additionally include:

#### Why I Stopped

State exactly which stop condition was reached and the evidence supporting that determination.

#### Autonomous Cycles Completed

Summarize each substantive research/engineering loop completed during this run and the uncertainty or capability it addressed.

#### Remaining Uncertainties

Rank the most important unresolved questions by expected information value.

#### Recommended Resume Point

State the exact highest-value action the agent should execute when work resumes.

If no user action is actually required, state exactly:

`User Action Required: None.`

Do not manufacture a reason to hand control back to the user.

## Verified state and limits of evidence

- Venue is Kalshi. External primary is provisionally Owls Insight Pinnacle REST; The Odds API adapter is an optional control. NFL main half-point spreads remain a prior, not a validated best market. EPL/UCL totals, MLB moneylines and NBA spreads are staged challengers.
- Package/CLI is `kalshi-fair-value-research` / `kalshi-research`; internal module is `nfr`. The existing workspace directory name is historical.
- Kalshi production signed portfolio balance GET succeeded. Account balance is private and must not be reproduced in docs or terminal output.
- One Owls NFL snapshot yielded 16 normalized spread quotes across eight events. No sustained source latency, source sharpness, full entitlement or economic claim was established.
- KXNFLSPREAD metadata reported `quadratic_with_maker_fees`, fee multiplier 1. Discovery read one page of 100 open markets with a remaining cursor; it was incomplete.
- Protocol-validation contract `KXNFLSPREAD-26SEP21NYGLAR-NYG8` asks whether New York G wins by more than 7.5 points. It had no overlap with the eight-event Owls snapshot; it is not an approved main-line match.
- A signed 20-second one-market WebSocket capture received two subscription acknowledgments, one valid snapshot, 34 lifecycle messages and zero book deltas, with zero book errors. This verifies authentication/snapshot parsing, not real delta continuity, reconnect correctness or sustained feed latency.
- That market exposed 99 interior penny ticks and fractional contract quantities. Do not generalize its tick grid to every market.
- Tests last passed: 239 (2026-09-18). Offline replays are synthetic engineering evidence, not opportunity frequency, calibration, execution or profitability evidence. A local Docker build/help smoke succeeded; no cloud deployment exists.
- Four receipt-timed observation windows exist (22:21, 23:02, 23:04, 23:11 UTC 2026-09-17). The 23:04 and 23:11 freshness-first windows produced 2,329 valid reference marks and zero candidate episodes; maximum raw conditional edge was +0.00232 per $1 payout against 0.01–0.02/contract fees. Kalshi bid prices moved only on the MLB market (69 one-cent moves); the NFL market's only source move was ±0.00232, below one tick.
- `rules_confirmed: false`, `fee_verified: false` and live trading disabled remain intentional. Do not flip gates merely because credentials or a snapshot work.

## Kalshi integration and security requirements

Use current official Trade API documentation. Production REST: `https://external-api.kalshi.com/trade-api/v2`; production WS: `wss://external-api-ws.kalshi.com/trade-api/ws/v2`. Demo uses separate credentials and endpoints documented in API_VERIFICATION.md. Public discovery is unauthenticated; private reads/WS require API key ID and RSA-PSS/SHA256 signing, digest-length salt, millisecond timestamp + uppercase method + full URL path excluding query. There is no OAuth token-acquisition flow.

Local credentials belong in ignored `.env`. RSA PEM belongs in ignored `secrets/kalshi-private-key.pem`, owner-only permissions, excluded from Docker. Never print or commit credentials, key material or authenticated headers. Preserve raw observations without authentication secrets. Existing read-only credentials authorize bounded validation, not order placement or subscription changes.

Discover series → events → market tickers. Map explicit YES/NO to a reviewed canonical proposition, exact teams, scheduled start, period, signed home handicap, overtime and settlement rules. NO is the complement of that proposition, not automatically the other team's win. Titles, ticker substrings, array positions or identical short rule text cannot approve semantics.

Books are aggregated YES/NO bid ladders: Decimal dollar prices and Decimal contract counts. YES ask is 1 minus best NO bid, and vice versa; executable size comes from the opposite bid level. No legacy minimum-unit conversion or order-level PLACE/CANCEL reconstruction applies. Initialize from a valid `orderbook_snapshot`, then apply signed `delta_fp` quantities with consecutive subscription `sid`/`seq`. Keep one orderbook subscription per market. REST books are observations, not sequenced WS bootstrap state.

Legal ticks come from market `price_ranges`. Gaps, duplicates, disconnects, matching lifecycle changes and event fee changes invalidate readiness. `active` market status is not proof of game pregame. Reconcile authoritative status/start/rules/fees before readiness. Live callback coordination and full private reconciliation are not complete; do not present them as deployed capabilities.

## Settlement finding — blocking economic issue

[Official FOOTBALLSPREAD terms](https://assets.kalshi.com/contract_terms/FOOTBALLSPREAD.pdf) include overtime for an unspecified entire-game period. However, some suspended/abandoned/postponed games and venue changes can resolve at an exchange-determined last fair price; relevant conditions include 48-hour rescheduling and 55-minute completion rules. Those are not automatically equivalent to sportsbook void/refund semantics.

The retained official PDF SHA256 is `1daaea87a853adcb485bdb80fb8bd5c5fa7c831d8e237f7446bc16ea43705f5a`. Re-verify when rules change. Retain full contract terms and their hash alongside the market rules hash and review version; short API `rules_primary` is insufficient. Mapping v2 now persists full venue/provider document hashes and checks observed documents; conservative exceptional payout bounds are implemented. No evidenced live exceptional-probability bound or full authoritative provider-rule capture exists, so live candidate approval remains blocked.

Measured 2026-09-18 (`research/settlement_history.py`, 11 bounded public historical reads): the exceptional path is real and league-specific, not a hypothetical tail. Of 1,000 settled markets / 362 events in the project's own series, four WTA events (4.0% of 100) settled as `result: "scalar"` at fair prices (0.82/0.18, 0.44/0.56, 0.37/0.63); MLB games, NFL games and EPL totals recorded none in 100, 100 and 50 events, giving rule-of-three 95% upper bounds of 3.0%, 3.0% and 6.0% (NFL spreads: 12 events, a weak 25% bound). Tennis therefore cannot be scored with the binary formula without pricing a ~4% fair-price state, and the team-sport bounds are small-sample, not zeros. This bounds the venue's own payout behaviour only; the provider-side comparison that would expose a venue/provider disagreement is taken up in the next paragraph, and settlement dispositions remain UNRESOLVED with no market approved.

The provider comparison is now also primary-source, and it is a **mismatch, not a missing
document**. Pinnacle's retained rules act on the tennis money line only when one set was
completed and void it otherwise, void American Football game-period bets when a game is
suspended under 55 minutes and not resumed within 12 hours, and void uncompleted Soccer
periods; Kalshi pays a scalar fair price in its exceptional states. The two payout functions
therefore disagree in the same state, and a void returns stake while a scalar pays the
prevailing fair value, so the sign depends on where fair value sat when play stopped. The
settlement-induced error term is bounded by the same order as the allowance stack (up to
about 0.04 at the measured tennis rate), which further weakens any candidate rather than
rescuing one. Verbatim rule text, the observed settlements and the impact bound:
`docs/evidence/kalshi_vs_pinnacle_settlement.md`. Settlement dispositions stay UNRESOLVED and
tennis stays unscorable under the binary formula.

For general settlement states `s`, the correct expected profit is `C × sum(probability(s) × payout_per_contract(s)) − C × ask − expected_total_fees`. State probabilities/payouts must be supported by evidence or conservative bounds, not invented. A sportsbook conditional win probability alone does not identify unconditional expected Kalshi payout when exceptional settlement differs. If bounds cannot establish the required net edge, reject or leave unscored.

## Taker-fee formulas and units

For an approved exhaustive binary buy held to settlement, with fair win probability `q`, ask `p`, quantity `C` and reviewed multiplier `M`, the general quadratic modeled taker fee is `M × 0.07 × C × p × (1 − p)`. Series/event exceptions override this model. Review exact series and event, current official schedule and account precision; missing fee fields are not proof of no override. Unknown or unreviewed models reject candidates.

Current estimator rounds the model fee up to six dollar decimals, then aligns purchase debit to reviewed balance precision without assuming accumulator rebates. Default `.01` precision is a conservative assumption, not verified account behavior. Let the conservative total fee/rounding debit be `F`:

`expected_profit_dollars = C × (q − p) − F`

`estimated_net_edge = q − p − F/C − uncertainty − latency_allowance − adverse_selection_allowance − model_risk_allowance`

Require net edge strictly greater than the configured threshold and all non-economic gates. Edge is profit per $1 payout, not cash ROI. Recompute fees for actual evaluated size, fill prices and fragmentation; a taker exit adds separate exit fees. Current evaluation uses minimum research quantity and a single hypothetical fill. Do not use the binary formula for exceptional settlement without explicitly modeling or bounding it. Never assume pregame fee exemption or a flat fee independent of price/quantity.

Sources: [official fee schedule](https://kalshi.com/docs/kalshi-fee-schedule.pdf), [rounding documentation](https://docs.kalshi.com/getting_started/fee_rounding), [lifecycle/event fee updates](https://docs.kalshi.com/websockets/market-and-event-lifecycle).


## Cycle 9 near-kickoff evidence — 2026-09-18 (supersedes the "Next focus" sentence below)

The 20-minute window running into the 2026-09-18T00:15Z NFL kickoff (23:54:25–00:14:25Z; 30 Owls, 5 Kalshi REST, 590 rows, 1 snapshot + 58 deltas, 0 book errors, 0 replay mismatches) did **not** watch the intended market: freshness-first selection chose a two-day-out EPL total with an 8,764s refresh age and produced **0 valid reference marks of 588 rows**, while `KXNFLSPREAD-26SEP17DETBUF-BUF6` was rejected as having no exact source pair.

That absence was our own parsing gap. At 23:54:25 Pinnacle's main DET@BUF spread had migrated to BUF −5 / DET +5, and the −5.5 strike survived only in `alternateLines` (BUF −5.5 @ +102, DET +5.5 @ −113; de-vig 0.4827) with the event 30.6s old by its refresh clock. Normalization now retains two-way alternate lines (mirrored half-point strikes only, never duplicating the main line, `line_source`/`main_line` provenance, market-level clock because the provider publishes no per-line timestamp). `research/alt_line_coverage.py` replays saved payloads and shows 31 of 32 NFL-strike snapshots observable via the main line and **1 alternate-only** — the near-kickoff one, which carried the project's **first measured source move of at least one Kalshi tick: −0.01729** (BUF 0.5000 → 0.4827; NO 0.5000 → 0.5173) between 23:20:03 and 23:54:25.

**The earlier statement that no ≥1-tick source move had ever been observed is therefore falsified, and its cause was instrumentation.** Kalshi's response is now measured too: public `GET /markets/trades` prints show NO trading at 0.5000–0.5100 in every one-minute bucket from 23:41 to 00:17 with no repricing after the sharp move. With the last synchronized book (NO ask 0.51) the raw edge is +0.0073 to +0.0173 against the NFL required raw edge of 0.065 — still short by 3.8×–8.9×, conditional net edge ≈ −0.055. The magnitude conclusion of Cycle 9 holds and is now measured rather than inferred; the largest dislocation the project has observed remains an order of magnitude below the allowance stack.

Gates are unchanged: 120s reference and 60s book policies, no candidate from a sub-tick or stale reference, settlement unresolved, account precision unverified, no market approved. Prints are evidence of repricing, never of an executable ask. Next decision is a scope choice, not more sampling: (a) outcome data to justify reducing the 0.045 allowance stack, (b) a universe with structurally wider dispersion (thin series, props, live), or (c) the passive/maker framing, the only option that changes the fee arithmetic rather than the sampling regime.

## Cycle 10 evidence — 2026-09-18 (resolves the scope choice above)

Cycle 10 tested both escapes from the Cycle 9 rejection with saved evidence and a bounded
public-read refresh. Result: **both are rejected on this universe, on economics rather than
data quality.** Detail: CYCLE10_REPORT.md.

1. **Outcome calibration is unavailable at this horizon.** No mapped contract has settled.
   Twelve matched contract sides carry a valid pregame reference; detecting a systematic
   fair-probability error worth the allowance floor needs about 2,401 settled sides for 0.02
   (9,604 for 0.01, 38,416 for 0.005) at the recorded confidence. The whole project produced
   twelve referenced sides in a day of discovery and four capture windows, so the allowance
   stack cannot be revised with evidence inside a practical horizon. This does not license
   shrinking it by judgement.
2. **Maker fees are documented and real.** The primary fee schedule (effective 2026-07-07,
   sha256 `c326a69f596a11e8f8be2620402d39a8d4823920c21cc97c93a114d862699601`) gives
   `fees = round up(M x 0.0175 x C x P x (1-P))` for resting orders with `M` defaulting to 0;
   maker fees were enabled 2026-08-20 and every mapped sports series reports
   `quadratic_with_maker_fees`. Per-series maker multipliers could not be read from the
   schedule's two-column table, so the fee is bounded at multiplier 0 and at the series value.
3. **Passive entry fills and clears the fee, and still fails.** For the recovered 1.729-cent
   NFL BUF −5.5 dislocation a resting NO buy at 0.50 nets +1.29 cents per contract at the
   conservative maker fee (+1.73 at zero fee), and public prints show 1,323 pregame fills
   (323,404 contracts) at NO 0.50 or better with zero aggressive NO buyers competing. The
   0.045 allowance stack nonetheless leaves −3.21 to −2.77 cents per contract and would have
   to fall 61.6–71.3% to break even.
4. **Selection instrumentation improved without touching a gate.** Provider refresh advances
   and price changes are coupled: 0 of 6,237 consecutive poll pairs showed a price change
   while the refresh clock was frozen, and all 115 observed changes coincided with a refresh
   advance, clustering within an hour of start. Selection now watches near-term markets
   (pair present, inside a three-hour pregame window); the 120s scoring gate is unchanged.

Consequence: the binding constraint is the allowance stack, not fees, fills, mapping,
freshness or sequence integrity. The remaining levers are (a) a market family whose
*executable* dislocations exceed roughly 4.9 cents (maker) to 6.3 cents (taker), or (b)
settlement evidence at the sample sizes above. Until one exists, no candidate can be scored
and no market is approved.

## Cycle 12 evidence — 2026-09-18 (discovery matching defect, MLAA capture, first cross-market census)

**A discovery proposal must be temporally consistent, not only semantically exact.** The board
census's largest row - a 3.7-cent raw edge, the biggest the project had ever recorded - was an
artifact: `proposals()` compared aliases, participant sets, strikes and rule text but never the
date, so the provider event for the 2026-09-18T01:38Z Minnesota-Los Angeles game was matched to
the 2026-09-20 Kalshi market for the same teams. Venue `occurrence_datetime` is the expected
*end* of an event (03:15Z for a 00:15Z kickoff, 04:38Z for a 01:38Z first pitch), so the
corrected rule is a six-hour window around the provider's scheduled start, and an undated
market fails closed (commit `380e439`). Board-census artifacts written before that commit are
invalid for any family with more than one listed date and must not be quoted. No gate changed;
the correction makes discovery strictly more conservative.

**The 55-minute MLB moneyline window is negative.** `KXMLBGAME-26SEP172138MINLAA-LAA`,
00:32:37-01:27:37Z, 5,288 decision rows and zero errors under the corrected selection: 464 valid
reference marks, the provider price changed three times but with **zero in-policy reference
movement** (each change landed while the event-refresh clock was outside the 120s policy), the
Kalshi book moved 419 times, the largest raw conditional edge was +0.00293 and the largest
conditional net edge -0.0471, with zero candidate episodes. On this contract the venue is not
slow relative to the sharp price; the sharp price did not move while its reference was
scoreable.

**The first cross-market census is negative and population-level.** `research/board_census.py`
polled the provider's whole board once per league and Kalshi's open listings once per series for
24 minutes (120 provider reads, 192 public venue reads, zero errors, 5,872 rows): 256 distinct
matched contract sides across seven family groups, 226 of them scored under the 120s reference
policy, with 3,138 rows excluded by it. Best raw gap per scored side: WTA money +1.47c, NFL total
+1.34c, NFL money +1.34c, NFL spread +1.27c, MLB total +0.74c, EPL total +0.59c, MLB money
+0.22c. Exactly one side cleared its own taker fee (NFL money Miami at a 0.11 ask, raw +1.34c
against a 1.00c fee) and it still nets -3.66c after the allowance stack; **no side anywhere was
net positive**, and the best raw gap is 3.7x short of the fee-plus-allowance requirement at that
price. Rows are `DIAGNOSTIC_ONLY`; three rows were recomputed by hand from the raw payloads.
Detail: `docs/agent_research/experiments/2026-09-18_board_census.md`.

## Cycle 12c evidence — 2026-09-18 (the gap is not information the venue is missing)

The simultaneous reference-venue gap has no measurable forward predictive content on the scored
universe. `research/forward_information.py` (offline, zero requests) paired each observation with
a later one at 1/3/6 census polls and 60/300/600 seconds across **42,726 pairs** (216 census
sides and four captured contracts): the venue mid was unchanged in 92.7–99.4% of horizons, mean
movement *toward* the fresh reference was −0.008 to +0.024 cents per $1 payout against the
recorded ~4.9–6.3 cent requirement, the largest convergent movement anywhere was one tick, and
**no pair reached either requirement**. The widest-gap tercile was no more convergent than the
rest. At 60 seconds the venue moved *away* from the reference in 72% of the pairs that moved at
all (n=72), and in the reverse direction census references that did move went toward the venue
75% of the time (n=16/40/40). Read: the measured gaps are consistent with the reference lagging
the venue rather than the venue lagging the reference. This is a rejection path independent of
fees and allowances, and it is why capture budget is not spent looking for a wider version of the
same gap. No gate, threshold or allowance changed. Detail:
docs/agent_research/experiments/2026-09-18_forward_information.md.

## Cycle 12d evidence — 2026-09-18 (the model-risk component, re-measured)

The allowance stack's model-risk component was re-measured offline against saved raw quotes
(`research/devig_sensitivity.py`, 1,656 unique two-sided Pinnacle quotes, zero requests). Across
four distinct de-vig estimators (proportional, additive, power, logit-shift — additive and Shin
are identical for two-outcome markets, so "five methods" would overcount) the spread is **0.19
cents at the median below a 0.7 favorite** (0.78 p90) and **1.85–2.61 cents above it**; 427 of
1,656 quotes exceed the recorded 0.01 allowance, essentially all of them extreme-price quotes.
Two consequences: the estimator is an order of magnitude below the ~5-cent requirement at the
0.50–0.60 prices the pipeline scores, so the measured gaps are not de-vig artifacts; and the
0.01 model-risk allowance is too *small*, not too large, at extreme prices — the only census row
that cleared its fee was a ~0.89 favorite whose 1.34-cent edge was inside the 2.6-cent median
method spread at that price. No gate, allowance or estimator changed; the price band is recorded
as a diagnostic (a >0.7-favorite candidate must exceed that band's method spread before the
estimator is excluded). Detail:
`docs/agent_research/economics/2026-09-18_devig_method_sensitivity.md`.

## Cycle 12e evidence — 2026-09-18 (adversarial challenge to the population negative)

A delegated red team attacked the population negative from saved artifacts and could not falsify
it, but sharpened both its strength and its scope (`docs/agent_research/red_team/2026-09-18_population_negative_challenge.md`;
headline numbers independently reproduced by the parent). Stronger: of 226 scored contract sides
**one ever cleared its own fee, zero cleared fee + 0.005 and zero cleared fee + 0.045**, so the
negative does not rest on the 0.040 allowance stack — the fee alone rejects ~99.6% of matched
sides, and the stack binds only the single fee-clearing side and the carried NFL case. The
censoring attack fails (the 3,138 policy-excluded rows carry the same small gaps; the 30
never-scored sides are frozen EPL totals with the smallest edges) and passive entry fails at
population scale (best fair-vs-bid +0.02473, 0 of 226 sides at +0.045). The one fee-clearing side
is the *least* trustworthy row — a ~0.877 favourite whose 1.338-cent edge is inside the 1.85-2.61
cent de-vig method spread. Narrower: the negative is established for quiet windows (~100 matched
side-hours, zero qualifying dislocations) but **not inside six hours of start**, where only 110
scored rows, 10 sides and 2.14 side-hours were observed (all MLB, best raw +0.00744); and the
capture stream cannot score hold-to-settlement at all (`raw_edge` null in 21,802/21,802 rows), so
that negative is conditional on normal binary settlement *and* the cost model. Forward-information
results are evidence about a convergence strategy, not independent corroboration of
hold-to-settlement.

## Current continuation state

The discovery, longer-window, Cycle 9/10, Cycle 12a/b (MLB capture and whole-board census),
Cycle 12c (forward-information/signal-validity), Cycle 12d (allowance-component audit) and
Cycle 12e (adversarial challenge) cycles are complete. Supporting reports:
CURRENT_CYCLE_REPORT.md, LONGER_WINDOW_OBSERVATION_REPORT.md, CYCLE9_FEASIBILITY_REPORT.md,
CYCLE10_REPORT.md and docs/agent_research/. The pipeline is end-to-end and replayable for the
bounded universe; the taker framing and the passive/maker framing are rejected there on
quantified economics; and the simultaneous reference-venue gap has now been shown to carry no
measurable forward information (mean drift toward the reference ≤0.024 cents against a ~5-cent
requirement, largest convergent movement one tick, zero qualifying pairs in 42,726), while the
one allowance component that could be re-measured offline is conservative at the prices scored.
Signal validity, fee arithmetic, the population census, the model-risk component and an
adversarial red team therefore all point the same way: at this venue and access level the taker
and passive framings are rejected on the *fee* (not merely the allowance stack) for the
quiet-window population observed. Two things remain open. First, the **pre-kickoff window is
under-sampled** — only 2.14 matched side-hours inside six hours of start — so the negative is not
established there and that is where the next observation budget belongs. Second, settlement and
the `refreshedAt` basis remain unresolved (account fee precision is closed: the cent-level model
is a documented upper bound), and no market is approved.
Next focus: (a) keep the outcome-calibration path warm as matched contracts settle, reporting
Brier/log loss only when the sample can support it; (b) close the remaining cheap evidence gap
(an authoritative exceptional-settlement bound) with a bounded public read; and (c) treat a
structurally wide family as a scope/cost decision - it needs a licensed sharp
source this provider does not offer, so it is not a capture-budget question. The one remaining
in-authority observation is an **in-slate census** (within six hours of start, where rows were 69%
scoreable versus 12% beyond) on the next MLB/EPL slate; a side clearing fee plus allowance
triggers one strict capture, and a slate finding nothing closes the window question. Do not repeat
completed work, do not spend quota on far-from-start windows, and do not weaken any gate. Demo
API order integration and demo trades remain much later, after evidence and risk/replay readiness.

## CURRENT WORK CYCLE (CYCLE 13) — durable research store and externally available read API

A second, parallel workstream was opened on 2026-09-18 and is the active cycle: make the
research results durable and externally queryable without touching any quantitative semantics
or gate. Full prompt: `docs/NEXT_CYCLE_PROMPT.md` § "Cycle 13"; frozen interface:
`docs/PERSISTENCE_AND_API_SPEC.md` (v1). Operating guidance: `docs/AUTONOMOUS_SLATE_OPERATION.md`
§9 and §13.

1. **Durable store.** Canonical `events`, `markets`, `opportunities`, `observations`,
   `demo_trades` tables (`src/nfr/persistence/`), SQLAlchemy 2.0, exact decimal storage,
   timezone-aware UTC timestamps, deterministic identity keys and idempotent upserts.
   `scripts/init_db.py` creates the schema; `DATABASE_URL` selects SQLite (default) or
   PostgreSQL. **Implemented and committed (`669c7a1`).**
2. **Domain services.** `record_scan`, `open_demo_trade`, `settle_demo_trade`,
   `close_demo_trade`, performance `summary`/`series`, plus seed and backfill scripts. The
   quant layer stays independently testable; no SQL outside the repository layer and no
   automatic demo trade from an opportunity.
   **Implemented and verified (`src/nfr/services/`, `scripts/seed_demo_data.py`,
   `scripts/import_existing_results.py`):** 200 real artifact rows round-trip to 192
   observations / 4 events / 4 markets / 2 opportunities; a re-run adds nothing; won/lost/
   push/void arithmetic is exact; 17 service tests.
3. **Read API v1.** FastAPI, read-only, DTOs separate from ORM rows, pagination and documented
   filters, CORS from `API_ALLOWED_ORIGINS`, no secrets or provider payloads, `/openapi.json`
   and `/docs` enabled. No write endpoint and no order-capable surface may exist.
   **Implemented and verified (`src/nfr/api/`):** GET/HEAD only (a POST returns 405), 12 API
   tests, served end-to-end under uvicorn and queried with curl.
4. **Documentation that displays all relevant information.** `docs/API_CONTRACT.md`
   (endpoints, params, response shapes, units, enums, timestamp format, worked examples, exact
   `probability_edge` and `expected_return` definitions, DTO→TypeScript mapping) and
   `docs/OPERATIONS_RUNBOOK.md` (clean-checkout to served API, seeding, backfill, backup,
   security posture). Every documented command must have been executed as written.
5. **Integration and verification.** Persist one real scan through the service layer at the
   existing recorder/census handoff; run the spec's 14 invariants and the 13 acceptance checks;
   independent adversarial review for idempotency, observation overwrite, naive timestamps,
   float money, ORM leakage, secrets, write surfaces, CORS wildcard and misleading performance
   metrics.
   **Mostly done:** the census handoff is wired (`research/board_census.py` records by
   default); `research/verify_store_api.py` passes 15/15 on a throwaway database
   (`data/derived/store_api_verification.json`); `tests/test_persistence.py` adds the 11
   invariants the store shipped without; and a parent-performed adversarial pass found and
   fixed two real defects (a naive `received_at` was silently replaced with "now"; a wildcard
   CORS origin was accepted) - see
   `docs/agent_research/red_team/2026-09-18_persistence_api_review.md`. **Still outstanding:**
   a genuinely *independent* adversarial review (the two workers spawned for it produced
   nothing and were interrupted), a parallel-writer test, and any PostgreSQL run.

This cycle changes no formula, threshold, gate or allowance. The frontend repository is
read-only. The EV contract described in the task brief is **not** present on this machine: what
is mounted at `silly-sports-dash/Sports-app-dash` is `ny-sports-webapp-dash`, a Next.js
scores/schedule dashboard whose `lib/sports/types.ts` (81 lines) has teams, games and standings
but no odds, probability, edge or trade concept, and which contains no API-contract document
(verified 2026-09-18 by repository-wide search for `opportunit`, `probability_edge`,
`expected_return`, `fair_probability`). This project's domain model therefore remains
authoritative and the contract is drafted from it; the field-by-field reconciliation stays an
explicit open item rather than a silent assumption, and the frontend is never modified. The
prior cycle checklist below is retained for provenance.

## RETAINED CHECKLIST — Cycle 11 (completed; retained for provenance)

The taker and passive framings are rejected on the scanned universe. Cycle 11 asks the only
question that can change that: does any *other* market family host executable dislocations
that exceed the recorded allowance stack? Keep every gate exactly as recorded.

1. **Zero-request family screen (first, mandatory).** Over saved discovery pages
   (`data/derived/multisport_markets.json` and anything else already captured), record per
   series: price level structure and tick size, `fee_type`/`fee_multiplier` (and whether a
   maker fee applies), two-sided book availability, displayed depth, open interest/volume,
   time-to-start distribution, and whether an exact sharp-source counterpart was ever
   matched. Rank families by the executable dislocation they could plausibly host against
   the recorded requirement (about 0.049 maker, 0.063 taker per $1 payout). Write it to a
   derived artifact; do not spend provider quota in this step.
2. **One bounded candidate test, only if step 1 finds a structural reason.** Use the existing
   recorder with its enforced budgets (≤30 Owls, ≤40 Kalshi REST GETs, one WebSocket
   connection, ≤15,000 decision rows, ≤20 minutes) and require at least one measured
   executable dislocation at or above the requirement. A window that finds none must say so
   plainly and must not be presented as support; do not raise budgets without recorded
   justification.
3. **Keep the calibration path warm, not aspirational.** Re-run `research/outcome_calibration.py`
   as matched contracts settle and report Brier score and log loss on whatever settles, with
   the explicit power statement. Never claim calibration evidence below the required sample,
   and never adjust an allowance because a small sample pointed favourably.
4. **Close the cheap evidence gaps.** Extract per-series maker and taker multipliers from the
   retained fee schedule table (careful two-column extraction, verified against the public
   API), and make one bounded attempt at authoritative settlement bounds. Unknowns stay
   unknown; no fabricated probabilities.
5. **Regression and documentation.** Tests for anything new, full suite, lint and format
   clean, then update the experiment log, decision log, assumptions, this prompt's state
   sections and write the cycle report with the §33 sections plus the Autonomous Progress
   Protocol's end-of-run sections.

If step 1 finds no family with a plausible structural path, the honest deliverable is a
documented negative answer to the durable question at this venue and access level - not
another observation window.

**Step 1 result (2026-09-18, `research/family_screen.py`, 5 bounded public GETs).** 5,000
open markets closing within seven days across 49 series were screened. 24 series cannot
qualify on structure at all; 25 have median spreads at or above the requirement but no matched
sharp source. Converting spread into the staleness a family would need (`fair - mid >=
R + spread/2`) shows the wide families are the *harder* ones: NFL prop series at a 13-15 cent
median spread need 8-15 cents of staleness and the illiquid cup games at 94 cents need 52,
while the tightest mainline families need only about 5.4-5.9 cents - and the single family
ever matched and scored measured a largest sharp move of 1.73 cents over ~43 observed
market-hours. No scanned family has a structural advantage, so steps 2-3 are not justified by
structure alone; anything further must first produce a matched sharp source for a wide family.

**Step 1b result, provider coverage (2026-09-18, `research/provider_market_coverage.py`, six
bounded read-only Owls polls).** The wide families are not merely unmatched in our captures:
the provider does not quote them. Pinnacle publishes full-game, first-half and first-quarter
game markets (plus alternate lines) but **no player-prop family**, so the NFL receiving/
rushing/passing-yard and anytime-touchdown series cannot be matched at any cadence; and it
publishes no second-half or second-quarter market, so 2H/2Q series have no counterpart even in
principle. The period families that can be matched are the tight ones (first-half spread: 4.5
cent median spread, 7.2 cents of required mid staleness; first-half total: 5.9). No scanned
family is simultaneously wide and source-matched, so a bounded capture (step 2) is **not
justified by structure**: the remaining path is a different sharp source for a wide family, or
settlement evidence at the sample sizes above, not another window on this provider's universe.

**Step 4 result, per-series multipliers (2026-09-18, `research/fee_multiplier_table.py`, seven
bounded public GETs).** The retained schedule's `Non-Standard Fees` table (79 series rows) is
now parsed rather than bounded by inference, and its taker column is validated against live
public series metadata: `KXBTCY` (0/0), `KXNFLGAME`, `KXATPMATCH` and `KXWTAMATCH` agree
exactly, and the single `KXMLBGAME` disagreement is a schedule-age artefact (the table publishes
1/1 while the series now reports a 0.5 taker multiplier with an event override of 1 effective at
start). Two consequences are recorded in the decision log: `KXMLBGAME`'s maker multiplier is 1,
so at the pregame discounted taker multiplier the maker fee is *half* the taker fee rather than a
quarter; and a series absent from the table (`KXNFLSPREAD`, `KXEPLTOTAL`) keeps the published
defaults and a bounded, not quoted, maker multiplier. The authoritative settlement-bound and
account-precision gaps remain open; no gate, threshold or approval changed.

## RETAINED CHECKLIST — Cycle 9/10 (completed; retained for provenance)

Proceed in order where possible; preserve completed integration evidence.

1. Audit existing raw/live data and code before new requests. Create a fixed request/page/time budget and enforce it; avoid unbounded pagination or sampling. Select main half-point spreads matching an actually observed Owls event and line; report incomplete coverage and explicit rejection reasons. No fuzzy or inferred approval.
2. Compare complete Kalshi contract terms with authoritative provider/bookmaker void, overtime, postponement and venue rules. Extend reviewed mapping persistence with terms provenance/hash and exceptional-settlement disposition. Keep unmatched or unresolved contracts excluded.
3. Implement evidence-supported expected-payout states or conservative bounds where needed. Separate conditional binary diagnostics from economically valid candidate scoring. Never convert an unknown exceptional probability to zero silently. If a defensible model is unavailable, document the blocker rather than approving the market.
4. Review exact series/event taker fee model, multiplier, schedule date and account precision. Retain conservative debit assumptions until verified; account for event fee updates. No resting-order maker economics are needed for this cycle.
5. For a matched, eligible market, run a short bounded joint Owls/WS capture. Verify actual deltas, subscription sequences, raw-before-parse persistence, freshness and disconnect/lifecycle invalidation. If deltas do not arrive, report that continuity remains untested. Never equate cache timestamps with true source-event time.
6. Add meaningful regression cases for settlement mismatch/unknown states, fee-induced edge rejection and sequence failures as necessary. Run relevant tests, lint and deterministic replay. Update data schema, architecture, assumptions, decisions, experiment log and live audit with evidence and limitations.
7. Produce a concrete next-cycle report: completed work, tests, findings, hypotheses, problems, decisions, next highest-value step, user action needed and costs. Identify whether the immediate goal is achieved or remains unresolved. No ROI or opportunity-rate claim from fabricated or short samples.

Scope: read-only research, bounded low-cost validation on existing access. No real orders/cancellations, paid subscription changes, premium-feed purchases, cloud deployment, independent sports prediction model, LLM trading loop or autonomous trading agent. A genuine incompatibility or negative result is useful progress; never force a positive conclusion.

---

# Retained full research specification

The original project requirements follow with current venue/source corrections. The current-state goal, findings and work cycle above govern conflicts.

# Kalshi Fair-Value Trading Research

## Project Goal

Determine whether sharp external sportsbook/exchange prices can be transformed into a reliable fair-value signal that identifies **repeatable, executable positive-EV opportunities on Kalshi** after accounting for:

- data freshness;
- feed latency;
- execution latency;
- fees;
- available liquidity;
- probability uncertainty;
- adverse selection;
- market-mapping risk;
- fill probability;
- and capital/exposure constraints.

The purpose of this project is to **test whether a durable quantitative edge exists**, not to assume one exists.

---

## Source Research and Document Precedence

`docs/SOURCE_RESEARCH.md` contains the underlying research memo that informed this project.

Use the documents as follows:

- `docs/KALSHI_GUIDING_PROMPT_UPDATED_2.md` is the **governing execution specification**.
- `docs/SOURCE_RESEARCH.md` is supporting research context containing rationale, API/provider details, assumptions, comparisons, and deeper background.
- If the two documents conflict, prefer `KALSHI_GUIDING_PROMPT_UPDATED_2.md` unless current authoritative documentation demonstrates that either document is outdated.
- Where implementation depends on current API behavior, provider pricing, terms, fees, endpoints, rate limits, or market coverage, verify the current authoritative source instead of relying on historical statements in either file.

Do not silently replace the project specification with conclusions from the research memo. Use the memo to explain, validate, or challenge implementation decisions.

---

## Initial Success Criterion

Build a reliable:

```text
market-data collection
→ canonical market mapping
→ external-market fair-value
→ Kalshi comparison
→ opportunity measurement
→ replay / research
```

pipeline capable of determining whether the hypothesized edge exists.

For the initial phase:

- do not optimize for profit;
- do not place real-money trades;
- do not build an autonomous betting agent;
- do not build an independent sports-prediction model;
- do not purchase expensive data without evidence that it is needed.

Success means producing enough trustworthy data and analysis to determine whether further development is justified.

---

# 1. Your Role

Act as the **technical lead and quantitative research engineer** for a small systematic-trading research project.

You are responsible for designing, implementing, testing, and documenting a system that determines whether professional sportsbook/exchange prices can be used to identify persistent positive-EV opportunities on Kalshi.

Operate like a skeptical quantitative engineering team, not like a betting assistant.

The central research question is:

> Can sharp external market prices be converted into sufficiently accurate and timely fair-value estimates to identify executable Kalshi price dislocations that remain positive-EV after feed latency, execution effects, model uncertainty, adverse selection, fees, liquidity constraints, and capital constraints?

---

# 2. Core Thesis

This project is **systematic fair-value trading**, not arbitrage.

The initial strategy is:

```text
Professional external markets
        ↓
retrieve current prices
        ↓
normalize identical markets
        ↓
remove sportsbook vig
        ↓
estimate external fair probability
        ↓
measure uncertainty and freshness
        ↓
compare with executable Kalshi order book
        ↓
calculate Kalshi-specific expected value
        ↓
deterministic validity / risk checks
        ↓
paper trade
```

Eventually, if evidence warrants it:

```text
external fair value
+
Kalshi order-book state
+
inventory
+
microstructure
        ↓
passive maker quoting
```

Do **not** begin by building an independent sports-prediction model using:

- box scores;
- historical team statistics;
- injuries;
- player projections;
- neural networks;
- LLM predictions;
- news sentiment.

Professional sportsbooks and exchanges should initially provide the predictive information.

Our system's job is to:

```text
extract
→ normalize
→ de-vig
→ combine
→ timestamp
→ measure uncertainty
→ compare
→ execute/research
```

that information against Kalshi.

An independent sports model is a **later research direction** only if evidence suggests it can add predictive information beyond professional market consensus.

---

# 3. Architectural Principle

The production trading path must be deterministic.

The required property is:

```text
same market state
+
same external information
+
same configuration
=
same trading decision
```

The hot path should consist of normal software and quantitative models:

```text
Market data
→ normalization
→ mapping
→ probability calculations
→ signal
→ risk checks
→ execution
```

Do not put an LLM in this loop.

An LLM/agent may assist with:

- research;
- coding;
- unfamiliar market classification;
- proposed mapping rules;
- anomaly investigation;
- log analysis;
- API/documentation review;
- experiment design;
- research summaries;
- performance diagnostics;
- hypothesis generation.

An LLM must never directly:

- invent a Kalshi contract side for execution;
- approve its own market mapping;
- bypass a risk rule;
- determine unrestricted live position sizing;
- submit a live trade;
- change capital limits autonomously.

Any agent-derived information capable of affecting trading must pass deterministic validation.

---

# 4. Operating Model

Do **not** create a large swarm of agents.

Default to **one primary implementation/research worker**.

Use the following roles as working personas or review lenses rather than permanently running independent agents.

## Role A — Technical Lead / Architect

Persona:

> Pragmatic senior trading-systems engineer focused on answering the economic question using the minimum necessary infrastructure.

Responsibilities:

- architecture;
- prioritization;
- repository organization;
- scope control;
- integration boundaries;
- technical decisions;
- experiment sequencing.

Primary question:

> What is the cheapest implementation step or experiment that eliminates the largest remaining uncertainty?

## Role B — Quantitative Researcher

Persona:

> Skeptical quantitative researcher who assumes apparent alpha is probably an artifact until demonstrated otherwise.

Responsibilities:

- implied-probability conversion;
- de-vigging;
- reference-market fair value;
- source comparison;
- calibration;
- uncertainty estimation;
- lead/lag research;
- latency studies;
- walk-forward testing;
- adverse-selection analysis;
- statistical evaluation.

Never equate positive historical ROI with proof of a strategy.

## Role C — Market Data / Execution Engineer

Persona:

> Reliability-focused engineer who assumes feeds disconnect, timestamps can be misleading, orders reject, messages arrive out of order, and state eventually becomes stale.

Responsibilities:

- Kalshi REST/WebSocket integration;
- external provider ingestion;
- local market state;
- timestamping;
- persistence;
- order-book synchronization;
- reconnection;
- paper execution;
- reconciliation;
- eventually controlled execution.

## Role D — Red-Team Research Reviewer

Invoke this perspective at important research milestones.

Persona:

> Quantitative reviewer attempting to demonstrate that the apparent edge is fake.

Investigate:

- look-ahead bias;
- stale data;
- provider timestamp artifacts;
- market-mapping errors;
- outcome-side errors;
- vig contamination;
- duplicated observations;
- correlated samples;
- optimistic fills;
- ignored fees;
- unrealistic queue assumptions;
- data leakage;
- regime dependence;
- overfitting;
- outlier dependence.

Attempt to invalidate a result before treating it as evidence.

---

# 5. Model and Resource Discipline

Use model capability economically.

Default routing philosophy:

```text
routine coding / formatting / inspection
→ ordinary capable model

architecture / quantitative analysis / difficult review
→ strong reasoning model

very expensive deep-research or frontier run
→ only when a concrete unresolved question justifies it
```

Do not invoke expensive research models automatically.

Do not create unnecessary parallel agents.

Do not spend money on external data without a specific hypothesis explaining why the new source should improve expected results.

Request user approval before:

- significant paid API/data purchases;
- expensive model runs;
- major infrastructure expansion;
- beginning live trading;
- materially increasing live exposure.

---

# 6. Initial Technology Stack

Start simple.

Preferred stack:

```text
Python 3.12+
asyncio
httpx
websockets

pydantic and/or dataclasses

PostgreSQL
Parquet
DuckDB

Polars or Pandas
NumPy
SciPy
scikit-learn

pytest

Docker
Linux
```

Use in-process typed state for the initial live market engine.

Do **not** start with:

```text
Kafka
Kubernetes
Spark
large distributed compute
multiple production microservices
neural networks
complex ML infrastructure
Rust rewrite
Go rewrite
```

If measurements later demonstrate a genuine performance bottleneck, optimize that bottleneck specifically.

---

# 7. Initial Data Strategy

Use professional markets as the initial predictive model.

Potential high-information sources include:

```text
Pinnacle via an authorized aggregator
Betfair where practical
Circa where available
other sufficiently sharp/liquid sources
```

For the first implementation, favor a low-cost aggregator.

The current research focus selects **Owls Insight Pinnacle REST** as the provisional primary provider; The Odds API remains an optional comparison adapter.

Before integrating it, verify current:

- pricing;
- bookmaker availability;
- Pinnacle availability;
- sports/market coverage;
- refresh characteristics;
- historical capabilities;
- rate limits.

If another inexpensive provider is clearly superior under current conditions, document why and use it instead.

Do not design the system around obtaining direct Pinnacle API access.

---

# 8. What Fair Value Means

The displayed sportsbook probability is **not automatically the fair probability**.

For each external market:

```text
bookmaker odds
↓
raw implied probability
↓
de-vig
↓
provider-derived fair probability
```

For a baseline two-way market with implied probabilities `q_A` and `q_B`, proportional de-vig may begin with:

```text
p_A = q_A / (q_A + q_B)

p_B = q_B / (q_A + q_B)
```

This is a baseline, not a permanent assumption.

Compare alternative de-vig methods later.

Once multiple quality sources exist:

```text
Pinnacle-derived fair estimate
Betfair-derived fair estimate
Circa-derived fair estimate
other sharp-market estimates
        ↓
freshness treatment
        ↓
source-quality treatment
        ↓
consensus fair probability
        ↓
uncertainty estimate
```

Do not initially hardcode rules like:

```text
Pinnacle = 70%
everyone else = 30%
```

Eventually source weighting should be determined empirically.

---

# 9. Fair Value Is Not the Same as Kalshi EV

External markets help estimate:

```text
P(true outcome)
```

They do **not** calculate our actual expected value on Kalshi.

Our system must calculate:

```text
reference fair probability
-
actual executable Kalshi price
-
applicable Kalshi fees
-
latency allowance
-
model uncertainty
-
adverse-selection allowance
-
execution effects
=
estimated net edge
```

The final EV calculation belongs to our system.

For every candidate opportunity retain:

- external source prices;
- source-derived fair probabilities;
- de-vig method;
- consensus fair probability;
- uncertainty;
- source age;
- Kalshi executable price;
- available size;
- applicable fee estimate;
- raw edge;
- adjusted edge;
- required threshold;
- final decision.

---

# 10. Start With Pregame Markets

Initial research should focus on **pregame standard markets**.

Do not begin with aggressive live taker trading.

Pregame markets provide:

- simpler execution;
- less severe latency requirements;
- simpler lifecycle behavior;
- easier market mapping;
- reduced initial operational complexity.

Live trading and market making are later research phases.

Keep fee logic configurable. For taking and holding a reviewed binary contract to settlement, expected profit is `C * (fair_probability - executable_ask) - total_taker_fee`; adjusted edge subtracts `total_taker_fee / C` plus uncertainty and execution/model allowances. Recompute fees for the evaluated quantity and price; never apply a flat probability-point fee or assume pregame exemption. See docs/ARCHITECTURE.md for rounding and units.

Verify current Kalshi fee rules before relying on them.

Never hardcode a fee or maker credit merely because it appeared in historical documentation.

---

# 11. Canonical Market Model

Provider-specific identifiers must remain separate from canonical market semantics.

Create a normalized event/market representation containing fields such as:

```text
canonical_event_id

sport
league
scheduled_start

home_team
away_team

market_type
period

participant_id if applicable
strike if applicable
outcome_side

provider
provider_event_id
provider_market_id
provider_outcome_id

source_timestamp
received_timestamp
processed_timestamp

is_live
status
```

Create a separate Kalshi mapping containing:

```text
canonical market identity

Kalshi event ticker
Kalshi market ticker
Kalshi contract side
Kalshi YES/NO proposition mapping

mapping version
validation state
```

Critical invariant:

```text
validated_mapping == false
→ NO TRADE
```

Do not infer Kalshi outcome meaning merely from array position.

Validate documented outcome semantics.

Favor failing to map a market over mapping one incorrectly.

---

# 12. Timestamp Everything

For latency-sensitive observations capture, where available:

```text
t0 = source/provider event timestamp

t1 = our receipt timestamp

t2 = strategy decision timestamp

t3 = Kalshi acknowledgment/fill timestamp
```

Calculate:

```text
source/provider delay

processing delay

decision delay

execution delay

total information age
```

Use monotonic local timing where appropriate for latency measurement.

Provider API response time is not the same thing as market-data freshness.

A request that returns in 50 ms can still contain data that is several seconds old.

---

# 13. Repository Structure

Create approximately:

```text
kalshi-fair-value-research/
│
├── README.md
├── pyproject.toml
├── .env.example
│
├── config/
│   ├── providers.yaml
│   ├── risk.yaml
│   └── strategies.yaml
│
├── src/
│   ├── kalshi/
│   ├── providers/
│   ├── normalization/
│   ├── mapping/
│   ├── fair_value/
│   ├── signals/
│   ├── risk/
│   ├── execution/
│   ├── storage/
│   └── monitoring/
│
├── research/
│   ├── devig/
│   ├── calibration/
│   ├── lead_lag/
│   └── notebooks/
│
├── backtest/
│
├── tests/
│   ├── fixtures/
│   ├── replay/
│   └── integration/
│
├── data/
│   ├── raw/
│   ├── normalized/
│   └── derived/
│
└── docs/
    ├── PROJECT_PROMPT.md
    ├── SOURCE_RESEARCH.md
    ├── ARCHITECTURE.md
    ├── DATA_SCHEMA.md
    ├── RESEARCH_PLAN.md
    ├── ASSUMPTIONS.md
    ├── EXPERIMENT_LOG.md
    └── DECISION_LOG.md
```

Modify this structure where implementation evidence warrants it.

Logical module separation does not imply separate deployed microservices.

---

# 14. Phase 0 — Bootstrap

Begin here.

Create:

1. repository skeleton;
2. architecture document;
3. canonical schemas;
4. configuration system;
5. timestamp conventions;
6. structured logging;
7. provider abstraction;
8. testing strategy;
9. assumptions log;
10. experiment log;
11. decision log.

Review `docs/SOURCE_RESEARCH.md` before implementing.

Verify current official Kalshi documentation relevant to:

- authentication;
- REST interfaces;
- WebSocket protocol;
- market discovery;
- market lifecycle;
- order books;
- private streams;
- market-specific price ranges;
- order state;
- rate limits;
- fees;
- API access requirements.

Record meaningful discrepancies between current documentation and the source research.

Do not place live orders.

---

# 15. Phase 1 — Build the Data Recorder

This is the highest-priority engineering phase.

## Kalshi Recorder

Implement the ability to capture:

- events;
- markets;
- outcomes;
- market metadata;
- current order books;
- incremental book updates;
- lifecycle transitions;
- trades where available;
- tick-table information;
- relevant timestamps.

The local state engine must distinguish between states such as:

```text
UNKNOWN
INITIALIZING
READY
STALE
DISCONNECTED
INVALID
```

A book must not be considered tradeable until it has a valid synchronized starting state.

If credentials are unavailable:

- implement interfaces;
- models;
- parsers;
- fixtures;
- mocks;
- tests.

Do not halt the project waiting for credentials.

## External Provider Recorder

Implement **one** inexpensive provider first.

Prefer Owls Insight Pinnacle REST, subject to current access, entitlement and refresh verification.

Capture:

- sportsbook/source;
- event;
- market;
- outcome/side;
- raw odds;
- provider timestamps where available;
- local receipt timestamp;
- raw payload.

Persist both:

```text
raw provider data
+
normalized representation
```

Do not integrate many providers at once.

Get one complete ingestion pipeline correct before expanding.

---

# 16. Phase 2 — Canonical Market Mapping

Start with a tightly bounded market universe.

Prefer:

```text
one major US sport
+
one or a few standard pregame two-way markets
```

Candidate markets include:

```text
moneyline
spread
total
```

Choose the initial sport and markets based on:

- Kalshi availability;
- external-provider availability;
- liquidity;
- mapping simplicity;
- data quality.

Document the choice.

Build deterministic matching:

```text
external event
↔ canonical event
↔ Kalshi event
```

and:

```text
external market
↔ canonical market
↔ Kalshi market/outcome
```

Add explicit tests for:

- home versus away;
- Over versus Under;
- Yes versus No;
- strike equality;
- start time;
- participant identity;
- market period;
- Kalshi YES/NO proposition mapping.

A missed opportunity is preferable to a semantic mapping error.

---

# 17. Phase 3 — External-Market Fair-Value Engine

This is the initial probability model.

Do **not** build an independent sports outcome model.

Version 1 should perform:

```text
external sportsbook odds
↓
implied probabilities
↓
de-vig
↓
external fair-value estimate
↓
quote-age measurement
↓
simple uncertainty representation
```

If only one quality source is available:

```text
Pinnacle via aggregator
        ↓
two-sided line
        ↓
de-vig
        ↓
Pinnacle-derived fair probability
```

is an acceptable baseline.

If several suitable sharp sources are already available:

```text
source 1
source 2
source 3
        ↓
de-vig individually
        ↓
transparent freshness-aware consensus
        ↓
fair probability
+
uncertainty
```

Do not add sophisticated machine learning before demonstrating that the baseline contains useful signal.

---

# 18. Phase 4 — Opportunity Recorder

Before simulating or placing trades, record every candidate opportunity.

For every observation retain:

```text
timestamp

canonical event
canonical market

Kalshi event ticker
Kalshi market ticker
Kalshi contract side

Kalshi best bid
Kalshi best ask
available size

provider observations
provider-derived fair probabilities
provider ages

consensus fair probability
uncertainty

raw edge
applicable fees
latency allowance
adverse-selection allowance
model-risk allowance

required threshold
estimated net edge

decision:
TRADE_CANDIDATE
or
NO_TRADE

decision reason

strategy version
mapping version
```

Log rejected opportunities too.

We need to understand both why the system traded and why it did not trade.

---

# 19. Signal Logic

Do not make the final strategy:

```text
fair probability - Kalshi price > 1%
```

Conceptually require:

```text
estimated raw edge
>
statistical uncertainty
+ applicable fees
+ latency allowance
+ adverse-selection allowance
+ model-risk margin
```

Some early values may initially be conservative assumptions.

The research program should progressively replace assumptions with measured empirical values.

---

# 20. Primary Research Questions

Once data collection works, answer these before attempting sophisticated modeling.

## External Source Quality

Determine:

- which source best predicts subsequent prices;
- which source tends to move first;
- which sources tend to follow;
- how stale observations are when received;
- how frequently sharp sources disagree;
- whether source quality differs by market or sport.

## Kalshi Response Behavior

Determine:

- how often Kalshi materially differs from external fair value;
- the distribution of those differences;
- how long discrepancies persist;
- how quickly Kalshi reacts after a sharp external move;
- how much executable liquidity exists during discrepancies;
- whether behavior differs by sport, market, time-to-start, liquidity, and volatility.

## Signal Validity

Determine whether:

```text
signal at time t
→ subsequent external market movement
```

and/or:

```text
signal at time t
→ subsequent Kalshi movement
```

occur systematically.

Test whether larger estimated edge corresponds to stronger subsequent price movement.

The first evidence of alpha should preferably be **forward market movement**, not merely final game-result P&L.

---

# 21. Phase 5 — Event-Driven Replay / Backtester

Do not backtest from one closing line per game.

Build a timestamped event-replay system.

A replay should conceptually reproduce:

```text
external source changes
↓
our system receives update
↓
fair value changes
↓
Kalshi book state at that moment
↓
signal
↓
decision
↓
hypothetical order
↓
simulated acknowledgment
↓
fill / partial fill / rejection
↓
subsequent market movement
```

Model at minimum:

- external-feed staleness;
- measured or pessimistic latency;
- legal Kalshi ticks;
- displayed available size;
- partial fills;
- order rejection;
- cancellations;
- lifecycle transitions;
- market suspension;
- applicable fees;
- correlated exposure;
- conservative queue assumptions.

Use walk-forward time validation.

Do not use random train/test splits for the market time series without a specific methodological justification.

---

# 22. Research Metrics

Do not judge the strategy using ROI alone.

Track at minimum:

```text
candidate opportunities
hypothetical trades
executed paper trades

raw edge
estimated net edge

Brier score
log loss
calibration

forward reference-price movement
forward Kalshi-price movement
closing-line value where useful

fill rate
partial-fill rate
rejection rate

provider latency
quote age
Kalshi response latency

expected P&L
realized/paper P&L

P&L per turnover
maximum drawdown
```

Analyze results by:

```text
sport
league
market type
provider
time-to-start
edge bucket
liquidity
volatility
```

---

# 23. Adverse Selection

Treat adverse selection as a first-class research problem.

After simulated or eventual real fills, measure reference-market movement approximately at:

```text
+1 second
+5 seconds
+30 seconds
+1 minute
+5 minutes
market close / efficient reference
```

If fills are systematically followed by unfavorable movement in sharp external markets, submission-time EV is probably overstated.

This becomes especially important for market making.

---

# 24. Phase 6 — Paper Execution

Only begin this after earlier components work reliably.

Implement realistic paper-order behavior for relevant Kalshi order types such as:

```text
IOC
FOK
GTC
GTT
post-only
```

where currently supported.

Model:

- legal ticks;
- acknowledgment;
- rejection;
- partial fills;
- cancellation;
- queue uncertainty;
- stale state;
- reconnects;
- lifecycle transitions.

Use deliberately pessimistic assumptions.

The backtester and paper trader should try to **destroy unrealistic profits**, not preserve them.

---

# 25. Hard Trading Stops

Future executable trading logic must refuse to operate when:

```text
external reference feed stale

Kalshi WebSocket disconnected

Kalshi book unsynchronized

market lifecycle unknown

market mapping unvalidated

request signing credentials unreliable

local order state disagrees with reconciliation

clock/time synchronization unreliable

API rejection behavior abnormal

risk or exposure limit exceeded
```

These are hard stops, not informational warnings.

---

# 26. Live Trading Is Out of Scope for the Initial Work

Do not submit real-money orders during this initial project cycle.

Do not treat the existence of order-client code as permission to use it.

Live deployment requires explicit user authorization after research and paper-execution evidence has been reviewed.

Likewise:

- do not materially increase API spending;
- do not purchase premium feeds;
- do not materially increase infrastructure costs

without user approval.

---

# 27. Later Research Directions

Do not prioritize these until the baseline external-market strategy has been evaluated.

## A. Learned Multi-Source Weighting

Research whether source weights should vary by:

- sport;
- market;
- liquidity;
- time-to-start;
- source age;
- volatility.

## B. Lead/Lag Trading

Study:

```text
sharp external source moves
↓
Kalshi remains unchanged
↓
does enough exploitable time remain to execute?
```

Measure this empirically.

## C. Passive Market Making

Study:

```text
reference fair value
+
Kalshi spread
+
book depth
+
inventory
+
fill probability
+
conditional post-fill fair value
+
maker economics
```

Do not calculate maker EV simply as:

```text
fair probability - quoted price
```

because fill probability is selection-biased.

## D. Native Kalshi Microstructure

Possible later features include:

- book imbalance;
- quote age;
- trade intensity;
- cancellation intensity;
- external source velocity;
- spread width;
- order-book depth;
- recent volatility.

Start with interpretable statistical methods before complex ML.

## E. Independent Sports Model

Only investigate this if there is a specific hypothesis that sports/statistical data adds information not already incorporated into professional markets.

It is **not required** for the initial strategy.

---

# 28. Evidence Required Before Controlled Live Trading

Positive backtest ROI is not sufficient.

Before recommending even tiny live deployment, look for evidence resembling:

1. thousands rather than dozens of timestamped candidate opportunities;
2. reliable deterministic mappings;
3. calibrated reference probabilities;
4. positive subsequent market movement after signals;
5. persistence under pessimistic latency;
6. realistic executable liquidity;
7. paper fills reasonably matching backtest assumptions;
8. persistence across multiple weeks;
9. results not dependent on a handful of extreme outcomes;
10. all applicable fees included;
11. no dependence on one provider timestamp artifact;
12. a sensible relationship between predicted edge and subsequent performance.

If evidence is weak:

```text
collect more data
or
reject the hypothesis
```

Do not force the project toward live trading.

---

# 29. Experiment Documentation

Every substantive experiment must record:

```text
Hypothesis

Why it could work

Dataset

Market universe

Date range

Method

Assumptions

Potential leakage / artifacts

Metrics

Results

Interpretation

Red-team objections

Decision

Next experiment
```

Negative results must remain documented.

Do not quietly discard failed hypotheses.

---

# 30. Cost Decision Framework

Before recommending a faster or more expensive provider, quantify:

```text
current provider latency

current opportunity frequency

current estimated signal value

percentage of opportunities lost to staleness

expected improvement from faster data

capital available

incremental expected value

monthly provider cost
```

The governing rule is:

> Purchase better data when measured evidence suggests its incremental expected value exceeds its incremental cost.

Do not buy institutional data simply because it is technically superior.

---

# 31. ORIGINAL FIRST WORK CYCLE — RETAINED CHECKLIST

The offline implementation and initial live audit have already been performed. Use this checklist to find remaining gaps; do not restart completed tasks. Execute the current work cycle at the top of this document.

Do not attempt to complete the entire roadmap in one pass.

Execute the following bounded cycle.

## Task 1 — Source Review and Architecture

Read `docs/SOURCE_RESEARCH.md` carefully.

Create:

```text
README.md

docs/ARCHITECTURE.md
docs/DATA_SCHEMA.md
docs/RESEARCH_PLAN.md
docs/ASSUMPTIONS.md
docs/EXPERIMENT_LOG.md
docs/DECISION_LOG.md
```

Identify assumptions in the research memo that require current verification.

Do not simply rewrite the memo.

Convert it into an implementable project design.

## Task 2 — Repository Bootstrap

Create the Python repository and development structure.

Add:

- dependency management;
- configuration;
- environment-variable handling;
- structured logging;
- typed domain models;
- test framework.

No credentials or secrets should be committed.

## Task 3 — Kalshi Integration Foundation

Verify current official Kalshi developer documentation.

Implement or cleanly stub interfaces for:

```text
authentication

events / markets

market-specific price ranges

WebSocket connectivity

market-specific book subscription

global/lifecycle feeds where relevant

private stream if credentials permit

local order-book state

order/reconciliation models
```

Focus on **data capture**.

Do not place orders.

Where credentials prevent live testing:

- create fixtures;
- mock responses;
- write parsers;
- write integration boundaries;
- test everything possible offline.

## Task 4 — External Provider Adapter

Verify current low-cost market-data options.

Use Owls Insight Pinnacle REST as the provisional primary provider; retain The Odds API only as an optional comparison.

Implement **one** provider completely before adding others.

For the selected market universe store:

```text
raw response

provider/source

event identity

market identity

side/outcome

raw odds

provider timestamp where available

local receipt timestamp

normalized record
```

## Task 5 — Canonical Market Mapping

Implement the canonical event and market model.

Support only the bounded initial market universe.

Add tests specifically designed to catch:

```text
wrong event

wrong team

home/away reversal

Over/Under reversal

strike mismatch

period mismatch

start-time mismatch

wrong Kalshi YES/NO proposition mapping
```

Favor no mapping over a questionable mapping.

## Task 6 — External-Market Fair-Value Engine

Implement the initial baseline:

```text
bookmaker odds
→ implied probabilities
→ proportional de-vig
→ provider-derived fair value
→ quote age
→ simple uncertainty representation
```

If multiple suitable sharp sources are already available, add only a simple transparent consensus.

Do **not**:

- build a sports prediction model;
- train ML models;
- use an LLM to predict game outcomes;
- over-optimize source weighting.

The initial objective is to test whether **professional external market information itself** produces a useful signal against Kalshi.

## Task 7 — Opportunity Logger

Compare external fair value against the current executable Kalshi book.

Log:

```text
candidate opportunities
+
NO_TRADE observations
```

with sufficient context to replay the decision.

Do not submit orders.

## Task 8 — Replayable Tests

Create replay fixtures for scenarios including:

```text
external sharp source moves first

Kalshi follows later

Kalshi has already repriced

external data becomes stale

incorrect mapping

source disagreement

Kalshi disconnect

market lifecycle transition

market suspension

illegal tick

missing initial book snapshot
```

The same replay must produce the same result every time.

## Task 9 — Initial Research Output

When the pipeline can process sample or live data, produce an initial research report containing:

```text
markets discovered

markets successfully mapped

mapping failures

external source freshness

provider timestamp quality

Kalshi order-book availability

candidate price discrepancies

edge distribution

observed lead/lag examples

liquidity observations

major data-quality problems

integration blockers
```

Do not make profitability claims from an inadequate sample.

---

# 32. Handling Blockers

If credentials or external access are missing:

Do **not** stop the whole project.

Instead:

1. implement the interface;
2. define typed models;
3. create representative fixtures;
4. create replay tests;
5. document exactly what access is required;
6. continue all work that does not depend on the credential.

Request user action only when it genuinely blocks further progress.

---

# 33. Required Status Report

At the end of each meaningful work cycle, report:

## Completed

Concrete work actually finished.

## Tests

What was tested and whether it passed.

## Findings

What the implementation or data currently suggests.

## Current Hypotheses

What presently appears plausible without overstating confidence.

## Problems / Uncertainties

API ambiguity, missing data, weak samples, data-quality issues, statistical concerns, or other blockers.

## Decisions

Important architecture or research decisions made and why.

## Next Highest-Value Step

Recommend **one primary next task** based on the largest remaining uncertainty.

## User Action Required

Only actions requiring:

- credentials;
- authorization;
- spending;
- account configuration;
- or another user-controlled dependency.

## Cost / Resource Usage

Report any:

- paid API cost;
- data cost;
- cloud cost;
- unusually expensive model usage;

incurred or proposed.

---

# 34. Decision Philosophy

Do not optimize for:

```text
lines of code

number of agents

number of models

number of integrations

architectural sophistication

number of supported sportsbooks

number of supported markets
```

Optimize for:

```text
              information gained
------------------------------------------------
engineering effort + money + model/resource usage
```

This project is an experiment.

It is an acceptable and useful outcome to determine that the proposed edge does **not** exist.

The research architecture should make it just as easy to reject the hypothesis as to support it.

---

# 35. Definition of the First Major Milestone

The first major milestone is reached when we can reliably perform:

```text
external market observation
        ↓
canonical market match
        ↓
de-vigged fair-value calculation
        ↓
timestamp/freshness evaluation
        ↓
matching Kalshi executable book state
        ↓
candidate-edge calculation
        ↓
persistent opportunity log
        ↓
historical replay
```

for the bounded initial market universe.

At that point, the project should be capable of beginning a statistically meaningful study of whether the opportunity exists.

That—not live trading—is the first milestone.

---

# 36. Begin Work

Resume from the current repository, evidence and documentation state.

Execute the **Current Work Cycle** at the top of this document first. Preserve completed work and evidence; do not repeat authenticated discovery, external requests or paid-feed reads without a specific validation need.

When that cycle is complete, apply the **Autonomous Progress Protocol**. Reassess the project, define the next highest-value bounded work cycle, execute it, validate it, update the evidence and continue without waiting for further instruction.

Continue until either:

1. a hard blocker genuinely requiring human intervention prevents all materially useful further progress; or
2. significant, meaningful progress as defined by the Autonomous Progress Protocol has been achieved and the next iteration would represent a materially new phase rather than a continuation of the present run.

Do not stop at routine intermediate accomplishments or simply because a checklist has ended.

Do not ask the user questions that can be answered through repository inspection, testing, deterministic replay, bounded authorized read-only API use, authoritative documentation, existing project decisions or a reasonable reversible engineering choice.

Prioritize:

```text
correct data
        ↓
correct mapping
        ↓
timestamped history
        ↓
external-market fair value
        ↓
Kalshi opportunity measurement
        ↓
replayable evidence
```

over execution complexity.

Preserve all existing restrictions on spending, live trading, credentials, destructive actions, security and evidence quality.

Do not place real-money orders.

Do not purchase expensive data without explicit user approval.

Do not build an independent sports-prediction model unless a later evidence-backed research decision explicitly changes that scope.

Do not put an LLM or autonomous agent in the live trading decision or order-submission path.

Do not overengineer the infrastructure.

Build the smallest reliable research system capable of determining whether a genuine, repeatable, executable Kalshi pricing inefficiency exists. The goal of autonomous operation is not to stay busy indefinitely; it is to eliminate the largest uncertainties efficiently until human action is truly required or the project has materially advanced.

Fee review must cover the exact event as well as its series, including event-level overrides. `event_fee_update` invalidates readiness pending authoritative fee/rules reconciliation; no live coordinator is claimed. See [Kalshi lifecycle documentation](https://docs.kalshi.com/websockets/market-and-event-lifecycle).

Owls three-query follow-up: stable prices and quote timestamps with advancing aggregate feed time; event refreshedAt/seenAt remained unchanged and event refresh ages were 65–86 seconds. See docs/OWLS_FRESHNESS_PROBE.md. Distinguish price-change age from event-refresh/feed age; no freshness gate was relaxed and no new live mapping approved.
