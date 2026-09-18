# Forward information: does the sharp reference lead the venue, or describe it?

## Metadata
Worker role: parent (research lead); tool `research/forward_information.py`
Date: 2026-09-18 (analysis run 02:05Z-02:10Z)
Repository commit / git SHA: `12d6043` plus the uncommitted analyzer and tests (committed with
this report)
Branch: main
Task: primary research question 20, Signal Validity - test whether a fresh sharp reference
predicts the venue's *subsequent* price movement toward it
Status: complete
Relevant project phase: Cycle 12c (post-rejection signal validity)

## Question Investigated

Every dislocation measurement so far compares two simultaneous prices. That establishes that a
gap exists at a moment in time; it does not establish that the gap is *information*. Two
competing explanations produce identical gaps:

* **H1 the reference leads:** the venue mid is stale, and it should move toward the reference
  after the gap is observed.
* **H2 the venue leads:** the venue mid is current and the reference has not caught up, so the
  venue's own future move is away from (or unrelated to) the reference.

Under H1 the project has a signal to price against fees. Under H2 the apparent edge is the
reference's lag, and no fee or allowance revision can rescue it. This analysis tests both
directions on saved captures only.

## Evidence Inspected

* `data/derived/board_census_rows.jsonl` - 24 whole-board polls, 01:21:17Z-01:46:11Z, 5,872
  contract-side rows (216 sides with a valid reference and a two-sided book at every poll).
* `data/derived/longer_window_opportunities.jsonl` - 21,802 receipt-timed decision rows from the
  four bounded capture windows (13,126 with a valid reference; 6-8 contract sides per horizon).
* Method: `research/forward_information.py`; artifact `data/derived/forward_information.json`;
  regression cases `tests/test_forward_information.py`.

For each contract side the analysis forms `gap = fair - mid`, then pairs each observation with
a later one at a fixed horizon (1/3/6 polls for the census; 60/300/600 seconds for the captures)
and measures `dfut = mid_later - mid_now`. Confidence intervals bootstrap **contract sides**,
not rows.

## Findings

VERIFIED FACT (pairs analysed): 42,726 forward pairs across six horizons, no network requests.

EMPIRICAL OBSERVATION: the venue's mid is unchanged across the horizon in 92.7%-99.4% of pairs.
Any convergence can therefore only be measured in whole one-cent ticks, and it is rare.

| Dataset / horizon | pairs | sides | mid unchanged | mean toward fair | max toward fair | pairs ≥4.9c toward | pairs ≥6.3c toward |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| capture 60s | 12,618 | 8 | 99.4% | -0.000013 | 0.005 | 0 | 0 |
| capture 300s | 12,292 | 6 | 95.3% | +0.000229 | 0.010 | 0 | 0 |
| capture 600s | 11,730 | 6 | 95.1% | +0.000240 | 0.010 | 0 | 0 |
| census 1 poll | 2,508 | 216 | 98.8% | +0.000004 | 0.010 | 0 | 0 |
| census 3 polls | 2,090 | 202 | 96.3% | -0.000024 | 0.010 | 0 | 0 |
| census 6 polls | 1,488 | 200 | 92.7% | -0.000081 | 0.010 | 0 | 0 |

EMPIRICAL OBSERVATION: the largest forward movement toward the reference anywhere in 42,726
pairs is **1.0 cent**, and **no pair reached the 4.9-cent (maker) or 6.3-cent (taker)
requirement**. The mean toward-fair drift is between -0.008 and +0.024 cents per $1 payout,
about 200x below the requirement at its best.

EMPIRICAL OBSERVATION: a large gap is not more informative than a small one. In the top tercile
of absolute gap the mean toward-fair drift is -0.000006 (60s), +0.000207 (300s), +0.000219
(600s), and 0.0000 / -0.000043 / -0.000040 in the census - indistinguishable from zero.

EMPIRICAL OBSERVATION: among the pairs where the mid did move, agreement with the gap sign is
inconsistent - 0.278 (60s, n=72), 0.850 (300s, n=578), 0.850 (600s, n=578) in the captures, and
0.467 (1 poll, n=30), 0.385 (3 polls, n=78), 0.352 (6 polls, n=108) in the census, with bootstrap
95% intervals spanning or touching chance in every case.

EMPIRICAL OBSERVATION (venue-leads direction): when the reference itself moves, the census shows
it moving toward the venue's mid in 75% of cases (n=16 at 1 poll, n=40 at 3 and 6 polls). This
is small-sample, but it points the opposite way from H1.

## Important Negative Findings

- **No forward information was detected at any measured horizon.** The reference-venue gap did
  not predict venue convergence, and the minimum economically interesting convergence (5-6
  ticks) never occurred even once.
- **Short horizons lean toward adverse selection.** At 60 seconds the venue mid moved *away*
  from the reference in 72% of the pairs that moved at all, which is the direction that hurts a
  taker who buys because the reference says the side is cheap.
- **The census's gaps are bounded by one to two ticks.** The mid-based maximum absolute gap over
  216 sides was 1.97 cents, so the venue mid never sat far from the reference even where the
  executable ask gap was widest.

## Assumptions

The analysis treats the venue's displayed mid as the price that would move if the venue
repriced. It does not claim a fill: a mid move is not an executable ask, and no fill, queue or
size model is applied. Restricting to rows with a valid reference and a two-sided book keeps
the stale and future-dated references out, exactly as the freshness gate requires, so this is a
statement about the *scored* population rather than the whole board.

## Unresolved Questions

- Whether a horizon shorter than 60 seconds (the provider's own update cadence) shows venue
  movement that the 60s/300s/600s horizons average away.
- Whether the venue-leads tilt (75%, n=40) survives a larger reference-movement sample; it is
  currently suggestive, not established.
- Whether markets with structurally wider spreads (unmatched at this provider) behave
  differently; nothing here can speak to them.

## Risks / Failure Modes

- Power is low exactly where motion is rare: 92.7%-99.4% of pairs have an unchanged mid, so the
  interval on the hit rate is wide and clustered by side (6-8 capture sides).
- Consecutive forward pairs overlap in time, so rows are not independent; the clustered
  bootstrap is the mitigation, not a fix.
- The capture dataset contains four contracts, so its 300s/600s statistics rest on six sides.
- A one-tick venue tick grid means a genuine 0.5-tick drift is unmeasurable and would be
  recorded as zero.

## Recommended Next Action

Stop treating the reference-venue gap as a candidate signal on this universe and stop spending
capture budget looking for a wider version of it. The remaining honest paths are (a) a licensed
sharp source for a structurally wide family, which is a scope and cost decision for the user,
and (b) settlement/outcome evidence at the recorded sample sizes, which needs ~2,401 settled
contract sides. If any further measurement is attempted on this provider, it should test
sub-minute venue response around a *reference* move (where the venue-leads tilt can be
estimated), not the size of simultaneous gaps.

## Reusable Artifacts

`research/forward_information.py`, `tests/test_forward_information.py`,
`data/derived/forward_information.json` (all six horizon summaries with clustered intervals).

## Conclusion

Across 42,726 forward pairs in 226 census sides and 4 captured contracts, a fresh de-vigged
sharp reference did not predict the venue's subsequent move toward it: the mean drift is
0.000-0.024 cents per $1 payout against a ~4.9-6.3 cent requirement, no pair ever moved more
than one tick toward the reference, and the largest-gap tercile is no more convergent than the
rest. This is independent evidence - separate from the fee and allowance arithmetic - that the
gaps the project measures are not information the venue is missing.

## Reuse Status

CURRENT
