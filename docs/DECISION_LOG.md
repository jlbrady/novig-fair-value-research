# Decision log

2026-09-17 — User explicitly replaced the destination venue with Kalshi.

- Replace OAuth with RSA-PSS signing, UUID outcomes with ticker/YES-NO mapping, order-level minimum-unit books with fixed-point aggregated contract ladders, and absolute PLACE messages with sequenced signed deltas.
- Replace global tick retrieval with market price_ranges. Separate authoritative market activity and reviewed game pregame knowledge; lifecycle uncertainty invalidates both.
- Include series-specific fees and account rounding; default fee verification false. No fee exemption based on pregame, no imported maker rebate or trading order code.
- Require independent reviewed proposition/rules hash rather than parse team meaning from titles/tickers. Archive original memos to preserve provenance; new current documents supersede venue-specific rankings and infrastructure details.
- Retain one-process/Owls/NFL provisional research design, regenerate Kalshi fixtures/schemas and use new mapping/strategy versions. Old local data remain untouched and are not replayed as Kalshi observations.
- Rename package/CLI, env contract and optional local container setup. Keep workspace path/module nfr stable to avoid disrupting the user's running IDE.
- Next: bounded joint authenticated book and contract/fee review, not deployment or purchases.

- Current cycle: add typed full-document settlement provenance and mapping v2. Missing or changed terms/source-rule hashes prevent approval. Distinguish conditional diagnostics from payout-adjusted economic edges.
- Use only evidenced exceptional-probability upper bounds and worst-case payouts for bounded scoring. No empirical bound exists for live NFL contracts, so no live mapping is approved.
- Retain strict quote-age and fee gates while timestamp meanings, account precision and event overrides are unresolved. Skip joint capture for economically eligible markets because none currently qualifies. Demo order integration remains a later separately authorized phase.

- Broaden from NFL to explicit NFL/MLB/NBA/NHL/NCAAF/EPL/UCL/ATP/WTA profiles according to user direction; keep exact aliases/lines/start milestones and exclude ambiguous markets.
- Treat exceptional settlements as an explicit conditional-research assumption; preserve separate execution approval and avoid fabricated rare-event probabilities.
- Replace per-market subscription sequence assumptions with one channel subscription and shared sid sequence routing after real capture disproved the former architecture. Preserve the failed attempt and justify a corrected sample.
- Use event refresh timestamps as an opt-in research freshness basis; record provisional 120s reference and 60s book thresholds without changing default live configuration.

- Adopt KALSHI_GUIDING_PROMPT_UPDATED_2.md with its Autonomous Progress Protocol; retain newer multisport/shared-subscription evidence and existing user restrictions above inherited older state.
- Add offline state clustering and as-of forward diagnostics before spending further provider quota. Censor targets after capture end; never backfill with a later price. Invalid/stale endpoints cannot provide marks. Consecutive states are correlated and bid movement is not execution P&L. Next phase is budgeted longer-window observation.

- 2026-09-17 (longer-window cycle): treat Kalshi `market_lifecycle_v2` as an exchange-wide stream. Only frames naming a selected market/event may create observations; unrelated lifecycle traffic must not trigger re-scoring, and per-sid sequence validation remains strict.
- Rank matched candidates by observed provider event-refresh age before revalidating and watching them, because positional selection repeatedly chose the stalest matched event; record ranking and selection flags in every summary. Selection must not alter the 120s reference or 60s book gates.
- Make post-capture persistence JSON-safe and independent of the analysis pass so a serialization or analysis failure cannot require manual summary recovery, and infer nothing from a failed run.
- Keep freshness evidence separated by clock (source last-update, event refresh, feed aggregate, receipt) and publish observed advance intervals only as poll-cadence-bounded bounds, never as upstream update periods.
- Do not treat a sub-cent positive raw conditional edge (NFL YES +0.00232 against a 0.02/contract fee) as any form of opportunity; no market is approved, and settlement and account precision remain unresolved.

