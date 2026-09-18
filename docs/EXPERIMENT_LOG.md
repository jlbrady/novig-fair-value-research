# Experiment log

## E003 — Kalshi offline pivot (2026-09-17)

Hypothesis: the same deterministic external fair-value research pipeline can measure Kalshi books with explicit contract semantics and fee costs.

Dataset/universe/date: synthetic NFL full-game moneyline/half-point spread regression scenarios, receipt times 2026-09-17. No real Kalshi sample or source timestamps.

Method: explicit synthetic reviewed YES proposition/rules hash, aggregated dollar/fractional-contract snapshot/deltas, subscription sequence checks, signed request verification and conservative fee/risk gates. Existing source-first/follows-later, repriced, stale, mapping rejection, disagreement, disconnect, lifecycle/suspension, illegal price and missing snapshot scenarios now use Kalshi wire semantics.

Assumptions/artifacts: engineered rules/prices/depth/times and fee approval; no true latency, queue, fill or independent sample. Fixture approvals must never become live mappings.

Metrics/results: tests verify RSA signature with public key, query omission, fixed-point arithmetic, repeated/gapped sequence invalidation, negative-size rejection, rules changes, legal price ranges, nonzero pregame fees, unknown fee types, source freshness/correlation and raw/error persistence. Generated INITIAL_RESEARCH_REPORT.md reports regression observation counts only.

Interpretation/red team: offline functionality is not economic evidence; NO may not correspond to away-win, exact settlement rules may differ, selected fee multipliers/rounding may differ and displayed liquidity may vanish. Previous venue metrics do not apply.

Decision/next: adopt Kalshi as the sole active destination; validate public series/rules and authenticated WS continuity before any forward-movement study. Costs: no paid API/data/cloud purchase or live trade.

Validation: 64 tests passed; Ruff lint/format, package dependency check, persisted Owls/Kalshi replay and local Docker build/help smoke passed. No cloud deployment or paid usage occurred.

## E004 — First live integration validation

Signed Kalshi read and 20-second WS snapshot succeeded; one Owls snapshot returned 16 NFL spread quotes. Zero book deltas observed. Full terms revealed exceptional fair-price settlement requiring payout modeling before mapping approval. All approval gates remain closed. See LIVE_INTEGRATION_AUDIT.md. No orders, subscription changes or paid infrastructure purchases.

## E005 — Settlement bounds and bounded overlap audit

Hypothesis: exact main-line cross-provider proposals exist, but valid economic signals require settlement and timestamp evidence. Dataset: recorded public KXNFLSPREAD pages plus one additional Owls NFL snapshot, 2026-09-17. Method: bounded pagination, explicit diagnostic aliases/thresholds, provenance-checked settlement review, worst-case expected-payout bounds. Results: 415 markets/16 events, eight unapproved proposals, all 16 source quotes fail timestamp policy. 82 regression tests pass. Full provider rules unavailable from the official page (451), no evidenced exceptional bound. No eligible joint sample or trades. Assumptions, red-team concerns, costs and decision are in CURRENT_CYCLE_REPORT.md; next task is source timestamp semantics/event-level freshness.

Owls three-query follow-up: stable prices and quote timestamps with advancing aggregate feed time; event refreshedAt/seenAt remained unchanged and event refresh ages were 65–86 seconds. See docs/OWLS_FRESHNESS_PROBE.md. Distinguish price-change age from event-refresh/feed age; no freshness gate was relaxed and no new live mapping approved.

## E006 — Multisport real joint capture

Hypothesis: exact normal-market matching can support fee-adjusted conditional research across active sports. Dataset: 2026-09-17, five selected contracts in NFL/MLB/EPL/WTA, about 47 seconds successful capture. Method: explicit profiles/aliases, exact source main line, milestone start, selected-event fee histories, shared-sid snapshots/deltas, full-input deterministic replay. First attempt failed on incorrect market-local sequence assumptions; fixed and preserved. Successful sample: five snapshots, 92 deltas, zero sequence errors, 850 observations and 850 exact decision replays. All conditional net edges negative and event-refresh policy failed throughout; zero candidates, no fills/trades. Red team: short/clustered sample, conditional settlement, unconfirmed event-refresh semantics/account precision. Decision: longer bounded observational capture/episode markouts, no demo yet. Costs/limitations and detailed evidence: MULTISPORT_RESEARCH_REPORT.md.

## E007 — Offline episode and forward-price diagnostics

