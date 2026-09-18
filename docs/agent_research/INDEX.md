# Agent research index

Durable, evidence-backed results produced by delegated workers or by the parent while
integrating them. The canonical project documents (`DECISION_LOG.md`,
`EXPERIMENT_LOG.md`, `ASSUMPTIONS.md`, cycle reports) remain authoritative; reports here
are provenance. Status values: CURRENT / PARTIALLY_SUPERSEDED / SUPERSEDED / INVALIDATED.

| Date | Area | Question | Result | Status | Report |
| --- | --- | --- | --- | --- | --- |
| 2026-09-18 | red_team | Can the taker-fee rejection be falsified from saved evidence? | Not falsified; fee model reproduces all 21 published schedule rows; stale-price misuse of `trade_dislocation` found and fixed | CURRENT | [red_team/2026-09-18_taker_fee_bound_falsification.md](red_team/2026-09-18_taker_fee_bound_falsification.md) |
| 2026-09-18 | economics | Do maker fills and outcome calibration rescue the framing? | No: maker fee is 0.0175 x M x P x (1-P) with M default 0; passive fills were measured, not assumed; allowance stack must fall 62-71%, needing ~2,401 settled sides | CURRENT | [economics/2026-09-18_maker_fills_and_calibration_power.md](economics/2026-09-18_maker_fills_and_calibration_power.md) |
| 2026-09-18 | freshness | Does a frozen provider refresh clock mean the price is stale? | No: 0 of 6,237 poll pairs changed price while the refresh clock stayed frozen; frozen = quiet | CURRENT | [freshness/2026-09-18_refresh_price_coupling.md](freshness/2026-09-18_refresh_price_coupling.md) |
| 2026-09-18 | economics | Is the Kalshi fee model correct, and can the schedule be read? | Yes: retained PDF sha256 `c326a69f…` states taker `M x 0.07 x C x P x (1-P)`, maker `M x 0.0175 x C x P x (1-P)`, M default 0 for maker; 42/42 row checks matched | CURRENT | [economics/2026-09-18_kalshi_fee_schedule.md](economics/2026-09-18_kalshi_fee_schedule.md) |
| 2026-09-18 | freshness | When does the provider drop or freeze events around kickoff? | Kalshi main line can migrate off a mapped strike (alternates retain it); refresh clocks freeze for quiet events and reactivate near start | CURRENT | [freshness/2026-09-18_provider_availability_and_line_migration.md](freshness/2026-09-18_provider_availability_and_line_migration.md) |
| 2026-09-18 | experiments | What does a fresh matched MLB moneyline show? | 55-minute capture, 5,286 rows, 880 fresh, max raw edge +0.29c vs 0.055 required (19x short); 3 source moves, 2 venue responses, both one-tick and directionally unaligned | CURRENT | [experiments/2026-09-18_minlaa_moneyline_capture.md](experiments/2026-09-18_minlaa_moneyline_capture.md) |
| 2026-09-18 | experiments | Are Kalshi's own prices calibrated? | Yes within sampling error: at T−60min, 52 markets, Brier 0.115, bucket outcome rates track mean prices; only mild longshot tilt (0.028 vs 0.000, n=9) | CURRENT | [experiments/2026-09-18_kalshi_own_calibration.md](experiments/2026-09-18_kalshi_own_calibration.md) |
| 2026-09-18 | settlement | How often does Kalshi settle at a non-binary fair price in our own series? | Real and league-specific: 4 of 100 WTA events settled scalar; zero in 100 MLB / 100 NFL / 50 EPL events (rule-of-three bounds, not zeros) | CURRENT | [settlement/2026-09-18_exceptional_settlement_history.md](settlement/2026-09-18_exceptional_settlement_history.md) |