- 2026-09-17 (Cycle 9, Q1): the binding constraint on this universe is edge magnitude, not data freshness or sample size. The recorded strategy requires a raw edge of 0.055 (MLB, multiplier 0.5) to 0.065 (NFL/EPL/WTA) per $1 payout once fee, a 0.02 uncertainty floor, 0.005 latency, 0.005 adverse-selection, 0.01 model-risk and a 0.005 threshold are applied; the best fresh-reference raw edge ever observed is +0.00232, a shortfall factor near 28. Uniform observation of liquid pregame mainlines cannot close that gap, so further windows are not justified without a change of regime or of the allowance basis.
- Do not treat the largest apparent dislocations as evidence: the +0.0157 WTA NO and +0.0038 EPL YES "edges" occurred only in rows whose references were stale (zero fresh rows existed for those contracts). This is the artifact class the freshness gate exists to suppress and it strengthens, not weakens, the case for keeping it.
- Interpret provider clocks precisely: `observed_refresh_timestamp` is an observation clock (it advances on nearly every poll) while `source_timestamp` is the price-change clock. Of 534 gated poll-observations, 478 carried a price timestamp older than 120s and 422 older than 600s, concentrated in markets still hours from start. Keep the current 120s gate, report both clocks in every analysis, and propose any stricter price-clock policy in this log rather than applying it silently.
- The only untested regime for the current universe is the final minutes before start, which the earlier windows missed; run one bounded near-start probe before concluding on the taker framing.
- Kalshi documents a public `GET /markets/trades` endpoint (paginated, block trades flagged). Realised trade size and turnover may be measured from it read-only for liquidity evidence; displayed ladder size stays unreconciled until that is done.
- The authoritative Pinnacle rules page is now retrievable and retained (sha256 63d6432114be131dfbab98baf91f8777a98549221a59c288fa76916c3d8303fd). Its American Football abandonment rules (void under 55 minutes played and not completed within 12 hours; settle on the suspension score after 55 minutes) are not equivalent to Kalshi FOOTBALLSPREAD exchange-determined fair-price settlement. Record that provenance on the NFL mapping while keeping disposition UNRESOLVED, exceptional bound null and `validated: false`; unconditional scoring remains unapproved and no probability is invented.

- 2026-09-18 (Cycle 9, near-kickoff probe): retain Pinnacle `alternateLines` as first-class quotes. A sharp book migrates its main line as kickoff approaches, so the strike a Kalshi contract names often survives only as an alternate line. Only mirrored pairings at half-point strikes are emitted (home -p against away +p, or an identical total point on both sides), the main line is never duplicated, a half-quoted line is dropped whole, and each quote carries `line_source`/`main_line`/`main_line_supported` provenance. The provider publishes no per-line timestamp, so alternates inherit the market-level clock; that limitation is recorded, not hidden.
- Retract the earlier statement that no source move of at least one Kalshi tick had ever been observed. One had been observed and silently discarded: for NFL BUF -5.5 the saved 23:54:25Z snapshot shows a -0.01729 move (0.5000 -> 0.4827 BUF) against the 23:20:03Z main-line observation. Absence claims about source movement must not be made again without running `research/alt_line_coverage.py` first.
- A print is not an executable ask. Public `GET /markets/trades` prints bound venue repricing evidence (Kalshi traded NO at 0.5000-0.5100 in every minute from 23:41 to 00:17 after the sharp strike moved 1.73 cents), but the executable ask used in any edge calculation still comes from a synchronized book: +0.0073 raw at a 0.51 NO ask, +0.0173 at 0.50, against the 0.065 required NFL raw edge.
- Do not spend a window watching a market whose exact reference cannot be scored: selection must place a candidate inside the freshness policy or report the candidate as rejected with its reason. Watching a 2.4-hour-stale EPL total for 20 minutes produced 0 valid reference marks of 588 rows while the time-critical market was dropped for a pair our own parser had discarded.

- 2026-09-18 (Cycle 10, outcome calibration): outcome data cannot rescue the allowance stack
  on this universe. Twelve matched contract sides carry a valid pregame reference and none has
  settled; resolving a systematic fair-probability error of 0.02 needs about 2,401 settled
  sides (0.01: 9,604; 0.005: 38,416). Record the pending state explicitly and do not claim
  calibration evidence from an unsettled sample, do not shrink the uncertainty or model-risk
  allowances on the strength of a handful of outcomes, and do not treat a small settled sample
  as directional support.