Hypothesis: existing full-input captures support deterministic clustered-state and receipt-time forward diagnostics without future backfill. Existing successful five-contract capture only; zero requests. 850 exact replays, 43 consecutive economic states across ten sides, zero candidate episodes. Of 215 requested marks, 137 capture-end censored and 78 valid bid movements all zero; zero reference marks due to stale data. Economic interpretation remains inconclusive, not a provider or alpha rejection. 98 tests/lint/format pass. Method, assumptions, artifacts, red-team objections and next longer-window experiment: OBSERVATION_ANALYSIS_REPORT.md.

## E008 — Longer-window observation and first fresh-reference measurement

Hypothesis: bounded longer observation with freshness-first matched selection can produce valid reference marks and reveal whether Kalshi ever dislocates beyond fees. Dataset: four receipt-timed windows on 2026-09-17 (22:21 3-minute positional-selection capture; 23:02 aborted; 23:04 5.6-minute and 23:11 10-minute freshness-first captures), exact MLB/NFL mappings revalidated per run. Method: revalidate dated mappings, rank candidates by observed Owls event-refresh age, one shared orderbook subscription, receipt-time as-of marks with no backfill, raw-frame ladder replay, full-input decision replay. Findings: Kalshi `market_lifecycle_v2` is exchange-wide (2,337 unrelated frames in 54s) and previously consumed the observation budget; scoring is now filtered to selected markets. Event-refresh stamps advance (46–63s observed intervals bounded by poll cadence) and MLB moneylines changed price. The 23:04 and 23:11 windows produced 990/1,566 and 1,326/2,926 fresh-reference rows with **2,329 valid reference marks (first in project)** and 0 candidate episodes. Reference movement was 1,249 exact zeros plus one ±0.00232 Pinnacle move (NFL BUF −5.5 −106 → −105) that produced no Kalshi top-of-book change, while the MLB CWS/DET market repriced 69 times by one cent. Maximum raw conditional edge +0.00232 vs 0.01–0.02/contract fees; conditional net edge stayed −0.048 to −0.072. The public Owls reference does not document the per-event `refreshedAt` field used as the research freshness basis. 107 tests pass; all decision replays and raw-frame reconstructions matched. Red team: refresh-age selection overstates freshness versus random sampling; one sub-tick raw edge is not tradable evidence; settlement/account precision unresolved. Costs: read-only, 27 Kalshi REST + 50 Owls requests this session, no purchases or trades. Detail: docs/LONGER_WINDOW_OBSERVATION_REPORT.md.

## E009 — Cycle 9 feasibility: magnitude bound on the taker framing

Hypothesis: with fresh references, Kalshi mainlines might show executable dislocations once the observation program was properly instrumented. Dataset: all saved captures and normalised Owls quotes; zero external requests for Q1. Method: `research/cycle9_feasibility.py` computes the required raw edge per side from the recorded strategy (fee + uncertainty + latency + adverse + model risk + threshold), the best observed raw edge, the two-clock freshness cross-tab by time-to-start, and source-change responsiveness from receipt-timed rows. Results: required raw edge is 0.055 (MLB, multiplier 0.5) and 0.065 (NFL/EPL/WTA); best fresh-reference raw edge ever observed is +0.00232; median shortfall factor ~28. The largest apparent edges (+0.0157 WTA NO, +0.0038 EPL YES) came exclusively from stale-reference rows (0 fresh rows for those contracts), so they are artifacts rather than evidence. Two-clock: of 534 gated poll-observations, 478 (89.5%) carried a price timestamp older than 120s and 422 (79%) older than 600s, concentrated in markets >=3h from start (346/384) but present near start too (52/118 within 1h). Responsiveness: 4 source-change events (2 NFL events x 2 sides, all ~0.23c probability) produced zero Kalshi top-of-book changes within 300s; the sample has no >=1-tick move, so lead/lag remains untested. Q3: Kalshi documents a public `GET /markets/trades` endpoint (paginated, block trades flagged) for realised size/turnover evidence; the authoritative Pinnacle rules page is now retrievable (200, sha256 63d6432114be131dfbab98baf91f8777a98549221a59c288fa76916c3d8303fd) and its American Football abandonment rules are not equivalent to Kalshi FOOTBALLSPREAD exchange-determined fair-price settlement, so the NFL settlement review now records provenance while keeping disposition UNRESOLVED, no probability bound and `validated: false`. 108 tests pass. Decision and next step: docs/CYCLE9_FEASIBILITY_REPORT.md.

## E010 — Near-kickoff window, alternate-line coverage, and post-move response

