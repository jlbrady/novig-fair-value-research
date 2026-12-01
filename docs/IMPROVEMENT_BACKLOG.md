# Improvement backlog

Work that is valuable but blocked, premature or larger than one cycle. Priorities:
**important** (do next), **worthwhile** (soon), **future** (only if evidence demands).
Anything requiring user authorisation is marked as such.

## Live trading follow-ups (v1.0.0, 2026-12-01; not started)

Recorded at the v1.0.0 release; none is a fix shipped in that release.

| # | Item | Why |
| --- | --- | --- |
| L1 | Ed25519 trade keys | Kalshi's default key type; the signer supports RSA-PSS only, so new keys must be created as RSA (`docs/SERVER_OPERATIONS.md` §8). |
| L2 | Deploy backup with live writers | SQLite's online backup restarts on every write; the executor heartbeat (5 s) means `scripts/deploy.sh` needs `executor runner` stopped first. Options: pause writers inside `deploy.sh`, use `VACUUM INTO`, or write the heartbeat less often / outside the DB. |
| L3 | First live order review | The Create Order V2 format was first exercised live; review the first orders (side, price, fees) against the Kalshi app and record the result here. |
| L4 | Open-position risk in the daily limit | The $100 limit counts realized P&L; decide whether open exposure should count too. |

## Ranked next steps (updated 2026-11-15, 18:30 ET)

Strategy history today: 2.0.0 (strict EV, proportional de-vig), 2.1.0 (robust de-vig),
2.2.0 (0.5¢ drift haircut; opened no trades), 2.3.0 (haircut back to zero, owner decision).
Infrastructure: withdrawn alternate lines dropped before pricing (`32e91c7`) and the 9
affected trades flagged (`entry_audit`); SQLite WAL and observation indexes (observation
listing 4–10 s → ~0.4 s); hourly gzip rotation of raw archives. Later on 2026-11-15:
`ssd-paper-maker` 1.0.0 ran and was retired (stale-reference defect; no edge once stale bids
are cancelled).

**The main open risk is reference lag.** News (injuries, scratches, lineups) reaches Kalshi
traders within seconds; we see Pinnacle once a cycle (~60 s) and accept a reference up to
120 s old. After taker entries the Pinnacle fair moved −0.97¢ toward Kalshi while Kalshi
moved +0.37¢ (41 clean closed trades): the gap usually closes by Pinnacle catching up, i.e.
Kalshi was right first. Our "edges" are partly the market knowing something our reference
does not yet show. Ranks 1–4 attack this, offline first.

### Evidence so far (2026-11-15 ~23:30Z)

| Measure | Result | Read it as |
| --- | --- | --- |
| Candidate CLV, `clv-v1` (38 events, all data) | +0.03¢ ± 0.20¢ | no taker edge |
| Candidate CLV after the fix (`entered_after=2026-11-15T00:22:00Z`, 6 events) | +2.6¢ ± 1.8¢ | far too small |
| Paper-trade CLV, `clv-trades-v1`, valid entries (22 events) | −0.25¢ ± 0.40¢; fair moved −0.96¢ after entry | no taker edge |
| Withdrawn-line trades (7 events) | "+0.73¢" | meaningless: their closes were often the same ghost line |
| Realized (11 settled) | +$29.99 (two longshot wins) | noise |
| Maker simulation `maker-sim-v0`, margin 0 (808 orders, 342 closed) | 8% filled; filled bids +0.44¢ ± 0.42¢ (15 events); fair moved −0.57¢ after fill | adverse selection is real |
| Maker simulation, margin 0.5¢ | 6% filled; **+1.05¢ ± 0.38¢ (12 events)**; main lines +0.52¢ ± 0.43¢ | the only positive lead; 4 margins tested, so partly luck |
| Maker simulation `maker-sim-v1`, stale bids cancelled after 120 s, margin 0.5¢ | 41 fills, every fill scored: **−0.06¢ ± 0.41¢ (19 events)**; Kalshi-mid check −0.76¢ ± 0.44¢ | the maker lead was survivorship; no edge |
| Paper-trade CLV, `clv-trades-v1`, clean entries, 2026-11-15 23:30Z (42 events) | −0.20¢ ± 0.28¢; Pinnacle fair moved −0.97¢ after entry, Kalshi +0.37¢ | no taker edge; the reference lags the venue |
| `ssd-paper-maker` 1.0.0 live (20 fills) | 10 fills on bids unconfirmed 15 min – 15 h; 7 censored out of the score | retired 2026-11-15 |
| Same sides bought at the ask | −2.09¢ ± 0.04¢ (66 events) | the taker cost: spread + 1.75¢ fee |

