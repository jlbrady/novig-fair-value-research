# Improvement backlog

Work that is valuable but blocked, premature or larger than one cycle. Priorities:
**important** (do next), **worthwhile** (soon), **future** (only if evidence demands).
Anything requiring user authorisation is marked as such.

## Ranked next steps (2026-11-14 review)

The API is deployed, the frontend reads it, and the runner polls every minute. The binding
question is no longer infrastructure. It is whether any edge survives costs.

| Rank | Item | Evidence / reason |
| --- | --- | --- |
| 1 | Read `/api/v1/evaluation/closing-line` once ≥30 events have closed | 38 fee-clearing candidates were awaiting their close on 2026-11-14. A sustained positive event-clustered net CLV above its standard error is the only basis for a new strategy version with a smaller allowance stack. A CLV near zero or negative says the stack is justified and the Pinnacle-vs-Kalshi pregame approach has no edge. |
| 2 | Compute the fee at the simulated quantity | The census computes the fee for a 1-contract order (the cent-rounding worst case), but paper entries are about $10, or about 20 contracts. At a 0.41 ask that overstates the fee by about 0.3¢ per contract, and paper P&L inherits the overstatement. Store the fee basis with each observation so old and new definitions never mix in one column. |
| 3 | Near-start coverage for CLV | NHL produced 4,562 of 5,380 stale rejections on 2026-11-14 (Pinnacle event refresh older than 120 s). Check how many candidates end `censored` and, if it is common, give leagues with events starting within 45 minutes extra Owls slots within the 6/minute budget. |
| 4 | Alternate-line de-vig | Many top candidates are Kalshi alternate totals matched to Pinnacle alternate lines, whose vig is higher and less symmetric. Report CLV split by `main` versus `alternate` before trusting them. |
| 5 | Tennis retirement and NFL tie rules | Kalshi and Pinnacle may settle a retirement or a tie differently. This is rare, but the difference is an unmodelled settlement gap. |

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
