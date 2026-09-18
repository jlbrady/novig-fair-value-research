# Challenge to the population negative: what survives, and what it is conditional on

## Metadata

Worker role: Red Team (worker `/root/mlb_settlement_audit/w4_gap_magnitude_rate/redteam_negative_2`)
Date: 2026-09-18
Repository commit / git SHA: `745c9ad5a8916192341b3e30a001c1111c67b8b4`
Branch: `deepseek_model`
Task: adversarially falsify the project's negative conclusion from saved artifacts only (offline)
Status: complete
Relevant project phase: post-Cycle-12 population evidence (census, forward information, de-vig
sensitivity, fee/allowance audit)

Provenance note. The `NEW_TASK` message delivered to this worker carried an empty payload. The
brief actually used is `/tmp/worker_task_redteam2.md`, generated 2026-09-18T01:59Z by
`research/agent_brief.py` for this agent name; its required report path and question match this
file. The parent was notified. Zero network requests were made; nothing outside this file was
written or changed.

## Question Investigated

Using only saved artifacts, can any matched contract side be net-positive after its own fee and
the recorded allowance stack, and could the negative conclusion itself be an artifact of the
120s reference policy, the fee model, censoring, or the analysis method (census, forward
information, de-vig sensitivity)? A secondary question, chosen by this worker to make the answer
quantitative rather than binary: what is the observed *rate* of dislocations at each magnitude,
and what does the record bound that rate to be?

## Evidence Inspected

All offline, no requests:

* `data/derived/board_census_rows.jsonl` - 5,872 contract-side rows, 24 polls,
  01:21:17Z-01:46:11Z, 256 distinct matched sides (2,734 rows with a policy-valid reference,
  3,138 excluded).
* `data/derived/board_census.json`, `data/derived/fee_multiplier_table.json`,
  `data/derived/taker_fee_bound.json`, `data/derived/passive_fill_measurement.json`.
* `data/derived/longer_window_opportunities.jsonl` - 21,802 decision rows from the four capture
  windows (12 contract sides, 9.67 side-hours).
* `data/derived/settlement_calibration.json`, `data/derived/forward_information.json`,
  `data/derived/devig_sensitivity.json` (as prior results, re-read not re-run).
* Source of the recorded numbers: `research/board_census.py` (`executable_ask`,
  `dislocation_rows`), `config/risk.yaml`, `config/strategies.yaml`.
* Method: `Decimal` recomputation directly from the artifact rows (inline `python -`, no
  scratch files). Every number quoted below is reproducible from the artifacts alone.

The nine prior durable reports named in the brief were read before acting. This report is not a
replication of any of them; it re-uses their recorded numbers and adds the tier, censoring,
passive-population and rate analyses they do not contain.

## Findings

**VERIFIED FACT (internal identities hold on every row).** Across all 5,872 census rows: the
recorded `ask` equals the venue's own ask for the selected side (`yes_ask_dollars` for the YES
side, `no_ask_dollars` otherwise) 5,872/5,872; the complement identities
`no_ask = 1 - yes_bid` and `no_bid = 1 - yes_ask` hold 5,872/5,872; and `raw_edge = fair - ask`
exactly 5,872/5,872. A side/ask inversion or an internal inconsistency is therefore not
available as an explanation of the negative.

**VERIFIED FACT (fee arithmetic reproduced independently).** Recomputing the taker fee as
`ceil(0.07 x M x P x (1-P))` on the project's cent grid reproduces the recorded
`fee_per_contract` for sampled rows in three families: KXNFLGAME 0.017248 -> 0.0200,
KXNFLSPREAD 0.017493 -> 0.0200, KXMLBGAME 0.008746 -> 0.0100. The modelled fee matches the
artifact and is an upper bound (it rounds the 6-decimal trade fee up to a cent).

**EMPIRICAL OBSERVATION (tier decomposition - how much of the negative needs the allowance
stack).**

| Population | scorable rows | raw > fee | raw > fee + 0.005 | raw > fee + 0.045 |
| --- | ---: | ---: | ---: | ---: |
| census, policy-valid | 2,734 | 14 (one side) | 0 | 0 |
| census, policy-excluded | 3,138 | 10 (same side) | 0 | 0 |
| captures (conditional edge) | 21,758 | 0 | 0 | 0 |

