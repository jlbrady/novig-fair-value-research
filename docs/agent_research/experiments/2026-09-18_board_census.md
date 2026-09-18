# Board census: the cross-market distribution of executable dislocation

## Metadata
Worker role: parent (research lead); tool `research/board_census.py`
Date: 2026-09-18 (run 01:21:17Z-01:44Z)
Repository commit: run started at `380e439`; the distinct-side summary field was added in
`dfb2367` after the run started, so it is derived from the row stream (method below)
Branch: deepseek_model
Task: measure how large the executable external-versus-venue gap gets across every mappable
market, not just the one market a capture happens to select
Status: complete
Relevant project phase: Cycle 12 (post-rejection population evidence)

## Question Investigated

Every prior dislocation measurement is a time series on one or two selected markets: best case
1.73 cents against a recorded requirement of about 4.9 (maker) to 6.3 (taker) cents per $1
payout. That answers "how does this market behave" but not "how large does the executable gap
ever get across the population of markets this provider can price". The census polls the whole
provider board once per league and Kalshi's open-market listings once per series, then joins
them with the production proposal matcher and the production de-vig.

## Evidence Inspected

`data/derived/board_census_rows.jsonl` (per contract side per poll), `data/derived/board_census.json`
(summary), raw provider and venue payloads appended by the run
(`data/raw/owls_insight.jsonl`, `data/raw/kalshi_rest.jsonl`), the verified fee-multiplier table
(`data/derived/fee_multiplier_table.json`), and the recorded allowances
(`data/derived/passive_fill_measurement.json`: 0.040 of cost allowances - uncertainty floor
0.02, latency 0.005, adverse selection 0.005, model risk 0.01 - plus the 0.005 required-net-edge
threshold, so the headline requirement is 0.045).

## Findings

VERIFIED FACT (run shape): 24 polls from 01:21:17Z to 01:46:11Z, 120 provider requests and 192
public venue reads, zero errors, 5,872 contract-side rows. **256 distinct matched contract
sides** across seven family groups; 226 of them carry at least one observation inside the 120s
reference policy. 2,734 rows were scored and 3,138 rows were excluded because the provider's
event-refresh clock was older than the policy.

EMPIRICAL OBSERVATION (largest raw gap per scored contract side, by family):

| Family | matched sides | scored sides | best raw edge | sides whose raw edge beat their fee |
| --- | ---: | ---: | ---: | ---: |
| WTA money | 10 | 10 | +0.01473 | 0 |
| NFL total | 84 | 84 | +0.01340 | 0 |
| NFL money | 14 | 14 | +0.01338 | 1 |
| NFL spread | 88 | 88 | +0.01272 | 0 |
| MLB total | 20 | 12 | +0.00744 | 0 |
| EPL total | 34 | 12 | +0.00588 | 0 |
| MLB money | 6 | 6 | +0.00215 | 0 |

EMPIRICAL OBSERVATION: exactly one side's raw gap exceeded its own modeled fee -
`KXNFLGAME-26SEP20MIASF-SF` away (Miami) at an ask of 0.11 against a de-vigged 0.12338, raw
+0.01338 against a 0.0100 fee, with 156,252 contracts displayed at that ask. After the recorded
0.040 cost allowances the net is **-0.03662** (-0.04162 including the required-edge threshold).
No side anywhere in the census had a positive net edge; the best net over all 24 polls is that
same -0.03662, and the best raw gap is 3.7x short of the fee-plus-allowance requirement at that
price.

INFERENCE: the best population case would need the cost allowances to fall from 0.040 to at most
0.0034 - a **91.6% reduction** - to break even, against the 61.6-71.3% reduction the earlier
single-market passive case required. Outcome calibration would need the settled-outcome sample in
`allowance_power` (about 2,401 sides for a 0.02 error) before such a reduction could be argued at
all, so the census strengthens the negative instead of opening a calibration path.