- 2026-09-18 (Cycle 10, maker fee basis): read the maker fee from the primary fee schedule
  rather than inferring it. The documented formula is `round up(M x 0.0175 x C x P x (1-P))`
  with `M` defaulting to 0, so a maker fill costs a quarter of the taker fee at the same
  multiplier and maker fees are real for the mapped sports series (`quadratic_with_maker_fees`,
  enabled 2026-08-20). Per-series maker multipliers could not be read reliably from the
  schedule's two-column table, so bound the multiplier at 0 and at the series value and report
  both; never present a resting order as free without that evidence.
- 2026-09-18 (Cycle 10, passive fills): a print is evidence about the aggressor, so the maker
  fill question is measurable, not modellable, when print history exists. For the recovered
  NFL dislocation a resting NO buy at 0.50 would have filled 1,323 times for 323,404 contracts
  in the 20.6 pregame minutes after the move, with zero aggressive NO buyers at that price.
  This refutes "maker orders never fill" as the objection while leaving adverse selection
  unresolved in general; do not convert fill evidence into a fill-probability model.
- 2026-09-18 (Cycle 10, binding constraint): the framing is rejected on this universe for both
  entry modes, on economics rather than data quality. Taker entry fails on the fee alone;
  passive entry clears the fee and fills, but a 1.73-cent dislocation cannot pay a 4.5-cent
  allowance stack that would have to fall 61.6-71.3% to break even. Further observation of
  liquid pregame mainlines is not justified: the next phase must either find a family whose
  executable dislocations exceed roughly 4.9 cents, or produce settlement evidence at the
  sample sizes above. Keep every gate unchanged and no market approved.
- 2026-09-18 (Cycle 11 Q1, family screen): convert a family's venue spread into the staleness
  it must exhibit before its ask is cheap enough, `fair - mid >= R + spread/2`, and screen on
  that rather than on spread alone. Wide venue spreads raise the bar rather than lowering it:
  across 5,000 open markets in 49 series, the wide families (NFL props at 13-15 cents, cup
  games at 94 cents) need 8-52 cents of staleness and have no matched sharp source, while the
  tightest mainline families need about 5.4-5.9 cents and measured a largest sharp move of
  1.73 cents over ~43 market-hours. Treat unmatched series as untested, never as qualified,
  and do not launch a capture for a wide family until a sharp source match exists for it.
- 2026-09-18 (Cycle 11 Q1b, provider coverage): the wide families are not merely unmatched in
  our captures, they are unquotable by the provider we have. Pinnacle (via Owls) publishes
  full-game, first-half and first-quarter game markets and their alternate lines, but no
  player-prop family, and no second-half or second-quarter market. NFL receiving/rushing/
  passing-yard and anytime-touchdown Kalshi series are therefore closed until a different sharp
  source is licensed, and second-half/later-quarter series are closed at this provider by
  construction. Do not spend capture budget on a family whose proposition the provider does not
  price, and do not read that closure as evidence that the family is mispriced. The matched
  period families are the tight ones (first-half spread needs 7.2 cents of mid staleness,
  first-half total 5.9), so no capture is justified by structure alone.
- 2026-09-18 (fee multipliers, primary source): read the maker multiplier from the published
  fee table instead of inferring it, after validating the table's column alignment against live
  public series metadata (`KXBTCY` 0/0 and three sports series agree; `KXMLBGAME` differs only
  because the series' taker multiplier was lowered to 0.5 after the schedule's 2026-07-07
  effective date, with the event override still at 1). Consequences: `KXMLBGAME`'s maker
  multiplier is 1, so at the pregame 0.5 taker multiplier the maker fee is half the taker fee,
  not a quarter - the "maker is always 25% of taker" shortcut does not hold when the series'
  taker multiplier has been discounted. A series absent from the table keeps the published
  defaults and a *bounded* maker multiplier (taker 1; maker 0 unless the fee type indicates a
  maker leg), so `KXNFLSPREAD`'s maker fee stays a range and the conservative end is used. No
  gate, threshold or approval changes.
