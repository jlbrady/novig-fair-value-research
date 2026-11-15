# Improvement backlog

Work that is valuable but blocked, premature or larger than one cycle. Priorities:
**important** (do next), **worthwhile** (soon), **future** (only if evidence demands).
Anything requiring user authorisation is marked as such.

## Ranked next steps (updated 2026-11-14, 21:00 ET)

Strategy history today: 2.0.0 (strict EV, proportional de-vig), 2.1.0 (robust de-vig),
2.2.0 (0.5¢ drift haircut; opened no trades), 2.3.0 (haircut back to zero, owner decision).
Infrastructure: withdrawn alternate lines dropped before pricing (`32e91c7`) and the 9
affected trades flagged (`entry_audit`); SQLite WAL and observation indexes (observation
listing 4–10 s → ~0.4 s); hourly gzip rotation of raw archives.

### Evidence so far (2026-11-15 ~01:45Z)

| Measure | Result | Read it as |
| --- | --- | --- |
| Candidate CLV, `clv-v1` (38 events, all data) | +0.03¢ ± 0.20¢ | no taker edge |
| Candidate CLV after the fix (`entered_after=2026-11-15T00:22:00Z`, 6 events) | +2.6¢ ± 1.8¢ | far too small |
| Paper-trade CLV, `clv-trades-v1`, valid entries (22 events) | −0.25¢ ± 0.40¢; fair moved −0.96¢ after entry | no taker edge |
| Withdrawn-line trades (7 events) | "+0.73¢" | meaningless: their closes were often the same ghost line |
| Realized (11 settled) | +$29.99 (two longshot wins) | noise |
| Maker simulation `maker-sim-v0`, margin 0 (808 orders, 342 closed) | 8% filled; filled bids +0.44¢ ± 0.42¢ (15 events); fair moved −0.57¢ after fill | adverse selection is real |
| Maker simulation, margin 0.5¢ | 6% filled; **+1.05¢ ± 0.38¢ (12 events)**; main lines +0.52¢ ± 0.43¢ | the only positive lead; 4 margins tested, so partly luck |
| Same sides bought at the ask | −2.09¢ ± 0.04¢ (66 events) | the taker cost: spread + 1.75¢ fee |

Kalshi fees (public `GET /series`, 2026-11-14): every series we trade (NBA, NFL, NHL,
NCAAF game/spread/total) is `quadratic_with_maker_fees` with multiplier 1, so a resting
order pays 0.0175 × P × (1−P) (a quarter of the taker fee), not zero.

| Rank | Item | Evidence / reason |
| --- | --- | --- |
| 1 | Prospective maker paper strategy — **running from 2026-11-15** (`ssd-paper-maker` 1.0.0) | Evaluate only by the pre-registered rule in `docs/PAPER_DEMO_CONTRACT.md` (30 closed events with fills). Original plan: turn `research/maker_simulation.py` into a live paper strategy (`ssd-paper-maker`) that records a resting bid each cycle (margin 0.5¢), cancels on adverse moves, and fills by the same conservative rule from the next `/markets` snapshots. Run it beside the taker strategy so its result accumulates out of sample; the 12-event lead must survive data it was not chosen on. No extra provider requests: it reads the snapshots the runner already fetches. |
| 2 | Re-run both CLV reports after Sunday's NFL slate | `/api/v1/evaluation/closing-line?entered_after=2026-11-15T00:22:00Z` and `/api/v1/evaluation/closing-line/trades` (clean rows); `python3 research/maker_simulation.py` on the server. Also check the `censored` share near kickoff. |
| 3 | Persistence filter | Require an edge on two or three consecutive cycles before entry; test offline with the reports above first. |
| 4 | Shrink the fair toward the Kalshi mid | Pinnacle moved against entries by ~0.5–1¢ while Kalshi barely moved: the venue price carries information. Fit `w × Pinnacle + (1 − w) × Kalshi mid` once a few hundred events have closed. |
| 5 | Stake sizing | Fractional Kelly on the edge, only once ranks 1–2 show a positive edge. |
| 6 | Disk | Done 2026-11-15: deploys keep the newest 3 backups of each kind (owner-approved; 4.46 GB freed), raw archives rotate hourly with gzip. Remaining growth is the database, ~28 MB/hour; revisit observation archiving when free space falls below 15 GB. |
| 7 | Opportunities endpoint latency | 1.3–2.3 s per 200-row page (latest-observation subquery and metrics per opportunity); the frontend cache hides it. |
| 8 | Tennis retirement and NFL tie semantics against Pinnacle | Kalshi pays scalar on a retirement (settled correctly); Pinnacle's reference assumes its own rules. |
| 9 | Frontend | `origin/codex-customizable-dashboard-preview` (2 unmerged commits, home board) needs an owner decision. |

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
