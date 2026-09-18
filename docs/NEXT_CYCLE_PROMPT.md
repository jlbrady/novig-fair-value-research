# Next-cycle prompt — Cycle 10: outcome calibration vs passive arithmetic

## Cycle 9 outcome (read this first; it supersedes Cycle 9's questions)

Cycle 9 was executed. Its decisive result is arithmetic: the strongest dislocation the
project has ever measured — the recovered alternate-line NFL move of **1.729 cents** —
does **not** clear the modeled taker fee alone (**1.750 cents** at a 0.50 ask; ratio 1.01,
net −0.00021 with *zero* allowances). Every allowance is therefore irrelevant to that
case, and no fee-only or sampling change rescues taker entry on this universe. A zero-fee
(passive) entry would still face the 0.045 allowance stack, which would have to shrink by
~62% (to below 1.7 cents) to make the same case viable.

Also established in Cycle 9: provider realtime payloads already carry alternate lines
(byte-identical with and without `alternates=true`), normalization now retains mirrored
half-point alternates with `line_source` provenance, the freshness `refreshedAt` field is
an observation clock while `lastUpdate` is the price clock (478 of 534 gated quotes
carried a >120s-old price), and realised Kalshi liquidity is 2–4 orders of magnitude below
displayed ladder size (median prints 18–43 contracts). Synthesis:
`docs/CYCLE9_FEASIBILITY_REPORT.md`, `data/derived/taker_fee_bound.json`,
`data/derived/alt_line_coverage.json`.

This prompt is cycle-scoped and subordinate to `docs/KALSHI_GUIDING_PROMPT_UPDATED_2.md`
(the governing specification and its Autonomous Progress Protocol). If anything here
conflicts with the governing prompt, the governing prompt wins. Do not repeat completed
discovery, and do not weaken any mapping, settlement, fee, freshness, liquidity,
sequence, cost or live-trading gate.

## 1. Starting state you must trust (verified, with artifacts)

- The read-only pipeline is complete end-to-end for the bounded universe: Owls Pinnacle
  observation → exact canonical match → proportional de-vig → freshness evaluation →
  shared-sid Kalshi book → conditional edge → persistent log → deterministic replay.
  Evidence: `docs/LONGER_WINDOW_OBSERVATION_REPORT.md`,
  `data/derived/longer_window_*.json*`, `research/longer_window.py`,
  `research/analyze_longer_window.py`, `research/replay_longer_window_books.py`.
- Four windows exist (2026-09-17 22:21, 23:02, 23:04, 23:11 UTC). The two
  freshness-first windows produced 2,329 valid reference marks (1,005 + 1,324) and
  **zero candidate episodes**. Best raw conditional edge on any side: **+0.00232** per $1
  payout (NFL BUF −5.5 YES, ask 0.5000) against **0.01–0.02/contract** fees; best
  conditional net edge −0.0482. Raw-frame ladder replay and full-input decision replay
  matched 100% in both windows.
- Kalshi `market_lifecycle_v2` is an exchange-wide stream (2,337 unrelated frames in 54s).
  Only frames naming a selected market/event may trigger scoring.
- Recorder capabilities already present: freshness-first candidate ranking, enforced
  request/time/observation budgets, fail-safe JSON persistence, parameterised
  `capture_seconds`/`poll_seconds`, CLI flags, 108 passing tests.
- Settlement remains unresolved (exceptional payouts), account fee precision unverified,
  and the per-event `refreshedAt` field used as the research freshness basis is
  undocumented in the public Owls reference and the pinned SDK. No market is approved.

## 2. Reconnaissance already performed (extend, do not redo)

Two offline findings from saved data define this cycle:

Reproduce them with `.venv/bin/python research/freshness_feasibility.py`, which writes
`data/derived/freshness_feasibility.json` (zero external requests).

1. **The 120s gate measures observation recency, not price recency.** For the Buffalo
   Bills −5.5 market, `observed_refresh_timestamp` advanced on almost every poll while
   `source_timestamp` (`lastUpdate`, the price-change clock) moved only at 22:02:32,
   22:44:45, 23:03:12 and 23:15:50. Across 1,216 saved poll-observations, 534 passed the
   120s refresh gate and **478 (89.5%) of those carried a price timestamp older than
   120s**; 446 (83.5%) older than 300s; 422 (79.0%) older than 600s. Median price age
   across all poll-observations was 78 minutes.
2. **One-tick source moves are rare at the cadence sampled.** Across 619 consecutive
   poll pairs (42.7 observed market-hours) de-vigged side moves of ≥0.5c were 12
   (0.28/market-hour), ≥1c were 4 (0.09/market-hour), ≥2c were 0. All ≥1c moves were
   MLB; NFL had none in 20.1 market-hours. Observed intervals are undercounts because
   30–60s polling cannot see moves that occur and revert inside a poll interval, and no
   event was sampled within the final minutes before start.

## 3. The cycle

### Cycle 10 — question

Two escapes remain from the Cycle 9 conclusion. Decide between them with evidence:

1. **Allowance calibration (outcomes).** The 0.045 stack (0.02 uncertainty, 0.01 model
   risk, 0.005 latency, 0.005 adverse selection, 0.005 threshold) is assumption, not
   measurement. Pull the public Kalshi settlement results for every matched ticker in
   `config/research_mappings.json` (seed file: `data/derived/matched_market_results.json`,
   currently all `active`), join them to the last pregame fair probability we recorded for
   the same contract side, and compute Brier score and log loss. Report how many settled
   contracts would be needed to move the uncertainty floor with any statistical
   defensibility, and state plainly if the sample is too small.