Hypothesis: a bounded window across an NFL kickoff would finally sample a sharp source move of at least one Kalshi tick and make Kalshi's response measurable. Dataset: 20-minute window 2026-09-17T23:54:25-2026-09-18T00:14:25Z (30 Owls, 5 Kalshi REST, 590 rows, 1 snapshot + 58 deltas, 7,675 exchange-wide lifecycle frames, 0 book errors, 0 replay mismatches); every saved Owls payload replayed with zero requests; 4,000 public Kalshi prints. Method: freshness-first selection with `--prefer-fresh --max-markets=1`; production normalizer replayed over saved payloads (`research/alt_line_coverage.py`); public `GET /markets/trades` for the matched ticker (`research/post_move_response.py`). Findings: (1) selection watched a 2-day-out EPL total with an 8,764s refresh age and produced **0 valid reference marks of 588 rows**, because the NFL candidate's exact source pair was reported absent - a selection defect, not provider staleness. (2) That absence was our own parsing gap: at 23:54:25 Pinnacle's main DET@BUF spread was BUF -5 / DET +5 (-104/-106) and the -5.5 strike existed only in `alternateLines` (BUF -5.5 +102, DET +5.5 -113, de-vig 0.4827), with the event only 30.6s old by its refresh clock. Coverage replay: 32 NFL-strike snapshots, 31 via main line, **1 alternate-only**; 39 EPL snapshots, all main, 0 moves. (3) The alternate-only snapshot carried the project's **first measured >=1-tick source move: -0.01729** (BUF 0.5000 -> 0.4827, NO 0.5000 -> 0.5173) between 23:20:03 and 23:54:25, so the earlier claim that no >=1-tick move had ever been observed is falsified and was instrumentation-caused. (4) Kalshi printed NO at 0.5000-0.5100 in every one-minute bucket 23:41-00:17 and did not follow; with the last synchronized book (NO ask 0.51) the raw edge is +0.0073 to +0.0173 against the 0.065 required NFL raw edge (3.8x-8.9x short) with conditional net edge about -0.055. Red team: prints are not book state and the 0.51 ask is carried from 23:20:59; one observed move is one sample; alternate lines carry only the market-level clock, so per-line staleness is unmeasured; posted ladder depth remains unreconciled with realised prints. 130 tests pass. Detail: docs/CYCLE9_FEASIBILITY_REPORT.md.

## E011 — Cycle 10: outcome power, maker fee basis, and measured passive fills

Hypothesis: one of the two escapes from the Cycle 9 rejection — outcome calibration of the
0.045 allowance stack, or passive/maker entry changing the fee arithmetic — can restore a
viable framing on this universe. Dataset: all saved captures, prints and derived artifacts;
six unauthenticated public `GET /markets/{ticker}` reads; the retained primary fee schedule
(`data/reference/kalshi_fee_schedule.pdf`, effective 2026-07-07, sha256
c326a69f596a11e8f8be2620402d39a8d4823920c21cc97c93a114d862699601) and the public
`GET /series/{ticker}` metadata. Zero paid usage.

Method: `research/outcome_calibration.py` joins the last valid pregame fair probability per
matched contract side to authoritative settlement state; `research/maker_arithmetic.py` and
`research/passive_fill_measurement.py` bound the maker fee and compute the required raw edge
under maker multipliers 0, 0.5 and the series value; the passive fill question is answered
from public prints by taker side rather than a model.

Results: (1) No mapped contract has settled. Twelve contract sides carry a valid pregame
reference; detecting a systematic error of 0.02 needs about 2,401 settled sides, 0.01 about
9,604 and 0.005 about 38,416, so outcome calibration cannot revise the allowance stack on any
practical horizon. (2) The scoreable fee schedule documents
`fees = round up(M x 0.0175 x C x P x (1-P))` for makers with `M` defaulting to 0, i.e. a
quarter of the taker fee at equal multiplier; maker fees were enabled 2026-08-20 and all
mapped sports series report `quadratic_with_maker_fees`. (3) For the recovered 1.729-cent NFL
dislocation, passive NO at 0.50 nets +1.29 cents per contract at the conservative maker fee
and +1.73 at zero fee — the fee is not the obstacle — but the 0.045 allowance stack leaves
-3.21 to -2.77 cents and would have to fall 61.6% (zero-fee bound) to 71.3%
(series-multiplier bound) to break even. (4) The fill objection is refuted for this case:
1,323 pregame prints (323,404 contracts) at NO 0.50 or better had the taker on the YES side,
which is exactly what fills a resting NO buy, and zero prints had an aggressive NO buyer at
that price. (5) `research/refresh_price_coupling.py` shows price changes and provider refresh
advances are coupled (0 of 6,237 consecutive poll pairs had a price change with a frozen
refresh clock), so selection now watches near-term markets while scoring freshness stays at
120s. 164 tests pass. Red team: the dislocation rests on one alternate-line observation
carried forward across the fill window; per-series maker multipliers could not be read from
the fee schedule's two-column table so the fee is bounded, not known; settlement,
account precision and `refreshedAt` semantics remain unresolved. Interpretation and the
next-phase requirement: docs/CYCLE10_REPORT.md.

