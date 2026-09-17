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