VERIFIED FACT (independent recomputation): three rows, one from each family carrying the
largest gaps, were recomputed by hand from the raw provider and venue payloads - the NFL
spread alternate line (CAR -1.5), the NFL moneyline (SF/MIA) and the WTA moneyline
(Blinkova/Charaeva). The two-way de-vig, the ask-side selection (YES ask versus the venue's own
NO ask) and the fee arithmetic reproduced exactly in all three cases.

EMPIRICAL OBSERVATION (where the 120s policy bites): the scored share depends strongly on how
close the event is to starting. Rows with a lead under 6 hours were 69% scoreable (110 scored,
50 excluded); 6-24 hours, 12% (58 scored, 438 excluded); beyond 24 hours, 49% (2,566 scored,
2,650 excluded). By family, exclusions run 96% (EPL totals), 91% (WTA moneylines), 64% (both MLB
families) and 43% (all three NFL families). A census is therefore only informative when a slate
is inside its pre-kickoff window; this run's scored population is dominated by NFL games two
days out because everything closer was already in progress or frozen.

## Important Negative Findings

- The largest row of the first (pre-fix) census run was a **false match**, not a dislocation:
  `proposals()` compared aliases, participant sets, strikes and rule text but never the date, so
  the provider event for the 2026-09-18T01:38Z Minnesota-Los Angeles game was matched to the
  2026-09-20 Kalshi market for the same teams. Commit `380e439` added a bounded temporal check.
  Every census artifact written before that commit is invalid for families with more than one
  listed date and must not be quoted.
- A raw edge above the modeled fee is not a candidate: the only sides that cleared their fee did
  so at low prices where the quadratic fee is small, and every one of them was 3.7x or more
  short once the 0.040 cost allowances were applied.
- The provider's quiet markets dominate the matched population. Most matched sides could not be
  scored at all because their event-refresh clock was older than the 120s policy; the census
  records both the excluded and the scored rows so the policy's coverage is visible rather than
  silent.

## Assumptions

The venue side of the join is an unsequenced REST listing (top of book and sizes), the mapping
is a proposal rather than a reviewed approval, and settlement stays UNRESOLVED. The census is
therefore diagnostic: it can find a market worth a strict capture and cannot approve one. Fees
use the verified schedule formula with per-series multipliers from the schedule cross-check and
a conservative default of 1 where a series is unlisted; the allowances are the recorded 0.040,
not a new estimate.

## Unresolved Questions

- Whether a family whose board is quiet at this hour (EPL totals, WTA moneylines) shows larger
  gaps when its slate approaches kickoff, when provider refresh clocks actually advance.
- Whether the census's cross-sectional maximum grows with a longer or differently timed run
  than the 24 minutes observed here.

## Risks / Failure Modes

The run covers one late-night period: MLB games were already in progress, EPL and WTA boards
were frozen, and the scored population is dominated by NFL games two days out. Consecutive
polls of one contract are not independent observations, which is why the summary counts
distinct contract sides. A REST top-of-book is not a sequenced book, so a displayed ask is not
a fill.

## Recommended Next Action

Repeat the census inside the pre-kickoff window where its coverage is real: rows with a lead
under six hours were 69% scoreable against 12% at 6-24 hours, so run it over an MLB evening or
an EPL matchday. Treat any side whose raw edge clears its fee as a trigger for one strict
capture on that market (which requires a reviewed mapping first), never as evidence of profit.

## Reusable Artifacts

`research/board_census.py`, `tests/test_board_census.py`, `data/derived/board_census_rows.jsonl`,
`data/derived/board_census.json`, and the temporal-consistency fix in `src/nfr/sports.py`
(`tests/test_sports_proposals.py`).

## Conclusion

Across 256 matched contract sides and 226 policy-valid scored sides in seven families, the
largest raw executable gap is 1.47 cents and no side is net positive after its own fee and the
recorded allowance stack. The census turns the project's single-market negative into a
population-level one at this hour and venue: the binding quantity is still the roughly five-cent
requirement, and the only side that cleared its fee did so at a low price where the quadratic
fee is small, with 3.7x still to find. A quiet-market census cannot speak for a slate near
kickoff, which is the next window to measure.

## Reuse Status

CURRENT
