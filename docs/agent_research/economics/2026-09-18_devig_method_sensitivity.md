# De-vig method sensitivity: how much of a "gap" is the estimator?

## Metadata
Worker role: parent (research lead); tool `research/devig_sensitivity.py`
Date: 2026-09-18 (analysis run ~02:30Z)
Repository commit / git SHA: `8174a0a` plus the uncommitted analyzer and tests
Branch: main
Task: re-measure the model-risk component of the allowance stack, the project's binding
constraint, from saved raw provider quotes
Status: complete
Relevant project phase: Cycle 12d (allowance-stack component audit)

## Question Investigated

Every rejection so far is measured against the recorded allowance stack (0.02 uncertainty,
0.005 latency, 0.005 adverse selection, 0.01 model risk). Those are assumptions. One of them can
be re-measured offline: our fair probability is produced by **proportional** de-vigging of a
two-sided sharp quote, and other defensible two-outcome methods give different answers for the
same quote. If the method spread is small, the observed gaps are not estimator artifacts; if it
is comparable to the gaps, the pipeline may be measuring its own estimator rather than the venue.

## Evidence Inspected

Saved raw provider payloads only, no network requests: `data/raw/owls_insight.jsonl` (484
responses, 85 MB, including the realtime board polls). **1,656 unique two-sided Pinnacle quotes**
after deduplication by exact content - 514 h2h, 570 spreads, 572 totals; by league, 893 MLB, 358
tennis, 162 NCAAF, 143 NFL, 100 soccer. Method: `research/devig_sensitivity.py`; artifact
`data/derived/devig_sensitivity.json`; regression cases `tests/test_devig_sensitivity.py`.

Methods compared on the same quote: proportional (the pipeline's current estimator), additive,
power, logit-shift and Shin.

## Findings

VERIFIED FACT: **Shin and additive coincide exactly for two-outcome markets** (checked to 1e-10
on hand-picked quotes), so this is four distinct estimators and the "five methods" framing would
overcount. The list is retained because the equivalence is itself a result.

EMPIRICAL OBSERVATION (method spread = max minus min across methods, per $1 payout):

| Slice | n | median | p90 | max |
| --- | ---: | ---: | ---: | ---: |
| all quotes | 1,656 | 0.00359 | 0.02336 | 0.03771 |
| h2h | 514 | 0.01760 | 0.02655 | 0.03771 |
| spreads | 570 | 0.00256 | 0.00884 | 0.01816 |
| totals | 572 | 0.00136 | 0.00843 | 0.03490 |

EMPIRICAL OBSERVATION (the driver is price extremity, not market label; bands are on the
favorite's implied probability):

| Favorite implied | n | median spread | p90 | max | median vig |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0.3-0.7 (near even) | 1,230 | 0.00189 | 0.00776 | 0.01445 | 4.64% |
| 0.7-0.9 | 274 | 0.01849 | 0.02472 | 0.02985 | 4.49% |
| 0.9-1.0 | 152 | 0.02607 | 0.03480 | 0.03771 | 3.78% |

EMPIRICAL OBSERVATION: 427 of 1,656 quotes (25.8%) have a method spread larger than the recorded
0.01 model-risk allowance, and essentially all of them are quotes with a favorite above 0.7.

## Important Negative Findings

- **At balanced prices the estimator is not the problem.** On the 1,230 near-even quotes the
  method spread is 0.19 cents at the median and 0.78 cents at p90 - an order of magnitude below
  the ~4.9-6.3 cent requirement. The gaps the pipeline scores at 0.50-0.60 prices (NFL main
  lines, MLB moneylines, totals) are not produced by the choice of de-vig method.
- **At extreme prices the model-risk allowance is too small, not too large.** Above a 0.7
  favorite the median method spread (1.85-2.61 cents) exceeds the 0.01 allowance. The single
  census row that cleared its fee - NFL moneyline Miami, whose underlying favorite is near 0.89 -
  carried a 1.34-cent raw edge, *smaller* than the 2.6-cent median method spread at that price.
  That row was inside the estimator's ambiguity before fees were even applied.
- Half of the "five methods" are one method: additive and Shin are identical in this two-outcome
  setting, so the apparent agreement of two estimators is not independent corroboration.

## Assumptions

The method spread is a lower bound on model risk: it measures disagreement between defensible
estimators of the same quote and says nothing about whether Pinnacle's price is itself an
unbiased estimate of the true probability. Closing that part needs outcome calibration (about
2,401 settled contract sides at the recorded confidence) or a second independent sharp source.
The analysis is per quote; consecutive quotes of the same event are correlated, so the
distribution is descriptive rather than an independent-sample estimate.

## Unresolved Questions

- Whether Pinnacle's own bias (as opposed to estimator choice) is larger than this spread; it is
  not measurable with the current data.
- Whether the extreme-price sensitivity shrinks when a series' vig is lower than the 3.8%-4.6%
  observed here; the schedule-cross-checked sports series do not publish vig.

## Risks / Failure Modes

- A single method spread is not a probability statement; it is the range across four estimators,
  two of which (power, logit-shift) are rarely used in practice for two-outcome markets.
- The quote sample is dominated by MLB and tennis at one moment in time; another hour could
  shift the vig and therefore the spread.
- Selecting the "best" estimator after seeing which one produces a larger edge would be
  reverse-engineering; the pipeline keeps proportional de-vigging exactly as recorded.

## Recommended Next Action

Keep the 0.01 model-risk allowance unchanged and keep proportional de-vigging. Record the price
band as a diagnostic condition for future candidate work: a candidate whose favorite is above
0.7 must have a raw edge larger than that band's method spread (1.85-2.61 cents at the median)
before the estimator can be ruled out as the source of the gap. This is a diagnostic, not a gate.

## Reusable Artifacts

`research/devig_sensitivity.py`, `tests/test_devig_sensitivity.py`,
`data/derived/devig_sensitivity.json` (per-market, per-band and per-method distributions).

## Conclusion

Across 1,656 saved two-sided sharp quotes, the choice of de-vig method moves the fair probability
by 0.19 cents at the median for near-even prices and by 1.85-2.61 cents once the favorite is
above 0.7. The 0.01 model-risk allowance comfortably covers the estimator at the prices where
the pipeline's measured gaps live (0.50-0.60), so those gaps are not estimator artifacts; the
same allowance is too small at extreme prices, where the estimator's ambiguity is larger than
the only fee-clearing census row's entire edge. Neither reading rescues the framing, and neither
justifies changing the allowance without outcome evidence.

## Reuse Status

CURRENT
