# Kalshi research plan

Primary hypothesis: sufficiently fresh sharp prices may predict executable Kalshi dislocations after applicable series fees, uncertainty, adverse selection, latency and liquidity. No alpha evidence yet exists.

1. Discover Kalshi sports series/events/markets through bounded public GETs. Record series fee metadata and contract rule text. Confirm whether an NFL main half-point spread has identical overtime/void/payout semantics to Owls, and review an explicit YES proposition. Do not transfer destination liquidity rankings from former memos.
2. Validate a signed WS handshake and one-market snapshot/delta capture with subscription sequence continuity, market lifecycle and known start time. Verify actual price_ranges and fractional count precision. Distinguish REST/raw observations from synchronized state.
3. Review selected-series fee type/multiplier and current schedule plus account rounding precision. Keep fee_verified false until complete. Benchmark Owls event quote age independently of top-level freshness.
4. Collect a short joint sample with one source/sport and fixed request budget. NFL spreads remain provisional; MLB moneylines, soccer EPL/UCL half-point goals totals and NBA spreads are challengers only after contract/coverage/depth audits. No calendar-triggered activation.
5. Study unique discrepancy episodes, subsequent Kalshi/reference movement, depth and useful-edge lifetime over multiple weeks. Use time-based validation and event/day clustering; exclude duplicate replays and disclose missingness. REST cadence cannot establish subsecond lead/lag.
6. Only then develop pessimistic fill replay and paper execution; no live orders or expensive feed purchase follows from synthetic regression tests.

Next primary task: one bounded Kalshi series/rules/liquidity audit with joint Owls sampling. Credentials are needed for WS capture, not public discovery.

Current cycle progress: bounded cached-plus-paginated discovery observed 415 spread markets across 16 events and eight unapproved source-team/line proposals. Implemented full-document provenance, conservative exceptional payout bounds and unscored unknown-settlement diagnostics. No eligible live comparison exists. See CURRENT_CYCLE_REPORT.md.

Next primary task: establish what Owls event last_update timestamps mean and whether any event-level evidence can certify currently available prices, using official documentation and a small fixed-budget observation comparison; do not weaken quote-age policy from feed heartbeat alone. Settlement probability evidence and authoritative full provider rules remain separate mandatory gates. Demo trading remains deferred.

Multisport end-to-end read-only capture and decision replay now work across NFL/MLB/EPL/WTA. See MULTISPORT_RESEARCH_REPORT.md and dated config/research_mappings.json. Next primary task is a budgeted automated observational recorder over longer windows, measuring per-event refresh intervals, price changes and episode-clustered forward markouts. Rare settlement is an explicit normal-resolution research assumption, not a capture blocker. Demo remains deferred.
