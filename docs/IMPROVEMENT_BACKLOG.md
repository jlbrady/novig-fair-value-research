# Improvement backlog

Work that is valuable but blocked, premature or larger than one cycle. Priorities:
**important** (do next), **worthwhile** (soon), **future** (only if evidence demands).
Anything requiring user authorisation is marked as such.

## Ranked next steps (updated 2026-11-14 evening)

Done today: strict-profit strategy with a real-size fee (`ssd-paper-ev` 2.0.0), then robust
de-vig (2.1.0); per-event cap; main/alternate split everywhere; closing-line report;
settlement rotation and scalar payouts; synthetic rows purged; CI and `scripts/deploy.sh`.

| Rank | Item | Evidence / reason |
| --- | --- | --- |
| 1 | Evaluate the first settled results by version | The 27 `2.0.0` positions (proportional de-vig, mostly 8–28¢ longshots) are a control group against `2.1.0`. Compare realized P&L to `settled_expected_net_pnl`, by version and by line source. Twenty-seven correlated-by-slate bets prove nothing either way; read them together with closing-line value. |
| 2 | Closing-line value once 30 or more events have closed | `/evaluation/closing-line` with `by_line_source`. Alternate-line candidates dominate: Pinnacle prices its alternate-total ladder formulaically, giving identical prices across games (for example Over at 0.4417 on two different NCAAF games). Trust `main` results first. |
| 3 | Near-start coverage | Check the share of candidates that end `censored`. NHL contributes most stale-reference rejections. If censoring is common, give leagues with an event starting within 45 minutes extra Owls slots. |
| 4 | Monthly Owls guard | Owls reports `x-ratelimit-remaining-month` (299,137 on 2026-11-14, about 34 days at the current 6/min). The runner budgets only 6-hour windows. Throttle to one read per cycle when the remaining count would not last to the reset. Exhaustion stops data collection; it would not incur charges, because overage is not enabled. |
| 5 | Deploy downtime | `scripts/deploy.sh` recreates the API container even for runner-only changes, which causes about 10 s of 502s, covered by the frontend's retry. Build first, then recreate only the services whose image changed. |
| 6 | Tennis retirement and NFL tie semantics against Pinnacle | Kalshi pays scalar on a retirement (now settled correctly). Pinnacle's reference price assumes its own rules, so the fair value of such matches is slightly mis-specified. |
| 7 | Frontend | `origin/codex-customizable-dashboard-preview` (2 unmerged commits, home board) needs an owner decision. NBA logos from cdn.nba.com fail, and that predates this work. |

## Blocked — needs the user

| Item | Priority | Blocker | What unblocks it |
| --- | --- | --- | --- |
| Sharp source covering props / wide families | worthwhile | New subscription (spending) | The only reopening condition for the broader hypothesis |
| Account fee precision / rebate tier | future | Account-holder action | Confirms whether the conservative $0.01 model can be tightened |

## Worthwhile — no blocker

| Item | Priority | Notes |
| --- | --- | --- |
| Pre-kickoff slate capture | important | Use `research/slate_runner.py` guidance in `docs/AUTONOMOUS_SLATE_OPERATION.md`; ≤4 h, ≤1,500 Owls requests, one WebSocket; report sides, side-hours and fee/allowance clears |
| Grow the calibration sample | worthwhile | Every settled matched contract feeds `research/outcome_calibration.py`; the power floor (≈2,401 sides for 0.02) is the honest bar |
| Run the distribution monitor per captured batch | worthwhile | `research/distribution_monitor.py` writes `data/derived/distribution_monitor.json`; treat new warnings as bugs until explained |
| Generate frontend fixtures from `api/examples/*.json` | worthwhile | Copies are currently byte-identical by hand; a cross-repo check should fail when they diverge (Astra question Q4) |
| Schema-level `environment` default + enum in OpenAPI | worthwhile | The runtime default (`live`) is tested but the schema shows `null` |
| Event-scoped listing / cursor pagination | future | Only if the frontend asks; offset pagination is fine at current volume |

## Premature — do not start without evidence

| Item | Why it waits |
| --- | --- |
| Postgres migration | SQLite is sufficient locally; nothing assumes it, and switching buys nothing until multi-process writes exist |
| Materialised performance aggregates | Derived-from-trades maths is fast enough; caching adds a state-consistency problem |
| Multi-source fair-value weighting | Only one sharp source is licensed; weighting needs a second independent source to be meaningful |
| Live/in-play strategy work | Out of the pregame research scope; the settlement and latency model is not ready |
| Cloud infrastructure beyond a single API container | No load evidence; the MVP is a read-only dashboard |

## Explicitly not planned

Order submission, cancellation, autonomous trading, paid-feed purchases without a measured
case, a sports-prediction model, or anything that would weaken the settlement, freshness,
fee, mapping or liquidity gates.