- 2026-09-18 (settlement, first measured evidence): the exceptional-payout path is real and is
  no longer an unbounded unknown. Over 1,000 settled markets / 362 events in the project's own
  series, four WTA events (4.0% of 100 scanned) settled as `result: "scalar"` at fair prices
  such as 0.82/0.18, while MLB games, NFL games and EPL totals recorded none in 100, 100 and 50
  events (rule-of-three 95% bounds of 3.0%, 3.0% and 6.0%). Treat settlement risk as
  league-specific and quantified rather than as a uniform rare tail: tennis cannot be scored
  with the binary formula without pricing a ~4% fair-price state, and the small-sample bounds
  on team sports do not license assuming zero. The provider-side comparison that exposes a
  venue/provider disagreement follows in the next entry, so mapping settlement dispositions
  stay UNRESOLVED and no market is approved.
- 2026-09-18 (settlement matching, both sides primary): the provider comparison is no longer
  missing. Pinnacle's retained rules resolve the tennis money line 0/1 when a set was
  completed and **void** it otherwise, void American Football game-period bets when a game is
  suspended under 55 minutes and resumed within 12 hours, and void uncompleted Soccer periods;
  Kalshi's observed payouts include a scalar fair price (4 of 100 WTA events) and its terms
  allow an exchange-determined fair price for suspended/abandoned/rescheduled games. The two
  payout functions therefore disagree in the same exceptional state, and because a void
  returns stake while a scalar pays the prevailing fair value, the sign depends on where fair
  value sat. The settlement-induced error term is bounded by the same order as the 0.045
  allowance stack (up to ~0.04 on the measured tennis rate), so tennis cannot be scored with
  the binary formula, team-sport bounds stay small-sample rather than zero, and settlement
  dispositions remain UNRESOLVED with no market approved. Evidence:
  `docs/evidence/kalshi_vs_pinnacle_settlement.md`.

- 2026-09-18 (discovery matching, correctness): a discovery proposal must be temporally
  consistent as well as semantically exact. `proposals()` was matching the same teams on
  different dates because it never compared the provider's scheduled start with the venue's
  occurrence time, and that produced a 3.7-cent "edge" out of two unrelated games - the largest
  apparent dislocation the project had ever recorded. Venue `occurrence_datetime` is the
  expected end of an event, not its start, so the rule is a bounded window (six hours, covering
  every observed start-to-occurrence offset) and an undated market fails closed. Review,
  approval, freshness, sequencing and settlement gates are unchanged; the correction makes
  discovery more conservative, and every board-census artifact written before commit `380e439`
  is invalid for families with more than one listed date.

- 2026-09-18 (census, population evidence): the first whole-board census - 24 polls, 256
  distinct matched contract sides in seven families, 226 scored under the 120s reference policy
  - found a best raw executable gap of 1.47 cents and **no side net positive** after its own
  taker fee and the recorded 0.040 cost allowances (0.045 including the required-edge
  threshold). One side (NFL moneyline Miami at a 0.11 ask) cleared
  its fee and still nets -3.66 cents, 2.7-3.7x short of the ~4.9-6.3 cent requirement depending
  on entry mode; that best case would need the cost allowances to fall 91.6% to break even,
  against the 61.6-71.3% the earlier single-market passive case required. Census rows stay
  DIAGNOSTIC_ONLY (unsequenced REST listing, proposal-grade
  mapping, settlement UNRESOLVED); a row that clears its fee triggers one strict capture, never
  an approval. Evidence: `data/derived/board_census.json`,
  `docs/agent_research/experiments/2026-09-18_board_census.md`.

