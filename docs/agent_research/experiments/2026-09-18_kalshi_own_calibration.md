# Kalshi's own calibration at a fixed pre-close horizon

## Metadata
Worker role: parent (new measurement)
Date: 2026-09-18
Repository commit: committed with this report
Branch: main
Task: is the venue's own pricing calibrated, and does any price region show systematic bias?
Status: complete
Relevant project phase: venue baseline for the external-signal question

## Question Investigated
Before asking whether a sharp external signal adds information, measure what the venue's own
prices are worth. Last-trade calibration is useless (nearly every market trades to 0.01 or
0.99 as the result becomes known), so the price at a fixed horizon before close is used.

## Evidence Inspected
`data/raw/kalshi_historical_markets.jsonl` (public `GET /historical/markets`, five series),
`data/raw/kalshi_horizon_trades.jsonl` (public `GET /markets/trades` with `max_ts = close −
3600`), `data/derived/kalshi_calibration_horizon.json`,
`research/kalshi_calibration_horizon.py`. Prices are the average of up to five most recent
prints at or before the horizon (a single print alternates across the spread). Two runs:
60 candidates (52 scored) and 200 candidates (52 scored) — **148 of 200 settled markets had
no trade at all more than an hour before close**, so the horizon sample is limited by
pre-horizon liquidity, not by requests.

## Findings
- EMPIRICAL OBSERVATION (T−60min, YES side, 52 settled markets across KXMLBGAME,
  KXNFLGAME, KXNFLSPREAD, KXWTAMATCH, KXEPLTOTAL): Brier **0.1152** against a base rate of
  0.500 and mean price 0.5023.
- EMPIRICAL OBSERVATION (bucket mean price vs realised outcome rate): 0.00–0.10 → 0.028 vs
  0.000 (9); 0.10–0.25 → 0.161 vs 0.111 (9); 0.25–0.50 → 0.360 vs 0.375 (8); 0.50–0.75 →
  0.630 vs 0.714 (7); 0.75–0.90 → 0.830 vs 0.778 (9); 0.90–1.00 → 0.966 vs 1.000 (10).
- INFERENCE: the venue's mid-priced markets are close to unbiased one hour before close;
  the only visible tilt is mild longshot overpricing (0.028 for outcomes that never
  occurred in 9 markets), far too small a sample to act on.
- EMPIRICAL OBSERVATION (last-price view, 2,976 markets): closing prices concentrate at
  0.01/0.99 (Brier 0.0013), which is why a last-price study cannot speak to the
  informative region.

## Important Negative Findings
- No exploitable calibration bias was found in the venue's own prices; the observed
  deviations are within sampling error for 7–10 markets per bucket.
- The naive last-price calibration loop is an information trap and is documented as such.
- The public historical/trades endpoints throttle bursty pagination (HTTP 429) well below
  the nominal request ceiling; pacing at ~1s and bounded backoff is required.

## Assumptions
The most recent print at or before T−60min is a usable proxy for the venue's price at that
horizon; series are pooled only in the summary.

## Unresolved Questions
Whether a larger sample would resolve a real favourite–longshot tilt; and whether the
venue's calibration differs by liquidity or by time-to-close.

Note added after the larger sample: 148 of 200 settled markets never traded in the window
ending an hour before close, so a materially larger horizon sample would have to reach much
deeper into the settled history (or use a nearer horizon). The current point estimate has
therefore not changed between samples, and the pre-horizon thinness is itself a reusable
observation about these series.

## Risks / Failure Modes
Print prices alternate across the spread, so a single print is a noisy proxy for the mid;
52 markets give ±0.14 standard error per bucket.

## Recommended Next Action
If the venue-side baseline is revisited, sample 300–500 markets and use the mid of the
last N prints rather than one print.

## Reusable Artifacts
`research/kalshi_calibration_horizon.py`, `research/kalshi_calibration.py`,
`tests/test_kalshi_calibration.py`, `data/derived/kalshi_calibration_horizon.json`,
`data/derived/kalshi_calibration.json`, raw pages under `data/raw/`.

## Conclusion
Kalshi's own prices one hour before close are calibrated within sampling error across the
informative range, so the venue-side baseline leaves little room for an external-signal
edge after fees and allowances.

## Reuse Status
CURRENT
