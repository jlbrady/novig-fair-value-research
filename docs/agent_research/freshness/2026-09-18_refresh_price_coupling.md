# Provider refresh clock vs price clock

## Metadata
Worker role: parent (integration), building on `/root/freshness_audit` context
Date: 2026-09-18
Repository commit: `1ee67b7`
Branch: main
Task: decide what a frozen provider event-refresh clock means for watch selection and scoring
Status: complete
Relevant project phase: Cycle 10 measurement design

## Question Investigated
Does a frozen `observed_refresh_timestamp` mean the quote is stale, or does it mean the
price is quiet? Can a market with a frozen clock still be watched safely?

## Evidence Inspected
Every saved Owls realtime payload in `data/raw/owls_insight.jsonl` (replayed through the
production normalizer), `data/derived/refresh_price_coupling.json`,
`data/normalized/quotes.jsonl`, `research/refresh_price_coupling.py`.

## Findings
- EMPIRICAL OBSERVATION: across **6,237** consecutive same-market poll pairs, a price
  changed while the event-refresh clock was frozen in **0** cases; all **115** observed
  changes coincided with a refresh advance.
- EMPIRICAL OBSERVATION: price-change frequency by time to start — 4.2% of pairs inside
  30 minutes, 6.0% at 30–60 minutes, 2.1% at 1–3 hours, 0.04% beyond 3 hours.
- VERIFIED FACT: the two clocks are separate fields (`source_timestamp`/`lastUpdate` for
  price changes, `observed_refresh_timestamp`/`refreshedAt` for re-observation); for the
  Buffalo −5.5 market `refreshedAt` advanced on nearly every poll while `lastUpdate` moved
  only four times.
- INFERENCE: a frozen refresh clock marks a quiet market, not an unavailable one, so
  **watch selection may be permissive while scoring freshness stays strict**.

## Important Negative Findings
- The earlier selection rule that required a recent refresh clock *before watching*
  rejected a valid near-term market (MIN@LAA at T−69min) and let the run abort; the earlier
  opposite failure watched a two-day-out EPL total. Both are excluded by a time-to-start
  window plus exact-pair requirement.
- Frozen-refresh observations can still carry prices that are hours old; they are not
  evidence of freshness and must not be scored as valid references.

## Assumptions
Saved payloads span ~43 market-hours of mostly quiet pregame markets; near-kickoff and
in-play regimes are under-sampled.

## Unresolved Questions
Whether a *failure to update* (provider problem) can be distinguished from genuine
quiescence without an independent source; no such case was observed.

## Risks / Failure Modes
A provider that silently stops updating an event would look identical to a quiet market;
the aggregate feed age would remain small. Mitigation: the price clock is always recorded
and any economic scoring requires the price clock inside policy.

## Recommended Next Action
Keep the 120s price-clock requirement for any edge claim; use refresh age only for
selection and diagnostics.

## Reusable Artifacts
`research/refresh_price_coupling.py`, `data/derived/refresh_price_coupling.json`,
`tests/test_refresh_price_coupling.py`, `research/longer_window.py` (selection policy).

## Conclusion
A frozen refresh clock means quiet, not stale; watch near-term markets permissively and
score strictly.

## Reuse Status
CURRENT