At side level the census gives the same answer: of **226 scored contract sides, 1 ever exceeded
its own fee, 0 exceeded fee + 0.005, and 0 exceeded fee + 0.045.** The negative therefore does
not depend on the disputed 0.040 allowance stack: deleting that entire stack leaves exactly one
side (NFL moneyline `KXNFLGAME-26SEP20MIASF-SF` AWAY at a 0.11 ask, raw +0.01338 vs a 0.0100
fee) which is then still rejected by the 0.005 required-edge threshold alone.

**EMPIRICAL OBSERVATION (the censoring attack fails).** The 120s policy excludes 3,138 rows, but
the excluded rows do not hide larger gaps: their largest apparent raw edge is **+0.01473**,
identical to the scored maximum, with **0** above fee + 0.005. The 30 matched sides that were
*never* scored (EPL totals) carry references 8,626-34,292 seconds old and their best apparent
edge is +0.00614, below any fee in the record. Including every policy-excluded row would not
change the conclusion; the policy costs rows (53%), not sides (30/256 = 12%).

**EMPIRICAL OBSERVATION (magnitude/rate).** Per-side maximum raw edge over the 226 scored sides:
median -0.00557, p90 +0.00427, max +0.01473; 6 sides >= 0.01, **0 sides >= 0.015**, 0 >= 0.045.
Observed matched market time with a valid reference is **90.49 census side-hours + 9.67 capture
side-hours = 100.2 side-hours**, containing **zero** dislocations at or above the ~0.045
requirement. Rule-of-three 95% upper bound: below **3.0 qualifying side-hours per 100 side-hours**
(~0.03/side-hour).

**EMPIRICAL OBSERVATION (passive entry, population-scale - new).** Using the recorded venue bids
so a resting buy is compared with the fair value rather than the ask, the best passive raw gap
per side is +0.02473 (WTA `BLICHA` AWAY, bid 0.38 vs fair 0.4047); 125 sides reach +0.005, 67
reach +0.01, 8 reach +0.02, and **0 reach +0.045**. Even at a zero maker fee the best case is
2.03 cents short of the stack. This turns the earlier single-market passive measurement into a
population statement: passive entry does not rescue the scanned universe either.

**EMPIRICAL OBSERVATION (the capture stream cannot score the economic question at all).** In
`longer_window_opportunities.jsonl`, `raw_edge` is null in **21,802 of 21,802** rows - the
settlement gate nulls the economic edge by construction - so every capture conclusion is drawn
from `conditional_binary_edge` (21,758 rows), of which **0 exceed their own fee**. Its maximum
(+0.01574, WTA `KOSSAM` NO at a 0.22 ask) is below its 0.0200 fee and is carried on rows the
pipeline itself flags `STALE_OR_INVALID_REFERENCE_TIMING`.

**EMPIRICAL OBSERVATION (the one fee-clearing side is the weakest evidence, not the strongest).**
`KXNFLGAME-26SEP20MIASF-SF` AWAY sits at a ~0.877 favourite, where the de-vig method spread is
1.85-2.61 cents median; its entire +1.338-cent edge is inside that ambiguity. Its ask is 1 cent
away from unprofitable, it is a displayed unsequenced REST top-of-book, and realised prints in
these series have a median of 18-43 contracts.

**INFERENCE (the fee, not the stack, is the population constraint).** Only 1 of 226 scored sides
ever cleared its fee. The claim "the binding constraint is the allowance stack" is true for the
single fee-clearing side and for the carried-forward NFL alternate-line case; at the population
level the taker fee alone already rejects ~99.6% of matched sides. Both readings point the same
way, but the canonical emphasis is imprecise and should be split.

