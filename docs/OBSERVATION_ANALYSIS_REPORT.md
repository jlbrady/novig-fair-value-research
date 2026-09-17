# Offline observation analysis — 2026-09-17

## Completed and autonomous cycle

Adopted KALSHI_GUIDING_PROMPT_UPDATED_2.md as the governing specification and reconciled its inherited state with the newer multisport evidence and existing user restrictions. Preserved its Autonomous Progress Protocol. No completed external discovery was repeated.

Question: can repeated synchronized observations become auditable episode/forward-price diagnostics without overstating sample size or borrowing future prices? This matters before longer capture: the earlier 850 rows are heavily clustered. Budget: existing saved capture only, zero API requests, no spending or trades.

Implemented nfr.observations and research/analyze_multisport_sample.py. The script selects the successful capture interval and mapped tickers, verifies its expected count, replays all decisions, rejects conflicting duplicate IDs and analyzes each ticker/contract side separately. Consecutive states preserve price, available size, fee/configuration/mapping and eligibility changes while ignoring timestamp/age increments that do not change gates. Candidate episodes begin only when conditional eligibility changes into candidate status.

## Dataset and method

Five contracts across NFL/MLB/EPL/WTA, 2026-09-17T21:36:57.808004Z–21:37:44.517635Z. Input: data/derived/live_opportunities.jsonl and latest_multisport_sample.json. Output: data/derived/multisport_observation_analysis.json, reproducible via `.venv/bin/python research/analyze_multisport_sample.py`.

For each state onset, evaluate +1/+5/+30/+60/+300-second targets. Only observations received at or before a target can supply its as-of value; later observations never backfill. Targets after capture end are censored. A bid movement requires READY books, active/pregame knowledge and valid book age at both endpoints. Reference movement requires valid fair values and event/source timestamp ages within the recorded policy at both endpoints. No interpolation or relaxed freshness limits.

Success: deterministic analysis/replay, repeated-state clustering, correct censoring and no future-price leakage. Rejection: conflicting IDs, count mismatch or replay mismatch. Inconclusive economics: insufficient fresh references, price changes or sustained windows. This sample satisfies engineering success and remains economically inconclusive.

## Findings and current hypotheses

- 850 unique observations replayed exactly; zero duplicate IDs in this capture.
- 43 consecutive economic states across ten contract sides, primarily reflecting capacity changes. States remain correlated; they are not 43 independent experiments.
- Zero conditional candidate episodes.
- 215 requested forward diagnostics: 137 censored by capture end and 78 valid bid movements, all zero.
- Zero valid reference movements because the selected reference observations were stale under the recorded research policy.

Hypothesis still worth testing: longer observations may reveal event refresh advances and source/book price changes that the short capture missed. Neither durable provider unreliability nor profitable lead/lag behavior is established.

## Tests

98 tests pass; lint and formatting pass. New regression cases check no future backfill, capture-end censoring, duplicate/conflicting decision IDs, repeated-state clustering, invalid/stale mark exclusions and contiguous candidate episode counting. Saved data analysis independently checks all 850 full-input decision replays.

## Assumptions, problems and red-team objections

Receipt-time as-of values measure locally available information, not true source-event time. Book age thresholds, event-refresh interpretation and account rounding remain provisional. A carried-forward quote can yield zero movement without any intervening update; no update rate can be inferred from that zero alone. Output retains as-of decision IDs for inspection. Bid changes do not imply hypothetical fills or net P&L; no spread-crossing, exit fee or execution model is asserted. These are conditional normal-settlement diagnostics, not unconditional EV. State clustering does not correct all time/event dependence or provide statistical inference. The capture is too short to evaluate longer horizons or source quality.

## Decisions and remaining uncertainties

Build and validate analysis on existing evidence before consuming more provider quota. Keep stale-source reference marks unavailable and preserve all execution gates. Rank next uncertainties: (1) actual event refresh/price-change intervals over longer windows; (2) discrepancy persistence and forward movement when fresh observations exist; (3) sustained raw-frame replay/reconnect/lifecycle reconciliation; (4) full settlement/account precision needed for eventual execution approval.

## Why I stopped and recommended resume point

A new end-to-end offline episode/markout capability has been implemented, tested and applied to the real capture. This satisfies the updated prompt's meaningful-progress condition. The next iteration is a new longer-window collection phase, rather than another pass over this short dataset.

Primary next task: implement an enforced quota/request/time-budgeted longer-window recorder, revalidate dated mappings and measure provider event refresh advances and actual source price changes; feed the resulting capture into this analysis. No reason exists to repeat the short capture merely to produce more clustered rows.

User Action Required: None.

## Cost / resource usage

Zero external requests, purchases, cloud resources or trades this cycle. Local tests and analysis only; no separately invoked expensive research model. The Odds API incorporation remains stopped and demo trading remains deferred.