Kalshi fees (public `GET /series`, 2026-11-14): every series we trade (NBA, NFL, NHL,
NCAAF game/spread/total) is `quadratic_with_maker_fees` with multiplier 1, so a resting
order pays 0.0175 × P × (1−P) (a quarter of the taker fee), not zero.

| Rank | Item | Evidence / reason |
| --- | --- | --- |
| 1 | **Reference-lag study (offline harness)** — built 2026-11-15, `research/lag_study.py`, results in `docs/LAG_STUDY.md` | One read-only script over stored observations + raw Kalshi snapshots that replays every taker candidate and scores each filter below by closing-line value, clustered by event, against the unfiltered baseline. Pre-register each filter's single threshold before looking; report every filter tried. No provider requests. |
| 2 | Kalshi-move ("news") guard | Skip an entry when the Kalshi side's mid or last price moved by ≥ N¢ since the previous cycle (or ≥ N¢ within the reference's age) while the Pinnacle fair did not. That is the signature of news our reference has not shown yet. Tested in rank 1; ship as a new taker version only if it improves CLV by ≥ 2 SE. |
| 3 | Edge-size sanity cap — **studied 2026-11-15: no cap** (only 1 of 95 candidates since the withdrawn-line fix has a raw edge ≥ 4¢) | Very large apparent edges (DAL@CLE +23¢) have almost always been stale or withdrawn references, not opportunities. Measure CLV by raw-edge bucket in rank 1; cap or require extra freshness above the bucket where CLV turns negative. |
| 4 | Blend the fair toward the Kalshi mid | Since Kalshi tends to lead, use `w × Pinnacle + (1 − w) × Kalshi mid`; fit `w` on the rank 1 data (needs a few hundred closed events for a stable fit). Shrinks fake edges, and any real ones. |
| 5 | Persistence filter | Require the edge on two or three consecutive cycles. Cheap to test in rank 1, but it lengthens exposure to lag, so it may hurt; test, don't assume. |
| 6 | Reference age at entry — **studied 2026-11-15: keep 120 s** (30 s limit z = −1.31, short of 2 SE; reference age median 65 s, p10 38 s, so much of the lag is upstream) | Report CLV by reference age at entry (0–30, 30–60, 60–120 s) and Owls' own refresh cadence. Only if losses concentrate in older references, tighten the 120 s limit or poll Owls more often **within the existing 300k/month plan** (no extra spending). |
| 7 | Retired maker: labels and flags — **done 2026-11-15** | Headline totals still sum taker and the retired maker. Flag the 10 stale-reference maker fills via `entry_audit` (flag, don't delete), label the Results maker panel "Retired", and show taker-only totals first. |
| 8 | Stop rule for the taker | Pre-register now: if taker clean CLV is still ≤ 0 at 100 closed events after any rank 2–5 change ships, stop opening new taker paper trades and report the null result rather than keep tuning. |
| 9 | Home dashboard slow loads — **done 2026-11-16** (frontend #14–#16: page renders a cached board at once and rebuilds it with `after()`; measured 0.3–1.5 s loads, board ≤ 86 s old) | Correct since frontend #12, but about every 2 min one visitor waits 5–9 s while the board rebuilds (Vercel's background refresh fails). Serve the cached board immediately with its "Last sync" time and let the client fetch a fresh one on mount. |
| 10 | Re-run CLV reports after each big slate | `/api/v1/evaluation/closing-line/trades` (clean rows) and `?entered_after=2026-11-15T00:22:00Z`; watch the `censored` share near kickoff. Routine, not a project. |
| 11 | Stake sizing | Fractional Kelly on the edge, only once something shows a positive edge. |
| 12 | Disk | Done 2026-11-15: deploys keep the newest 3 backups of each kind (owner-approved; 4.46 GB freed), raw archives rotate hourly with gzip. Remaining growth is the database, ~28 MB/hour; revisit observation archiving when free space falls below 15 GB. |
| 13 | Opportunities endpoint latency | 1.3–2.3 s per 200-row page (latest-observation subquery and metrics per opportunity); the frontend cache hides it. |
| 14 | Tennis retirement and NFL tie semantics against Pinnacle | Kalshi pays scalar on a retirement (settled correctly); Pinnacle's reference assumes its own rules. |
| 15 | Frontend | `origin/codex-customizable-dashboard-preview` (2 unmerged commits, home board) needs an owner decision. |
| — | ~~Prospective maker paper strategy~~ — **retired 2026-11-15** | 1.0.0 kept bids resting on lines that had left the feed; half its fills were those, and they were censored out of the score. With stale bids cancelled (`maker-sim-v1` fresh_reference) filled bids are −0.06¢ ± 0.41¢ (19 events). See `docs/PAPER_DEMO_CONTRACT.md`. Lesson for any resting-order idea: cancel when the reference is not freshly confirmed, and score every fill. |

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
