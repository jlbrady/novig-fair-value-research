# Kalshi assumptions register

| Assumption | Status |
| --- | --- |
| Sharp external probabilities identify durable executable Kalshi edge | Entirely untested economic hypothesis |
| NFL half-point main spreads lead the initial universe | Prior, not measured Kalshi depth/coverage evidence |
| Reviewed YES/NO proposition matches full-game handicap and void/overtime rules | Required independent review; live config unverified |
| Owls Pinnacle per-event timestamps/freshness reflect meaningful source age | Vendor claim; benchmark against captured observations |
| General taker quadratic .07 and multiplier 1 apply to chosen series | Illustrative config; selected series/schedule/account precision must be reviewed |
| Single-fill conservative alignment without rebate is adequate initial allowance | Research approximation; exact fills require fee accumulator model |
| Aggregated WS sid/seq proves local continuity | Check subscription sequence; invalidate on any gap/reconnect/lifecycle uncertainty |
| 15s source age, .02 uncertainty floor, current cost allowances, 10% depth and two ticks | Conservative provisional assumptions; not calibrated or optimized |
| Calendar dates and old sport/source rankings transfer to Kalshi | Not assumed; actual coverage/liquidity/rules govern next experiment |

No outcome result, calibration, fill probability or profitability has been measured. Historical assumptions are preserved in the archive and are superseded here.

Fee review must cover the exact event as well as its series, including event-level overrides. `event_fee_update` invalidates readiness pending authoritative fee/rules reconciliation; no live coordinator is claimed. See [Kalshi lifecycle documentation](https://docs.kalshi.com/websockets/market-and-event-lifecycle).

Current-cycle observations: the second Owls snapshot had top-level freshness age 3 seconds but event quote timestamp ages 1,364–51,604 seconds. Every quote fails the current 15-second policy. Older last_update values may measure unchanged-price age rather than stale availability; this distinction is unresolved and is not grounds to relax the gate.

Complete NFL spread terms include exceptional nonbinary fair-price settlement. A probability bound covering all provider/venue conditioning mismatches is currently unavailable; live scoring stays unapproved. A mathematical bound implementation is not empirical validation.

Owls three-query follow-up: stable prices and quote timestamps with advancing aggregate feed time; event refreshedAt/seenAt remained unchanged and event refresh ages were 65–86 seconds. See docs/OWLS_FRESHNESS_PROBE.md. Distinguish price-change age from event-refresh/feed age; no freshness gate was relaxed and no new live mapping approved.

User-authorized multisport conditional research treats rare exceptional settlement as an explicitly unpriced tail risk rather than a capture/matching blocker. No exceptional-probability value or unconditional trade approval is inferred. Nine profiles are supported; five exact-start mappings across NFL/MLB/EPL/WTA were sampled. API series/event fees were checked; account precision remains a conservative .01 assumption. Provider refreshedAt is the opted-in event re-observation proxy, not independently certified source verification. All sampled source refresh ages exceeded the provisional research 120s threshold.

- Offline forward diagnostics use receipt-time as-of observations, not source-event timestamps or hypothetical fills. Zero carried-forward movement need not imply a fresh update. Consecutive economic-state clustering does not make samples independent. Targets beyond capture end and stale/invalid endpoints remain unscored.

Longer-window evidence (2026-09-17): provider event-refresh timestamps do advance and source prices do change inside observation windows; observed advance intervals of 46–63s are upper bounds set by poll cadence, so the true upstream period is unknown but no longer assumed to exceed the 120s research policy. Refresh cadence is event-specific and time-varying: in the 23:04 UTC window 990 of 1,566 rows had references inside the 120s policy (selected by observed refresh age), whereas positionally selected events were 247–5,761s stale. Kalshi `market_lifecycle_v2` is exchange-wide and mostly unrelated to subscribed markets; it must not be read as market-local activity. Kalshi displayed ladder size (e.g. 1.94M contracts at one level) is not reconciled with per-order or fee-tier execution limits.

Cycle 9 evidence (2026-09-17/18): the configured allowance stack, not the taker fee, sets the bar — a conditional candidate needs a raw edge of 0.055 (MLB) to 0.065 (NFL/EPL/WTA) per $1 payout, while the best fresh-reference raw edge observed is +0.00232. `refreshedAt` is an observation clock and `lastUpdate`/`source_timestamp` is the price clock; of 534 gated poll-observations, 478 carried a price timestamp older than 120s. Realised Kalshi trades measured from the public `GET /markets/trades` endpoint show median prints of 18–43 contracts and maxima of 8.9k–77k, so displayed ladder size is not executable size. Owls `GET /api/odds/history` returned HTTP 200 with zero data points for three sampled events and two markets, so line-history coverage for these events is unresolved and cannot be assumed.

Alternate-line assumptions (2026-09-18, from captured payloads): Pinnacle publishes a bounded `alternateLines` set per outcome with `{point, price}` and typically excludes the current main line from it. A mirrored half-point pairing (home `-p` against away `+p`, or an identical total point on both sides) is assumed to describe the same event, period and strike as the Kalshi contract, exactly as the main line does; unpaired, integer, quarter-point and main-duplicating points are not used. The provider supplies no per-line timestamp, so an alternate quote inherits the market-level `last_update` — the same clock the main line uses. That is a real limitation: an alternate line could in principle be quoted but not refreshed while the market clock advances, so an alternate-line reference is weaker evidence than a main-line one and is labelled with `line_source` everywhere. De-vigging an alternate pair is assumed legitimate, and in the one measured case its total vig (2.55%) was close to the main line's (2.44%).

Cycle 10 findings that replace earlier assumptions:

- **Maker fees are not free.** The primary fee schedule documents `round up(M x 0.0175 x C x P x (1-P))` for resting orders with `M` defaulting to 0 unless a series indicates otherwise, and all mapped sports series report `quadratic_with_maker_fees`; maker fees were enabled 2026-08-20. Per-series maker multipliers could not be read from the schedule's two-column table, so the maker fee is bounded at multiplier 0 and at the series value rather than assumed. Any prior statement that resting fills avoid fees is superseded.
- **Price-clock activity and the provider refresh clock are coupled in the saved sample.** Across 6,237 consecutive poll pairs no price changed while the refresh clock was frozen; 115 observed changes all coincided with a refresh advance and clustered near start. A frozen refresh clock is therefore treated as "quiet" rather than "unavailable" for *selection*, while the 120s scoring freshness gate is unchanged.
- **The maker fill question is measurable from prints, not assumed.** Aggressor side is recorded on public trades, so a resting-order fill can be counted directly. Measured fills do not constitute a fill-probability or adverse-selection model, and no favourable fill assumption is authorised by them.
- **The binding constraint is the 0.045 allowance stack.** Taker entry is rejected on the fee alone; passive entry clears the fee and fills but still fails the stack. Reducing that stack requires outcome evidence at the order of 2,401 settled contract sides for the 0.02 uncertainty allowance alone, so the stack stays as recorded until such evidence exists.
