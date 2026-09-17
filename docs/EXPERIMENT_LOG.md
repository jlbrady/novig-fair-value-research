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