- 2026-09-18 (signal validity, offline): the simultaneous reference-venue gap is not treated as
  a signal on this universe, and capture budget is not spent looking for a wider version of it.
  Over 42,726 forward pairs (216 census sides and four captured contracts) the venue mid was
  unchanged at 92.7%-99.4% of horizons; the mean movement *toward* the fresh reference was
  -0.008 to +0.024 cents per $1 payout against the recorded ~4.9-6.3 cent requirement; the
  largest convergent movement anywhere was one tick; and no pair reached either requirement.
  The top gap tercile was no more convergent than the rest, and at 60 seconds the venue moved
  away from the reference in 72% of the pairs that moved at all. This is a rejection path
  independent of fees and allowances: the gaps the pipeline measures are consistent with the
  reference lagging the venue rather than the venue lagging the reference. It does not lower any
  gate and does not change the fee, freshness, mapping, settlement or NO_TRADE rules. Evidence:
  `research/forward_information.py`, `data/derived/forward_information.json`,
  `docs/agent_research/experiments/2026-09-18_forward_information.md`.

- 2026-09-18 (model risk, offline): keep proportional de-vigging and the 0.01 model-risk
  allowance exactly as recorded, and record the favorite's price band as a diagnostic condition.
  Over 1,656 saved two-sided sharp quotes the spread across four distinct de-vig estimators
  (proportional, additive/Shin, power, logit-shift - additive and Shin are identical for two
  outcomes) is 0.19 cents at the median below a 0.7 favorite and 1.85-2.61 cents above it, so the
  allowance is conservative where the pipeline scores and too small at extreme prices, where the
  only fee-clearing census row's 1.34-cent edge was inside the estimator's own ambiguity. A
  candidate whose favorite is above 0.7 must show a raw edge larger than that band's method
  spread before the estimator can be excluded as its source. This adds a diagnostic, weakens no
  gate, and does not license lowering the allowance: the estimator spread is only a lower bound
  on model risk, since source bias is unmeasured without outcome evidence. Evidence:
  `research/devig_sensitivity.py`, `data/derived/devig_sensitivity.json`,
  `docs/agent_research/economics/2026-09-18_devig_method_sensitivity.md`.

- 2026-09-18 (fee rounding, primary source): account fee precision is closed as an open
  uncertainty and the cent-level fee model is kept as the conservative bound. The venue's
  fee-rounding documentation (retained `data/reference/kalshi_fee_rounding.md`, sha256
  `7591cf0fb277eaf8fac8aedaf1645e58b61dacb22b5fed20ba7d8ea9f76ffa22`, identical to the hash
  already recorded in `docs/evidence/kalshi_maker_fees_evidence.md`) documents trade fees rounded
  up to six decimals, balances aligned to $0.0001 for direct members and $0.01 for non-direct
  members, and a per-order fee accumulator whose rebate is capped so the net fee cannot go
  negative. Every path through that document leaves the modelled fee at or above the true one for
  the research quantity, so the rounding assumption can only be conservative; the account's
  membership class remains unknown and is handled by the conservative branch. Evidence:
  `docs/agent_research/economics/2026-09-18_account_fee_precision.md`.

- 2026-09-18 (red team, population negative): the negative is restated in its strongest and
  narrowest form, and the canonical emphasis is split. Independently recomputed from
  `data/derived/board_census_rows.jsonl`: of 226 scored contract sides exactly **one ever cleared
  its own fee**, **zero** cleared fee + 0.005 and **zero** cleared fee + 0.045, so the population
  negative does not depend on the contested 0.040 allowance stack - the fee alone rejects ~99.6%
  of matched sides, and the stack binds only the single fee-clearing side and the carried NFL
  alternate-line case. The censoring attack fails (the 3,138 policy-excluded rows carry the same
  small gaps, max +0.01473, none above fee + 0.005; the 30 never-scored sides are frozen EPL
  totals with the smallest edges in the record). Passive entry is now a population statement:
  the best fair-vs-bid gap is +0.02473 and zero of 226 sides reach +0.045, so a zero maker fee
  still leaves the best case 2.03 cents short. The one fee-clearing side is the *least*
  trustworthy row, not a lead: it sits at a ~0.877 favorite where the de-vig method spread is
  1.85-2.61 cents, larger than its entire 1.338-cent edge. Two scoping corrections are recorded:
  the negative is established for quiet, far-from-start windows (~100 matched side-hours, zero
  qualifying dislocations) and is **unestablished inside the pre-kickoff window**, where only
  2.14 side-hours and 10 sides (all MLB) were observed; and the decision stream carries no
  economic edge by construction (`raw_edge` is null in 21,802/21,802 capture rows), so the
  hold-to-settlement negative is conditional on normal binary settlement *and* the cost model.
  The forward-information result is evidence about a convergence strategy, not independent
  corroboration of hold-to-settlement. Next observation budget goes to an in-slate (within six
  hours of start) census, where rows were 69% scoreable versus 12% beyond six hours. No gate,
  threshold or allowance changed. Evidence:
  `docs/agent_research/red_team/2026-09-18_population_negative_challenge.md`.
