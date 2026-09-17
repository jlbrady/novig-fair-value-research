# Current work-cycle report — 2026-09-17

## Completed

Audited existing live captures before new requests. Added a reproducible bounded overlap audit, typed full-settlement review with document provenance/hash checks, conservative expected-payout bounds, distinct diagnostic/economic edges and regression cases. Updated generated schemas and mapping/strategy versions. Preserved historical evidence.

## Tests

82 tests passed, including unknown settlements, missing evidence, invalid exceptional bounds, changed venue/provider document hashes, fee-induced rejection, repeated cursors and discovery page caps. Lint, formatting and deterministic synthetic replay passed. Reused recorded observations to reproduce all eight proposals without additional API reads.

## Findings

Four additional public market-page reads exhausted the cursor after the existing 100-market page: 415 unique spread tickers across 16 event tickers were observed. These pages span time and are not an atomic live census. Exact team aliases, half-point thresholds and rule-text pairs produced eight proposals corresponding to eight observed Owls events. Scheduled starts, event identity, provider settlement compatibility and fees are not approved; proposal counts are not successful mappings.

One additional Owls NFL snapshot returned 16 spread quotes. Its top-level freshness was 3 seconds, while quote timestamps were 1,364.11–51,603.55 seconds old on receipt (about 23 minutes–14.3 hours). All 16 fail the 15-second policy. This reveals conflicting levels of freshness evidence; it does not establish that unchanged prices are actually unavailable. See [Owls official API reference](https://www.owlsinsight.com/docs) for feed freshness fields.

Kalshi full spread terms allow exceptional fair-price payouts. Current software supports conservative payout bounds, but no evidenced live bound exists. [Pinnacle's official rule page](https://www.pinnacle.com/en/future/betting-rules) could not be retrieved in this environment (HTTP 451); indexed snippets suggest void/completion rules differ, but no full authoritative provider-rule document was retained or approved. The blocker remains unresolved.

## Current hypotheses

Sharp conditional probabilities may still contain useful information after conditioning and settlement differences are resolved. Long event last_update ages may reflect unchanged-price timestamps rather than source-feed staleness. Neither hypothesis has been established.

## Problems / uncertainties

No verified start-time mapping; no complete authoritative provider-rule capture; no evidenced exceptional-settlement probability bound; no account precision or exact-event fee override approval. A fresh feed heartbeat cannot certify each event. Prior 20-second WS snapshot validation observed no deltas; sustained live sequence continuity is still untested.

## Decisions

Keep rules_confirmed and fee_verified false; retain read-only operation. Unresolved settlement has null economic edges, never an assumed binary payout. If a supported bound becomes available, use the lower expected-payout bound before fees and buffers. Conditional binary edge is a diagnostic only. Synthetic approvals remain explicitly fictional. No eligible matched market currently exists, so current-cycle joint capture was deferred rather than recording economically invalid candidates. No demo order integration was introduced.

## Next highest-value step

Resolve source event-timestamp semantics and establish event-level current-price evidence with official documentation and a tightly budgeted repeated snapshot comparison. Do not relax freshness policy from aggregate feed age alone. Full settlement evidence remains mandatory before any signal approval.

## User action required

None for continuing read-only research. Demo API integration and demo trades remain a much later phase, after replay, data-quality, settlement, fee and risk evidence are ready.

## Cost / resource usage

Four public Kalshi page reads and one additional Owls request on existing access; later audit runs reused local captures. No subscription change, paid data purchase, cloud deployment or trading. Marginal billing cannot be inferred from the response; the Owls request may count against existing quota. No new paid infrastructure or model purchase.

## Goal status

The bounded engineering/audit cycle is complete. The immediate economic-comparison goal remains unresolved; zero live mappings or candidate approvals were produced. This is concrete negative integration evidence, not a rejection or confirmation of the durable pricing hypothesis.
