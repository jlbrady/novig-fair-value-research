# Research log — what we tried, what survived

Concise ledger so a future agent does not re-run rejected approaches. Detail lives in
`docs/EXPERIMENT_LOG.md` (entries E001–E017), `docs/DECISION_LOG.md`, the cycle reports and
`docs/agent_research/**`.

## Retained methods

| Method | Why it survived |
| --- | --- |
| Proportional de-vig of two-sided Pinnacle quotes (`src/nfr/fair_value.py`) | Simplest defensible baseline; no ML, no source weighting, reproducible per observation |
| Explicit venue proposition mapping (ticker + YES/NO + milestone start + rules hash) | No observed mapping error since; misses opportunities rather than mis-mapping them |
| Two-clock freshness (price-change clock and provider re-observation clock) | Proven necessary: a gated reference can still carry an hour-old price (478/534 gated quotes) |
| Fee-resolved edge with per-series/event multipliers | Fee model reproduces all 21 published schedule rows at 1 and 100 contracts |
| Separating Opportunity from Observation and DemoTrade | Required for honest history; enabled the census and lifecycle work |
| Alternate-line retention with `line_source` provenance | Recovered the only ≥1-tick move the project ever measured |
| Deterministic seed + generated OpenAPI/examples pinned by tests | Keeps the frontend contract from drifting silently |

## Rejected or closed

| Approach / hypothesis | Evidence | Where |
| --- | --- | --- |
| Taker entry on liquid pregame mainlines | Best raw edge +1.47¢ across 226 scored sides vs a 5.5–6.5¢ requirement; 1 of 226 cleared its own fee and none cleared fee + allowance | `docs/CYCLE9_FEASIBILITY_REPORT.md`, `data/derived/board_census.json` |
| The 120 s *refresh* clock as proof of price freshness | 478 of 534 gated quotes carried a >120 s-old price clock | `data/derived/freshness_feasibility.json` |
| "No ≥1-tick move has been observed" | Retracted: an alternate-line snapshot carried a 1.729¢ move; the earlier claim was an instrumentation artifact | commit `b7c047e`, `research/alt_line_coverage.py` |
| Maker/passive entry as the rescue | Fills measured (1,323 prints, zero competing takers) yet the 0.045 allowance stack still leaves −3.21¢; needs a 62–71% allowance cut | `data/derived/passive_fill_measurement.json` |
| Outcome calibration as the rescue | Needs ~2,401 settled sides for a 0.02 error; 12 referenced, 0 settled at last check | `docs/agent_research/economics/2026-09-18_maker_fills_and_calibration_power.md` |
| Wide/coarse families host larger dislocations | Wide spreads *raise* the required staleness (fair − mid ≥ R + spread/2) and the provider quotes no props/second-half markets | `data/derived/family_screen.json` |
| Sharp reference leads the venue | 42,726 forward pairs: mean drift toward fair ≈ 0, 99.4% of venue mids unchanged, zero threshold-sized moves | `data/derived/forward_information.json` |
| Owls line history as a historical reference | Endpoint reachable but returned 0 data points for sampled events | `research/owls_history_probe.py` |
| Positional candidate selection | Watched the stalest market and once fell back to a two-day-out total; replaced by a time-to-start window plus exact-pair requirement | commit `1ee67b7` |

## Open questions (ranked by value)

1. The pre-kickoff slate: only 110 rows / 10 sides / 2.14 side-hours were captured inside six
   hours of start, and price changes concentrate there. One bounded slate capture would
   close the last empirical gap (`docs/AUTONOMOUS_SLATE_OPERATION.md`).
2. Whether any *wide* family becomes testable with a different sharp source (user decision).
3. Settlement-state pricing for the measured scalar states (tennis exceptions ~4%).
4. Distribution monitoring on a growing dataset — the first pass found no implausible
   pattern (`research/distribution_monitor.py`).

## Recurring failure modes to remember

Line migration off a mapped strike; provider refresh clocks freezing for quiet markets;
exchange-wide lifecycle floods; naive datetimes (fail closed); stale-price references;
date-blind matching; fixture/contract drift between repositories. Each has a regression test.
