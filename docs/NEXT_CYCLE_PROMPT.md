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