- 2026-09-18 (first settlement): the calibration path is live and must stay descriptive. The
  first settled matched contract (`KXMLBGAME-26SEP171915PHINYM-NYM`, result `no`) scored two
  complementary sides from one reference 304 seconds before start, where our fair 0.5372 sat
  against a venue 0.53/0.54. Brier 0.2886 and log loss 0.7704 at n=1 contract are reported as a
  measurement, never as directional evidence: the power floor (about 2,401 settled sides for a
  0.02 error) is unchanged, no allowance moves, and no market is approved.
- 2026-09-18 (settlement state): a market that settles at an exchange-determined fair price has
  finished; only the binary formula cannot score it. `research/outcome_calibration.py` now
  distinguishes BINARY / EXCEPTIONAL / PENDING instead of reporting a `scalar` settlement as
  PENDING_SETTLEMENT forever. Exceptional settlements are recorded with their payout and counted
  separately, because silently mislabelling a finished contract as unresolved would hide the
  project's only measured exceptional-settlement evidence. Tennis stays unscorable under the
  binary formula.
- 2026-09-18 (population tier decomposition, independently reproduced): the claim that the fee
  alone carries the rejection was re-derived directly from `data/derived/board_census_rows.jsonl`
  by taking each distinct contract side's best raw edge against its own modeled fee. 256 sides:
  **1 cleared its fee, 0 cleared fee + 0.005, 0 cleared fee + 0.045**. The single clearing side
  nets -0.0053 against its fee before any allowance, so the rejection does not depend on the
  contested allowance stack. Do not restate the rejection as "the allowance stack is binding" at
  population scale; the fee is.

- 2026-09-18 (first settlement, parent verification): the first settled matched contract's
  calibration numbers were recomputed by the parent from `data/derived/settlement_calibration.json`
  and agree to every recorded digit - `KXMLBGAME-26SEP171915PHINYM-NYM` settled `no`, scored
  against the pregame reference at T-304s, Brier 0.28857541 and log loss 0.77044334 against the
  climatology baselines 0.25 and 0.69314718. One settled contract is two complementary sides, not
  two trials, and both are *worse* than climatology in this sample, so no calibration conclusion
  may be drawn in either direction; the entry exists to prove the settlement -> score path runs,
  and the recorded power statement (2,401 sides for a 0.02 error) still governs.

- 2026-09-18 (frontend contract reconciliation, SillySportsDash R-1…R-8): R-1 (embedded
  event/market) and R-2 (latest observation) were already satisfied and are ACCEPTED without
  change. R-3 is ACCEPTED with a flat representation (`best_probability_edge`,
  `best_expected_return`, new `best_observed_at`) instead of the proposed nested object; R-4 is
  ACCEPTED with a new backend-authored `status_reason` while the `status` enum stays
  authoritative; R-5 is ACCEPTED with `schema_version`, `data_environment` and `last_ingest_at`
  per source; R-6 is ACCEPTED for the aggregate window (`since`/`until`) and explicit bucket
  boundaries (`bucket_end`, `incremental_net_pnl`) but REPLACED on names — the frontend maps to
  `realized_net_pnl`/`total_staked`/`realized_return_fraction` rather than the backend renaming
  its financial fields; R-7 is REPLACED: `selection` stays the canonical token and display is
  served by the new backend-computed `selection_label`, with `period` remaining a backend enum
  rather than the illustrative `"full"`; R-8 is ACCEPTED as an explicit guarantee — opportunity
  history never contains census observations, and the census is served only under
  `/api/v1/markets/{id}/observations`. No request was allowed to redefine a quantitative
  concept, and the frontend never recomputes edge, EV or P&L.