2. **Passive/maker arithmetic.** Verify the current maker fee schedule for the selected
   series from official documentation and series metadata, then compute whether passive
   entry at the observed one-cent spread could ever clear a 1.73-cent dislocation once
   fill probability and selection bias are treated honestly. Fill probability must not be
   assumed favourable; a maker EV calculated as fair-minus-quote is invalid.

Reject the framing rather than force it. If neither escape survives its arithmetic, record
the rejection and stop spending provider quota on this universe.

### Q1 (offline, zero external cost) — decision-grade feasibility and freshness audit

Extend the two reconnaissance findings into a reproducible artifact.

- Compute the two-clock policy impact: for every saved matched observation report
  `refresh_age` (observation clock) and `price_age` (price-change clock) separately, and
  state how many currently gated "fresh" references would remain inside 120s/300s/600s if
  the price clock were also required. Report by league, market type and time-to-start.
- Test reference responsiveness directly: whenever `source_timestamp` advances for a
  matched event, did the de-vigged fair probability change, by how much, and did the
  Kalshi best bid/ask change afterwards? Use only receipt-timed as-of observations; no
  future backfill.
- Compute the expected number of ≥1-tick source moves and of +EV candidate episodes per
  100 matched market-hours under current fees (0.01 MLB / 0.02 NFL), with an explicit
  uncertainty range that admits poll-interval undercount and near-start volatility.
- Produce a recommendation with numbers: continue taker-side observation at this cost,
  change the sampling regime (e.g. finer cadence near start, higher-move-rate leagues),
  or reject the taker framing and say what would replace it. A rejection with evidence is
  a successful outcome.

### Q2 (bounded external, only if Q1 recommends continuing) — event-driven measurement

Stop brute-force observation. Instrument for the event you care about:

- Choose at most two matched events using Q1's move-rate evidence (prefer MLB moneylines
  and pregame windows within ~60 minutes of start).
- Poll at 15–30s and detect `source_timestamp` advances; when one occurs, measure the
  Kalshi response on the same contract side: time to first best-level change, magnitude
  in ticks, persistence over +1/+5/+30/60/300s, and whether the executable ask stays
  inside or outside the fresh fair value minus fees.
- Capture at least one source move of ≥0.01 (`>= one Kalshi tick`). If a window produces
  none, say so; do not imply responsiveness from sub-tick moves.
- Budgets per window: ≤30 Owls requests, ≤40 Kalshi REST GETs, 1 WebSocket connection,
  ≤15,000 decision rows, ≤20 minutes wall clock; at most two windows per cycle. Do not
  raise these budgets without recorded justification.

### Q3 (bounded, cheap) — liquidity reality and settlement evidence

- Check current official Kalshi documentation for a public trade/volume endpoint. If one
  exists, measure realised trade size and turnover for the matched tickers and compare it
  with the displayed ladder size (e.g. 1.94M contracts at one level in the 23:04 window).
  If no supported endpoint exists, record the gap explicitly; displayed size stays
  unreconciled and must not be described as executable liquidity.
- Make one bounded attempt to retrieve authoritative Pinnacle void/postponement/venue
  rules through a documented path. If it is blocked again (the earlier attempt returned
  HTTP 451), record the exact block and leave settlement unresolved. Do not substitute
  indexed snippets or memory for the official document.

### Q4 — documentation and regression

- Add tests for any new analysis function; keep lint/format clean and the full suite green.
- Update `docs/EXPERIMENT_LOG.md`, `docs/DECISION_LOG.md`, `docs/ASSUMPTIONS.md` and the
  current-state sections of the governing prompt; write one cycle report with the §33
  sections plus the Autonomous Progress Protocol's end-of-run sections.

## 4. Success, rejection and inconclusive criteria

- **Success:** Q1 yields a reproducible artifact plus a numbers-based recommendation, and
  (if continuing) Q2 captures at least one ≥1-tick matched source move with measured
  Kalshi response; or Q1 supports an explicit, documented rejection of the taker framing.
- **Inconclusive:** no ≥1-tick move is observed and no other decision-grade finding
  emerges; record it and state exactly what further observation would buy.
- **Failure:** weakening a gate, scoring a sub-tick edge as a candidate, inferring
  responsiveness from carried-forward prices, fabricating a settlement bound, or
  exceeding a request budget.

## 5. Do not

- Do not repeat completed discovery, endpoint verification, fee-model derivation or the
  22:21 positional-selection capture.
- Do not relax the 120s reference or 60s book policy; measure the two-clock impact and
  propose changes in the decision log instead.
- Do not restart The Odds API incorporation, place or cancel orders, change
  subscriptions, buy data, deploy infrastructure, or build a sports-prediction model.
- Do not treat consecutive observations as independent samples, and do not convert
  receipt-time as-of marks into fill or P&L claims.

## 6. Stop conditions and handoff

Continue autonomously under the governing prompt's protocol until a genuine hard blocker
requiring user action (credentials, spending, legal/account acceptance, or a subjective
objective decision) or significant meaningful progress stops the run. When stopping,
report: Completed, Tests, Findings, Current Hypotheses, Problems/Uncertainties,
Decisions, Next Highest-Value Step, User Action Required, Cost/Resource Usage, then Why I
Stopped, Autonomous Cycles Completed, Remaining Uncertainties and Recommended Resume
Point.