## E012 — Cycle 11 Q1: structural family screen (does any family have an advantage?)

Hypothesis: some other Kalshi market family - player props, minor leagues, thin series -
might host executable dislocations above the recorded requirement, making the Cycle 10
rejection a statement about the scanned universe rather than the venue. Dataset: 5,000 open
markets closing within seven days, fetched through five bounded unauthenticated `GET /markets`
pages with raw persistence before parsing, plus saved artifacts. Five public requests, no
paid usage.

Method: `research/family_screen.py` aggregates per series the tick structure, two-sidedness,
median spread, displayed depth, volume and open interest, then converts the median spread
into the *staleness* a family's mid must show for its ask to be cheap enough to buy. For a
two-sided book with mid `m` and spread `s`, buying at the ask is worth the requirement `R`
only when `fair - m >= R + s/2`, so a wide venue spread raises the bar.

Results: 49 series scanned. 24 cannot qualify on structure (no two-sided book, or a spread
below the requirement); 25 are wide but have no matched sharp source. The wide families are
exactly the illiquid ones - NFL receiving/rushing yards at a 13-cent median spread, second-half
spreads at 15 cents, minor-league and cup games at up to 94 cents - and they need 8 to 52
cents of mid staleness to become buyable. The tightest families (1-2 cent spreads, e.g.
`KXNFLSPREAD`, `KXNFLTOTAL`) need about 5.4-5.9 cents; the only family ever matched and scored
measured a largest sharp move of 1.73 cents across roughly 43 observed market-hours. No scanned
family therefore has a structural advantage, and none that is wide has a matched sharp source;
the families that can be scored are the ones whose measured staleness is smallest. 178 tests
pass. Red team: spread is a venue-structure statistic, not evidence of a mispricing; a wide
spread is necessary for a large ask-side gap but not sufficient, and unmatched series remain
untested rather than qualified. Artifact: `data/derived/family_screen.json`.

## E014 — Cycle 11 Q1b: the provider does not quote the wide families

Hypothesis: the wide Kalshi families identified by the screen are still testable because the
sharp provider prices the same propositions, so the screen's "no matched source" label might
be an artefact of never having looked. Dataset: one realtime poll per sport for NFL, MLB, NBA,
NHL, EPL and ATP (six bounded read-only Owls requests, raw persisted), plus the series
mapping. Method: `research/provider_market_coverage.py` collapses each provider market key
(`special_<event>_<family>_<period>_...`, plus alternate-line suffixes) into a family and a
period, then asks whether the family/period a wide Kalshi series needs exists anywhere.

Results: NFL player props (`player_receiving_yards`, `player_rushing_yards`,
`player_passing_yards`, `player_anytime_touchdown`) are **absent** - the provider publishes no
player-prop family at all, so those families are closed until a different sharp source is
licensed. Later-period markets are also closed: the provider publishes full game (`p0`), first
half (`p1`) and first quarter (`p3`) only, so a second-half or second-quarter Kalshi market has
no counterpart to match even in principle. The matched families are the tight ones
(`KXNFL1HSPREAD` at a 4.5-cent median spread needs 7.2 cents of staleness, `KXNFL1HTOTAL` at 2
cents needs 5.9). NBA, NHL and EPL returned zero events in this poll, so their absence is
unmeasured rather than established. No scanned family is simultaneously wide and
source-matched, so a bounded capture is not justified by structure. 182 tests pass. Red team:
one poll per sport is a coverage snapshot, not a licence catalogue, and the family/period
mapping is inferred from key naming; both limitations are recorded in the artifact rather than
converted into a positive claim. Artifact: `data/derived/provider_market_coverage.json`.

## E015 — Per-series fee multipliers read from the published schedule

