# Owls NFL freshness probe — 2026-09-17

Three successful read-only NFL snapshots ten seconds apart, 21:24:08–21:24:29 UTC. Exactly three requests; no retries, subscription changes or additional purchases. Raw responses and derived comparison remain in ignored local data.

| Snapshot | HTTP | Spread quotes | Aggregate age | Event refresh age |
| --- | --- | --- | --- | --- |
| 1 | 200 | 16 | 1s | 65s |
| 2 | 200 | 16 | 1s | 75–76s |
| 3 | 200 | 16 | 2s | 85–86s |

All 16 quotes retained the same prices/lines and quote timestamps across both transitions. Provider timestamps advanced, but refreshedAt/seenAt for all 16 board events did not advance. Quote timestamp age ranged roughly 12.5 minutes–14.7 hours. No price change was observed, so the test cannot demonstrate how last_update behaves when prices move.

The raw event records expose lastUpdate, seenAt, freshness.refreshedAt and refreshedAgeSeconds separately from aggregate freshness. These event observations are now retained during normalization for subsequent research. Older last_update can plausibly describe unchanged prices; it should not automatically be equated with unavailable quotes. However, aggregate age 1–2s did not certify that every event had been rechecked 1–2s ago: the event refresh fields were 65–86s old and aging during this window.

The [official Owls documentation](https://www.owlsinsight.com/docs) describes lastDataAgeSeconds as sport-wide feed activity and documents aggregate freshness. The observations suggest different price-update and event-refresh clocks; exact event-field semantics still require confirmation. This test provides no independent Pinnacle price comparison or long-term availability evidence.

Decision: retain Owls as a provisional read-only research source. Do not abandon it because prices remain unchanged, and do not certify every quote from aggregate freshness alone. Keep the 15s scoring gate unchanged in this cycle; even an event-refresh interpretation would fail that threshold for this sample. No trading readiness follows. Next source validation should observe an actual event refresh/price change or establish authoritative event-refresh semantics under a fixed budget; use separate price-change age, event-refresh age, feed age and receipt age in any later policy revision. Settlement and fee approvals remain independent blockers.