- 2026-09-18 (frontend integration closure): `PerformanceSummaryDTO.since`/`until` remain
  nullable; the frontend widened its DTOs rather than asking the backend to invent an empty-ledger
  window. `scripts/export_examples.py` now emits the active multi-observation timeline as
  `opportunity_observations.json`, and SillySportsDash loads `/opportunities/{id}/observations`
  through a server-side proxy when a row expands. `research/contract_conformance.py` reports 127
  matched fields, 0 drift and 0 nullability risks.

- 2026-12-01 (owner): add Novig and ProphetX as **paper-only** venues and a $1 best-venue
  paper strategy `ssd-paper-ev-best` 1.0.0 beside the unchanged Kalshi-only `ssd-paper-ev`
  2.5.0. Decisions: Novig key follows the Kalshi pattern (executor only, GET reads of results);
  ProphetX fixtures only until a key, a published fee rate and a results source exist; Kalshi at
  $1 uses whole contracts; `EXECUTION_MODE` stays `gated-live` (only tripwires added). Verified
  facts and open gaps: `docs/VENUE_VERIFICATION_NOVIG_PROPHETX.md`. Everything is off by default.

- 2026-12-05 (owner): stop storing unchanged repeats. The runner re-reads every quote once a
  minute; with NCAAB on three books a Saturday slate wrote 40-66k observations an hour, and in a
  production hour (60,000 rows) only ~46% differed from the side's previous stored quote or had
  to be kept. The runner (`skip_unchanged=True`; every other caller unchanged) now skips a row
  whose quote fields match the side's last stored observation, except: robust fair above the
  ask (every paper strategy needs robust - ask - fee > 0, so each entry keeps its own
  observation), the last 30 min before the start (closing-line resolution), and a 5-min
  heartbeat (the /system ingest check goes critical at 10 min). A skipped row's outcome is
  `unchanged` and points at the stored quote it repeats (paper maker confirmations). History is
  untouched; offline studies (maker simulation, lag study) must read gaps as "unchanged".

- 2026-12-07 (owner): closing-line value was negative in every entry-edge bucket (240 closed
  games: -0.59c ± 0.20c under 0.5c, -0.72c ± 0.38c at 0.5-1c, +0.21c ± 1.41c at 1c or more),
  and the fair value moved against entries more the larger the edge (-0.7c, -1.1c, -2.6c).
  Decisions: paper rules unchanged apart from the 3-day start window, so the report keeps
  collecting every edge size; real money alone needs 0.5c (`LIVE_MIN_EV_PER_CONTRACT`); a
  research paper strategy `ssd-paper-lead` 1.0.0 (`nfr.paper_lead`) tests whether gaps that
  open because Pinnacle moved (the book stayed put) beat the close, against gaps that open
  because the book moved first. Paper only: `nfr.safety.live_mirror_strategy` can select only
  `ssd-paper-ev-best`. The owner then chose seven more research strategies
  (`nfr.paper_research`: steam, persist, fresh, late, early, mid, major); not built: follow the
  book (next), blended fair value, main lines only, deep books only. Evaluation rule fixed before
  any result: no research strategy is considered for real money before about 100 closed games
  and closing-line value above zero by more than two standard errors, judged against the
  number of strategies tried (eight).

## 2026-12-08: invalid bets out of every view; data audit; memory kills

- Owner: "Fix the edge held two scans and remove the invalid bets. Ensure all strategies are only
  tracking valid bets and ensure the data is not poisoned from any earlier bugs." Repository rule
  (never delete results): invalid trades are flagged and excluded from every figure, not deleted.