Hypothesis: the maker multiplier for a matched series can be read from the venue's own fee
table rather than bounded by inference. Dataset: the retained fee schedule PDF (effective
2026-07-07, sha256 `c326a69f...`), plus seven bounded public `GET /series/{ticker}` reads.
Method: `research/fee_multiplier_table.py` extracts the `Non-Standard Fees` table (79 series
rows, including rows whose description wraps onto preceding lines) and cross-checks its taker
column against live public metadata. Results: the schedule's taker column agrees with the live
API on four of five listed series checked, including the discriminating `KXBTCY` row (0/0 in
both), so the same row's maker column is read rather than inferred. `KXMLBGAME` is the single
disagreement and it is a schedule-age artefact, not a parsing error: the table publishes 1/1
while the series now reports a 0.5 taker multiplier with an event override of 1 effective at
start. `KXNFLSPREAD` and `KXEPLTOTAL` are absent from the table, so they keep the published
defaults (taker 1; maker 0 unless the fee type indicates a maker leg) and are reported as a
bound, not a value. Red team: the table's columns come from a layout-preserving text
extraction, so column alignment is validated by the independent API cross-check rather than
assumed, and an unlisted series stays unresolved between the two defensible readings instead of
being quoted as free. Artifact: `data/derived/fee_multiplier_table.json`.

## E016 — Exceptional settlement measured from the venue's own settled history

Hypothesis: the exceptional fair-price settlement path is real but rare enough that a
conservative binary comparison is safe. Dataset: `GET /historical/markets` (public,
paginated) for the five series the project trades, 11 bounded requests, live/historical
boundary from `GET /historical/cutoff` (2026-07-19). Method:
`research/settlement_history.py` classifies each settled market by its recorded payout -
`BINARY` for a full 0/1 with a yes/no result, `EXCEPTIONAL` for anything else - and
aggregates at the level of settled *events*, because a market and its complementary side are
one observation.

Results: 1,000 settled markets / 362 events. **Exceptional settlement is not hypothetical.**
Eight markets in `KXWTAMATCH` - four events - settled as `result: "scalar"` at fair prices
0.82/0.18, 0.44/0.56 and 0.37/0.63, i.e. 4.0% of the 100 WTA events scanned. MLB games,
NFL games and EPL totals recorded none in 100, 100 and 50 events respectively, giving
rule-of-three 95% upper bounds of 3.0%, 3.0% and 6.0%; the NFL spread sample covered only 12
events, so its bound is a weak 25%. An earlier version of the classifier called a
push/`scalar` payout "unsettled" and an empty `expiration_value` an exception, which
mislabelled 166 settled NFL games; the payout field is the signal and the empty
`expiration_value` is a completeness gap. Red team: the historical tier ends 2026-07-19, the
series are unbalanced, and a venue/provider disagreement on the same game is still invisible
from Kalshi data alone, so this bounds the venue's payout behaviour rather than closing the
provider-comparison gap. Artifact: `data/derived/settlement_history.json`.

## E017 — Cycle 12a: a 55-minute MLB moneyline window, and a cross-date defect in discovery proposals

Hypothesis: the near-kickoff MLB moneyline (taker multiplier 0.5, so the fee hurdle is halved)
is a better taker venue than NFL spreads, and a longer policy-correct capture will show
whether the sharp price moves while the reference is inside the 120s window.

Dataset: `KXMLBGAME-26SEP172138MINLAA-LAA`, 2026-09-18T00:32:37Z-01:27:37Z (3300s, 30s
polling, one WebSocket, <=130 Owls and <=30 Kalshi REST attempts), selected by the corrected
policy (exact pair present, inside the three-hour pregame window). 5,288 decision rows, zero
errors, `data/derived/latest_longer_window.json`.

Results: 464 valid reference marks and 880 fresh-reference rows; the provider price changed
three times but **no in-policy reference movement** (max_abs_reference_movement 0), because
every change landed while the event-refresh clock was beyond the 120s policy. The Kalshi book
moved 419 times across 3,551 valid bid marks. Largest raw conditional edge +0.00293, largest
conditional net edge -0.0471, zero candidate episodes. Interpretation: on this contract the
venue is not slow relative to the sharp price; the sharp price simply did not move while its
reference was fresh enough to score. Red team: one contract, one hour, and a fresh-reference
mark is not an executable fill; the three out-of-policy source changes are recorded but cannot
be scored.

Re-running the responsiveness helper over the captured rows
(`research/cycle9_feasibility.py::responsiveness`, per-side events) gives the project's first
measured *venue response* to a sharp move: two distinct source price changes in the window, at
01:00:42Z (NO -110 -> -109) and 01:12:39Z (NO -109 -> -107, de-vigged NO probability 0.48822
-> 0.49293), and the second was followed by Kalshi's NO ask moving 0.50 -> 0.49 after **65.3
seconds**. The venue therefore captured one tick of a 0.47-cent probability move in about a
minute, leaving a residual raw edge of +0.00293 against the 0.055 required - the same shortfall
class as every other window, now measured as a lead/lag pair rather than inferred. The markout
table reports no nonzero reference movement because its origins and as-of rows must both carry
an in-policy reference and the changed values sit between two stale stretches; that is a
horizon-coverage limitation of the markout, not evidence that the reference did not move.

