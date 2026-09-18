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
(`data/derived/fee_multiplier_table.json`), and the recorded allowance stack
(`data/derived/passive_fill_measurement.json`, 0.045).

## Findings

PLACEHOLDER_RESULTS

## Important Negative Findings

- The largest row of the first (pre-fix) census run was a **false match**, not a dislocation:
  `proposals()` compared aliases, participant sets, strikes and rule text but never the date, so
  the provider event for the 2026-09-18T01:38Z Minnesota-Los Angeles game was matched to the
  2026-09-20 Kalshi market for the same teams. Commit `380e439` added a bounded temporal check.
  Every census artifact written before that commit is invalid for families with more than one
  listed date and must not be quoted.
- A raw edge above the modeled fee is not a candidate: the only sides that cleared their fee did
  so at low prices where the quadratic fee is small, and every one of them was 3.7x or more
  short once the 0.045 allowance stack was applied.
- The provider's quiet markets dominate the matched population. Most matched sides could not be
  scored at all because their event-refresh clock was older than the 120s policy; the census
  records both the excluded and the scored rows so the policy's coverage is visible rather than
  silent.

## Assumptions

The venue side of the join is an unsequenced REST listing (top of book and sizes), the mapping
is a proposal rather than a reviewed approval, and settlement stays UNRESOLVED. The census is
therefore diagnostic: it can find a market worth a strict capture and cannot approve one. Fees
use the verified schedule formula with per-series multipliers from the schedule cross-check and
a conservative default of 1 where a series is unlisted; the allowance stack is the recorded
0.045, not a new estimate.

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

Repeat the census in a window where several slates approach kickoff (for example an MLB
evening plus EPL afternoon), and treat any side whose raw edge clears its fee as a trigger for
one strict capture on that market rather than as evidence of profit.

## Reusable Artifacts

`research/board_census.py`, `tests/test_board_census.py`, `data/derived/board_census_rows.jsonl`,
`data/derived/board_census.json`, and the temporal-consistency fix in `src/nfr/sports.py`
(`tests/test_sports_proposals.py`).

## Conclusion

PLACEHOLDER_CONCLUSION

## Reuse Status

CURRENT