- Audit of all 703 paper trades (read-only, 2026-12-08): 22 already flagged (9 withdrawn
  reference lines, 13 stale maker fills); one new: a wrong-game match (NCAAB game priced against
  an NBA contract), fixed at the matcher. No entry at or after the start, no Pinnacle quote over
  120 s, no settlement inconsistency, no duplicate position; every other Kalshi, Novig and
  ProphetX trade's Kalshi series and date agree with its game (14 venue trades carry no Kalshi
  key to compare). The recorded fair (proportional) differs from the robust fair behind the
  edge by design, not a bug.
- Memory kills: the daily mapping audit (not the runner) grew to ~800 MB; capped and trimmed. A
  memory kill is now an event with a time and a process on the System page.

## 2026-12-08: research strategies no-longshot and pct; best bet per game

- Owner: "Add the skip under 30c research strategy, do not tighten the actual betting logic, just
  a new research strategy. Add another research strategy that uses a percentage minimum instead
  of our blanket minimum." Built as `ssd-paper-no-longshot` (price >= 30c) and `ssd-paper-pct`
  (expected profit >= 1% of the price; 0.5c at 50c). Real money unchanged. Ten research
  strategies now; the evaluation rule is judged against ten.
- Valid taker + best-venue bets by price (474): under 30c -1.58c +- 0.26 per contract to the close
  (18 games), 30-45c -0.32, 45-55c -0.65, 55-70c -0.48, 70c+ -1.04 (13 games).
- Best bet per game: within a scan best-venue already ranks every qualifying bet on a game (all
  markets and books) by profit on the $10 stake. Across scans it is first-come: after 88% of 227
  best-venue bets a larger per-contract edge appeared later on the same game (62% by 0.5c+;
  hindsight maximum, so an upper bound). Closing-line value improved the nearer the entry was to
  the start: 24 h+ -0.84c, 6-24 h -0.70c, 1-6 h -0.43c, last hour -0.11c (median entry 16 h out).
- Owner chose option 1 ("commit late"): built as research strategy `ssd-paper-within6h` (no bet
  on a game until 6 h before its start). Eleven research strategies; the evaluation rule is
  judged against eleven.

## 2026-12-08: research backfill (replay) and closing-line audit

- Owner: "Backfill all research strategies with our available data as possible. Ensure invalid
  data or extreme (assuming incorrect) outliers are not included and do not skew the data. Do a
  thorough audit/review of the data/research strategies to ensure accurate CLV."
- Backfill: every scan's rows are saved, so each strategy is replayed through the production
  code rather than re-cut from past bets. Validated against reality: best-venue replayed 224
  games vs 230 real, 183 identical bets at the same scan; identical bets' closes agree to 0.14c.
  9,729 scans from 2026-12-01 08:00 to 2026-12-08 17:27 (earlier rows: older pricer, pre-fix);
  gaps over 10 min: 12-01 15:18-18:14,
  12-01 21:14-12-02 02:21 (disk-full incident), 12-02 14:36-15:14, 12-05 05:58-06:50,
  12-08 06:30-06:50.
- Invalid data: the replay applies the integrity flags (one wrong-game entry excluded) and the
  new 15c close-move screen (no close excluded). Outliers do not drive any figure: trimming 2.5%
  of games from each end moves every strategy by 0.05c or less.
- CLV audit findings: (1) closes are read 0.2-0.9 min before the start; (2) a spread or total
  close past the validated conversion range is unscorable, and those are mostly lines that moved
  against the trade (live 21 of 25, replay 16 of 20 unique bets): the figure is slightly
  optimistic, so the replay reports a bounded sensitivity; (3) the robust fair takes the least
  favourable de-vig at the close as at the entry, which scores 0.1-0.3c below the proportional
  de-vig on average (up to ~1c on lopsided moneylines): conservative by design, both are shown.
- Result (replay, closed games, CLV per contract +- SE): best-venue -0.53 +- 0.25 (177; -0.70
  with unscorable closes at their bound), steam +0.39 +- 0.32 (60; 1.2 SE, not evidence after
  eleven tries), late -0.22 +- 0.12 (145), lead -0.29 +- 0.22 (159), within6h -0.71 +- 0.18 (188);
  every other strategy -0.45 to -0.78.