Found while validating the board census (see E018): the discovery matcher compared aliases,
participant sets, strikes and rule text but **never the date**, so the provider event for the
2026-09-18T01:38Z Minnesota-Los Angeles game was matched to the 2026-09-20 Kalshi market for
the same teams. That false pair produced a 3.7-cent raw edge, the largest the project had ever
recorded, and it was an artifact of two unrelated games. Venue `occurrence_datetime` is the
expected *end* of an event (03:15Z for a 00:15Z kickoff, 04:38Z for a 01:38Z first pitch), so
`proposals()` now drops any candidate whose occurrence time is missing or more than six hours
from the provider's scheduled start, and fails closed on an undated market. Board-census
artifacts written before commit `380e439` are invalid for any family with more than one listed
date and must not be quoted. 215 tests pass; lint and format clean.

## E018 — Cycle 12b: the board census (population distribution of executable dislocation)

Hypothesis: the project's negative is a statement about the markets it happened to watch, not
about the venue. If any mappable family hosts executable gaps above the recorded requirement,
a population-level census across the whole provider board should find it.

Dataset: 24 polls, 01:21:17Z-01:46:11Z on 2026-09-18 - 120 provider board reads and 192 public
venue listing reads (budget 300/300, zero errors), producing 5,872 contract-side rows. Method:
`research/board_census.py` polls the whole board once per league (NFL, MLB, EPL, WTA, ATP), joins
it to Kalshi's open listings for eight series through the production proposal matcher and the
production de-vig, then records the executable ask, the fresh fair value, the modeled taker fee
on the verified schedule formula and the recorded cost allowances (0.040; 0.045 including the
required-net-edge threshold). Every row is labelled
`DIAGNOSTIC_ONLY`: the venue side is an unsequenced REST listing, the mapping is a proposal
rather than a review, and settlement is UNRESOLVED, so a row can trigger a strict capture and
can never approve a market.

Metrics: 256 distinct matched contract sides in seven family groups, 226 of them carrying at
least one observation inside the 120s reference policy; 2,734 rows scored and 3,138 excluded by
the policy. Best raw gap per scored side: WTA money +0.01473 (10 sides), NFL total +0.01340 (84),
NFL money +0.01338 (14), NFL spread +0.01272 (88), MLB total +0.00744 (20), EPL total +0.00588
(34), MLB money +0.00215 (6). Exactly one side's raw gap exceeded its own modeled fee
(`KXNFLGAME-26SEP20MIASF-SF` away at a 0.11 ask, raw +0.01338 versus a 0.0100 fee) and after the
0.040 cost allowances it nets -0.03662; no side anywhere had a positive net edge. Three rows - the
largest in the NFL spread, NFL money and WTA money families - were recomputed by hand from the
raw payloads and reproduced exactly, including the ask-side selection. That best case would need
the cost allowances to fall from 0.040 to at most 0.0034 - a 91.6% reduction - to break even,
against the 61.6-71.3% the earlier single-market passive case needed.

Where the policy bites: rows with a lead under six hours were 69% scoreable (110 scored, 50
excluded by the 120s reference policy), 6-24 hours 12%, beyond 24 hours 49%; by family the
exclusions run 96% EPL totals, 91% WTA moneylines, 64% both MLB families and 43% all three NFL
families. The census is therefore only informative inside a slate's pre-kickoff window, which is
where the next run belongs.

Interpretation/red team: the census converts a single-market negative into a population-level
one at this hour, and it also shows *why* the sample is what it is - most matched sides were
excluded by the provider refresh policy, and the scored population is dominated by NFL games two
days out while MLB games were in progress and EPL/WTA boards were frozen. Consecutive polls of
one contract are not independent observations, so the summary reports distinct contract sides.
The first census run (before commit `380e439`) is invalid: its largest row, a 3.7-cent "edge",
was a cross-date false match between two different games. Artifact:
`data/derived/board_census.json`; rows `data/derived/board_census_rows.jsonl`; durable report
`docs/agent_research/experiments/2026-09-18_board_census.md`. 215 tests pass.

## E020 — Cycle 12d: the model-risk allowance re-measured from the estimator's own spread