**INFERENCE (fee-convention sensitivity is one-directional and in the project's favour).** The
headline "the 1.729-cent move does not clear the 1.750-cent fee alone" uses the 6-decimal
formula; the project's own conservative model charges the 2.00-cent cent grid, making the
shortfall 0.27 cent rather than 0.02 cent. The razor-thin reading is the most favourable one
available and still fails. The NFL spread multiplier of 1 is the venue's own API value, not an
unquoted default, so the alternative-multiplier escape is not open for that series (KXMLBGAME
does show the venue applying time/event-varying multipliers, which `src/nfr/fees.py` already
re-resolves).

**INFERENCE (forward information is not independent corroboration of the central claim).** The
forward-information result rules out a strategy that needs the venue to converge to the
reference. A taker who buys at the ask and holds to settlement needs no convergence, only a
correct fair value; that framing is rejected by the gap-magnitude evidence above and remains
unmeasured by outcome data (0 settled matched sides). Presenting the forward-information result
as an "independent rejection path" overstates its coverage; it is independent evidence about a
different strategy.

## Important Negative Findings

* Every offline falsification surface tested failed: no saved artifact yields a matched side that
  is net-positive under the recorded cost model, under a fee-only model, or under a
  fee-plus-threshold model.
* The censoring attack - the most plausible way the negative could be an artifact - is measured
  and fails: excluded rows carry the same (small) gaps as scored rows, and the 30 never-scored
  sides are the frozen EPL totals with the smallest apparent edges in the record.
* The single fee-clearing side is the *least* trustworthy row in the census (extreme-price
  estimator ambiguity, one-tick margin, displayed size not executable size). It is not a lead to
  capture; it is a boundary case.
* The decision stream contains no economic edge at all, so the negative for hold-to-settlement is
  conditional on normal binary settlement in addition to the allowance stack. Two conditions,
  not one.
* The negative is *not* established for the pre-kickoff window: only 110 scored rows, 10 sides and
  2.14 side-hours sit inside six hours of start (all MLB), with a best raw edge of +0.00744; the
  rule-of-three bound there is ~1.4 qualifying events per side-hour. 2,624 of 2,734 scored rows
  and 216 of 226 scored sides were six or more hours from start.

## Assumptions

`conditional_binary_edge` is the census's `raw_edge` (`fair - ask`), which is the quantity the
project's negative rests on; it assumes normal binary settlement and a proposal-grade, unsequenced
REST venue side. Rule-of-three bounds assume independent side-hours, which is generous to the
negative only weakly (the census's side-hours overlap in time within the same hour). The
analysis re-uses the recorded multipliers and the cent-grid fee model unchanged.

## Unresolved Questions

* Would a census inside a pre-kickoff slate window (coverage 69% vs 12% beyond six hours) find a
  qualifying side? The current record cannot answer this: near-kickoff coverage is 2.14
  side-hours in one family.
* Whether Pinnacle's own bias (as opposed to estimator choice) matters - unmeasurable without
  outcomes or a second sharp source.
* Whether any *wide* family (props, second-half markets) hosts larger gaps - unquotable at this
  provider, a scope/cost decision.

## Risks / Failure Modes

* Reading this report as a general rejection would be wrong: it rejects the scanned universe in
  the hours actually observed, and the pre-kickoff window is under-sampled.
* Quoting the census side-hours as independent inflates the apparent power of the rule-of-three
  bounds; they are upper bounds, not rates.
* The artifact set is from one late-night period; a different hour could shift the vig, the
  refresh cadence and therefore the gap distribution.
* A displayed ask with 156k contracts is not 156k executable contracts; no size, queue or fill
  model exists and none is claimed here.

## Recommended Next Action

1. Spend the next bounded observation budget on the one gap this red team found: a census inside a
   pre-kickoff slate window (rows inside six hours were 69% scoreable), where coverage - not the
   cost model - is the current limit. A qualifying side would trigger one strict capture; none
   would close the window question.
2. Correct the canonical emphasis: the *fee* rejects ~99.6% of matched sides; the 0.040 allowance
   stack binds only the single fee-clearing side and the carried NFL case. Do not delete the
   stack; split the sentence.
3. State the negative's two conditions together (normal binary settlement *and* the recorded cost
   model), and present the forward-information result as evidence about the convergence strategy,
   not as an independent rejection of hold-to-settlement.
4. When matched contracts settle, run `research/outcome_calibration.py` and report Brier/log loss
   with the power statement; do not revise an allowance from a handful of outcomes.

## Reusable Artifacts

`data/derived/board_census_rows.jsonl` (now also used for the tier, censoring, magnitude-rate and
passive-entry analyses), `data/derived/longer_window_opportunities.jsonl`,
`data/derived/fee_multiplier_table.json`, `data/derived/taker_fee_bound.json`,
`research/board_census.py`. No new artifact was written by this worker; every number above is
recomputed from those files.

## Conclusion

The negative conclusion survives adversarial attack on every surface testable from saved
artifacts. Its strongest form is sharper than the one currently recorded: not one of 226 matched
contract sides ever produced a raw gap above its own fee plus the 0.005 required-edge threshold,
so the result does not rest on the contested 0.040 allowance stack at all - it rests on the fee
and on the gap distribution. What survives is also narrower than it currently reads: the negative
is established for quiet, far-from-start windows (~100 matched side-hours, zero qualifying
dislocations) and remains unestablished inside the pre-kickoff window (2.14 side-hours), which is
the only in-authority observation worth buying next.

## Reuse Status

CURRENT
