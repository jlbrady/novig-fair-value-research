# Archived Novig-era context — not current Kalshi guidance

# Experiment log

## E001 — Offline deterministic first-cycle pipeline (2026-09-17)

**Hypothesis:** exact mapping and timestamped market-state inputs can deterministically produce auditable candidate/rejection observations.

**Why it could work:** a small typed pipeline can preserve the relevant semantic, price, freshness and lifecycle information without execution infrastructure.

**Dataset / universe / dates:** eleven synthetic NFL pregame moneyline replay scenarios, one fabricated Bills–Chiefs event, receipt times on 2026-09-17 and scheduled start 2026-09-20. No real market observation or settlement label.

**Method:** normalize two-sided source prices, exact-match independently supplied Novig semantics/indices, proportional de-vig, derive binary asks from opposing bids, apply conservative allowances and record both outcome decisions. Replay each fixture twice and compare complete canonical JSON.

**Assumptions:** fixture settlement agreement and explicit full-game period; legal-tick subset is synthetic; uncertainty/cost buffers are illustrative. See assumptions register.

**Potential leakage / artifacts:** prices and timing intentionally engineered; no unbiased sampling, sequence numbers, queue simulation or source latency truth. Correlated observations from a single fabricated event cannot estimate strategy performance.

**Metrics / results:** generated scenario counts and edge/freshness distributions are in INITIAL_RESEARCH_REPORT.md. Automated tests cover all specified first-cycle replay conditions, normalization/mapping errors, book arithmetic, persistence and mocked HTTP contracts.

**Interpretation:** engineering feasibility demonstrated offline; economic hypothesis remains completely untested.

**Red-team objections:** token/WS snapshot schemas are not authenticated; source last_update is not actual sharp-source event time; provider cadence may erase signal; displayed liquidity may vanish; tie/void rules may differ; uncertainty is not calibrated; engineered prices make positive candidates inevitable in some fixtures.

**Decision:** retain this baseline as regression evidence only. Do not count it as live opportunities, ROI or lead/lag evidence.

**Next experiment:** E002, short authenticated joint Novig/Pinnacle recording window with metadata/rules and continuity audit before any forward-movement analysis.

## E002a — Owls/NFL spread preparation (2026-09-17)

**Hypothesis:** dedicated sharp-feed payloads can be captured and mapped to identical half-point NFL spread contracts without losing odds format, sign, timestamps or freshness evidence.

**Why it could work:** the official SDK supplies a normalized event/book/market envelope; explicit home-anchored lines and rule confirmation prevent semantic ambiguity.

**Dataset / universe / date:** SDK-shaped synthetic Owls response plus one fabricated NFL half-point spread replay, 2026-09-17; no authenticated feed sample.

**Method:** raw-before-SDK-parse HTTP capture, American-to-decimal conversion, full-game/home-handicap mapping, proportional de-vig and uncertainty/depth/spread gates; preserve prior moneyline regressions independently of active config.

**Assumptions / leakage:** engineered prices and five-second follow-up; explicit synthetic rules and HOME_HANDICAP convention; no observed provider latency, live coverage, independent source quality or fill evidence.

**Metrics / results:** spread replay yields four outcome observations, one candidate and three NO_TRADE observations. All 68 current tests pass, including stale/missing metadata, auth/errors/schema retention, signed-strike/push rejection, related-source consensus rejection and small-depth/wide-spread cases. Lint/format validation passes. Earlier eleven-scenario baseline remains separately reported.

**Interpretation:** new source and priority market are ready for credential-driven schema validation, not a production strategy. Missing live settlement confirmation intentionally prevents validated real mappings.

**Red-team objections:** freshest top-level meta may hide old event prices; book timestamps can be cache times; main-line labels and void rules may differ; related feeds exaggerate consensus; REST cadence cannot resolve shorter edge lifetimes; displayed liquidity is not guaranteed executable.

**Decision / next experiment:** adopt Owls/NFL spread as provisional research focus. Next run a bounded authenticated joint recorder audit, with actual payload, lifecycle/bootstrap and resolution-rule checks before studying signal persistence. No purchases or trading initiated.