Hypothesis: the 0.01 model-risk allowance is either comfortably conservative or an unmeasured
hole in the binding constraint, and that can be settled offline by comparing defensible de-vig
methods on the same saved quotes. Dataset: `data/raw/owls_insight.jsonl`, 1,656 unique two-sided
Pinnacle quotes (514 h2h, 570 spreads, 572 totals; MLB 893, tennis 358, NCAAF 162, NFL 143,
soccer 100). Method: `research/devig_sensitivity.py` compares proportional (the pipeline's
estimator) against additive, power, logit-shift and Shin, then slices the resulting spread by
market and by the favorite's implied price. Findings: **Shin and additive are exactly identical
for two-outcome markets**, so there are four distinct estimators, not five; overall method spread
is 0.36 cents median / 2.34 p90 / 3.77 max, and 427 of 1,656 quotes (25.8%) exceed the 0.01
allowance. The driver is price extremity: at a favorite below 0.7 the median spread is 0.19 cents
and p90 0.78, while above 0.7 it is 1.85-2.61 cents median. Interpretation: at the 0.50-0.60
prices the pipeline actually scores, the estimator is an order of magnitude smaller than the
requirement, so the measured gaps are not de-vig artifacts; at extreme prices the model-risk
allowance is too small rather than too large, and the only census row that cleared its fee (a
~0.89 favorite) carried a 1.34-cent edge against a 2.6-cent median method spread. No allowance,
gate or estimator changed; the price band is recorded as a diagnostic. 238 tests pass. Detail:
docs/agent_research/economics/2026-09-18_devig_method_sensitivity.md.

## E021 — Cycle 12e: adversarial challenge to the population negative (delegated red team)

Hypothesis: the population-level negative is an artifact of the 120s reference policy, the fee
model, the allowance stack, or the analysis method, and a saved-artifact attack can find a
net-positive matched side. Dataset: `data/derived/board_census_rows.jsonl` (5,872 rows, 226 scored
sides), `data/derived/longer_window_opportunities.jsonl` (21,802 rows, 12 sides) and the recorded
fee/allowance artifacts; zero requests. Method: a delegated red-team worker recomputed every
identity, fee and tier directly from the artifacts, then the parent independently reproduced the
headline numbers. Findings: no falsification surface holds. Internal identities hold 5,872/5,872;
the tier decomposition shows **1 of 226 scored sides ever cleared its own fee, 0 cleared
fee + 0.005 and 0 cleared fee + 0.045**, so the negative does not rest on the 0.040 allowance stack
and the fee alone rejects ~99.6% of matched sides; the censoring attack fails (excluded rows carry
the same small gaps, max +0.01473, none above fee + 0.005, and the 30 never-scored sides are frozen
EPL totals with the smallest edges in the record); passive entry fails at population scale (best
fair-vs-bid +0.02473, 0 of 226 sides reach +0.045, still 2.03 cents short at a zero maker fee); and
the single fee-clearing side is the least trustworthy row, sitting at a ~0.877 favourite where the
de-vig method spread (1.85-2.61 cents) exceeds its whole 1.338-cent edge. Two scoping corrections
are now canonical: the negative is established for quiet windows (~100 matched side-hours, zero
qualifying dislocations) but **not inside six hours of start** (110 rows, 10 sides, 2.14
side-hours, max raw +0.00744), and the capture stream cannot score hold-to-settlement because
`raw_edge` is null in 21,802/21,802 rows by design. Interpretation: the negative is stronger than
recorded and narrower than it read; the next observation budget belongs to an in-slate census
(69% scoreable inside six hours versus 12% beyond). 239 tests pass. Detail:
docs/agent_research/red_team/2026-09-18_population_negative_challenge.md.

## E019 — Cycle 12c: forward information - does the reference lead the venue, or describe it?

Hypothesis: the fresh sharp reference leads the venue, so a simultaneous gap should be followed by
the venue moving toward the reference; that is what would make the measured dislocation a signal
rather than the reference's own lag. Dataset: saved artifacts only, no requests -
`data/derived/board_census_rows.jsonl` (24 polls, 216 sides with a valid reference and a
two-sided book) and `data/derived/longer_window_opportunities.jsonl` (13,126 valid-reference rows
across four captured contracts). Method: `research/forward_information.py` pairs each observation
with a later one at 1/3/6 census polls and 60/300/600 seconds, measures the mean movement of the
venue mid toward the reference (`dfut x sign(gap)`) and the sign agreement of venue moves with the
gap, and bootstraps intervals over contract sides rather than rows. Findings: 42,726 pairs; the
venue mid is unchanged in 92.7%-99.4% of pairs; mean toward-fair drift is -0.008 to +0.024 cents
per $1 payout against the recorded ~4.9-6.3 cent requirement; the largest toward-fair movement
anywhere is one tick; **zero** pairs reached either requirement; the top gap tercile is no more
convergent than the rest; and at 60 seconds the venue moved away from the reference in 72% of the
pairs that moved at all (n=72). In the reverse direction, census references that did move moved
toward the venue 75% of the time (n=16/40/40). Red team: 92.7%-99.4% unchanged mids make the
hit-rate intervals wide and clustered by side (6-8 capture sides); overlapping pairs are not
independent; a sub-tick drift is unmeasurable on a one-cent venue grid; a mid move is not a fill.
Interpretation: the project's gaps are not information the venue is missing, which is a second
rejection path independent of fees and allowances. 230 tests pass. Detail:
docs/agent_research/experiments/2026-09-18_forward_information.md.

## E022 — The first settled matched contract: the calibration path turns on

Hypothesis: once a matched contract settles, the calibration join can report a real Brier score
and log loss against our last valid pregame fair probability. Dataset:
`data/derived/longer_window_opportunities.jsonl` (21,802 receipt-timed rows) joined to the
venue's settlement state for six matched tickers; six bounded public reads, raw persisted before
parsing. Method: `research/outcome_calibration.py`; artifact
`data/derived/settlement_calibration.json`. Findings: (1)
`KXMLBGAME-26SEP171915PHINYM-NYM` settled `no` at 02:16Z, the project's first settled matched
contract, scoring two complementary sides from one reference taken **304 seconds before the
scheduled start** - a genuinely near-start horizon, not a carried early price. (2) Our fair for
NYM was 0.5372 against a venue bid/ask of 0.53/0.54, so the reference and the venue agreed to
about two tenths of a cent before a coin-flip outcome. (3) The resulting Brier 0.2886 and log
loss 0.7704 are indistinguishable from climatology (0.25 / 0.693) at n=1 contract; the recorded
power statement applies unchanged (about 2,401 settled *sides* to detect a 0.02 error, against
12 referenced sides). (4) A defect found on the way: the join tested only `result in
{"yes","no"}`, so a fair-price (`scalar`) settlement - 4% of settled WTA events - would have
been reported as PENDING_SETTLEMENT forever. `settlement_state` now returns
BINARY/EXCEPTIONAL/PENDING, an exceptional settlement is recorded with its payout instead of
being scored by a formula that does not apply, and the artifact counts it separately. Red team:
one settled contract is not calibration evidence and must not be read as directional; the
venue's own T-60min prices are near-unbiased too, so outcome agreement would not by itself show
our fair value is sharp; the reference horizon varies by contract and is recorded per row. 241
tests pass. Detail: docs/CYCLE12_REPORT.md.

## E013 — Cycle 10 (recorded after the Cycle 11 entry): fee regime, primary-source fee verification, and the two escapes

Hypothesis: one of Cycle 10's two escapes from the taker rejection survives - outcome data can shrink the 0.045 allowance stack, or passive/maker entry changes the fee basis enough to make the measured dislocation viable. Dataset: public Kalshi series/event/fee-change reads for six matched events; the official fee schedule PDF; saved captures and 4,000 public prints. Method: `research/event_fee_regimes.py` (16 requests), `research/outcome_calibration.py` (6 requests, saved-capture join), `research/passive_fill_measurement.py` (zero requests), plus a retrying fetch of the fee schedule. Findings: (1) the MLB discount multiplier ends at scheduled start - two matched events carry `fee_multiplier_override: 1` with `last_updated_ts` equal to kickoff, and a third has a scheduled change at its 01:38Z kickoff, so the recorded 0.5 pregame multiplier is only valid before the boundary; `src/nfr/fees.py` now resolves and re-resolves the regime on every scoring pass. (2) The fee schedule PDF is retrievable (retained, sha256 `c326a69f596a11e8f8be2620402d39a8d4823920c21cc97c93a114d862699601`, effective 2026-07-07) and states the maker formula `round up(M x 0.0175 x C x P x (1-P))` with maker `M` defaulting to 0; the modeled taker fee reproduces all 21 published rows at 1 and 100 contracts (42 checks, 0 mismatches). (3) Outcome calibration is reproducible but unusable here: 0 matched contracts settled, and 475 settled contract sides would be needed to detect a 0.045 error at 95% (2,401 for 0.02, 9,604 for 0.01). (4) Passive entry clears the fee and fills (1,323 taker-YES fills for 323,404 contracts in the 20.6 pregame minutes at a resting 0.50 NO bid, with zero below-0.50 taker-NO buys) and still fails: +0.0129 net before allowances, -0.0321 after, 2.86x short of the required raw edge, with a 71.3% allowance reduction needed (61.6% even with no maker fee). Red team: one alternate-line observation with a market-level clock and a carried book bounds the best case; the fill window is one live-traded event and does not price selection cost; the power model is optimistic about independence; maker multipliers on 0.5-multiplier series are reported under both readings. 164 tests pass. Detail: docs/CYCLE10_REPORT.md.
