# Improvement backlog

Work that is valuable but blocked, premature or larger than one cycle. Priorities:
**important** (do next), **worthwhile** (soon), **future** (only if evidence demands).
Anything requiring user authorisation is marked as such.

## Ranked next steps (updated 2026-11-14, 20:10 ET)

Done today: strict-profit strategy with a real-size fee (`ssd-paper-ev` 2.0.0), robust
de-vig (2.1.0), adverse-drift haircut (2.2.0); withdrawn alternate lines dropped before
pricing, and the 9 trades entered on them flagged (`entry_audit`); per-event cap;
main/alternate, version and entry-quality splits; closing-line report; settlement rotation
and scalar payouts; synthetic rows purged; CI and `scripts/deploy.sh`.

### What the evidence says (38 closed events, `clv-v1`, 2026-11-14)

- Taker entries at the first fee-clearing observation have a closing-line value of
  **+0.03¢ ± 0.20¢** per contract by event: no demonstrated edge. The report still includes
  candidates priced from withdrawn alternate lines before commit `32e91c7`, so the
  alternate cohort (+0.58¢ ± 0.22¢, 15 events) is not trustworthy until it is re-measured on
  events that both opened and closed after that fix.
- After a side is flagged, Pinnacle's fair value moves against it by 0.49¢ ± 0.21¢. This is
  selection bias (a winner's curse), now a cost in 2.2.0.
- By entry net edge: under 0.5¢, +0.02¢ ± 0.16¢ (36 events); 0.5–1.5¢, +0.42¢ ± 0.90¢
  (8 events); over 1.5¢, +2.25¢ ± 1.30¢ (4 events). Larger edges may be real, but the samples
  are small and include withdrawn-line candidates.
- Realized: 11 settled trades, +$29.99, driven by two longshot wins. Not evidence.

| Rank | Item | Evidence / reason |
| --- | --- | --- |
| 1 | Re-measure closing-line value on post-fix data | Call `/api/v1/evaluation/closing-line?entered_after=2026-11-15T00:22:00Z` (entries observed after `32e91c7`) once 30 or more such events have closed. Until then the alternate-line cohort and the over-1.5¢ bucket are contaminated. Then re-estimate `PAPER_ADVERSE_DRIFT`. |
| 2 | Passive (maker) entry simulation | The taker pays the spread and the fee: `fee = 0.07 × P × (1−P)` is 1.75¢ at 50¢, as large as the typical raw edge (mean 2.25¢). Resting a bid at or below `robust fair − drift − maker fee` earns the spread instead. It needs a fill model: `tests/test_passive_fill_measurement.py` and `data/raw/kalshi_horizon_trades.jsonl` are the starting point (a bid fills only when a later trade prints at or through it), and adverse selection on fills must be measured the same way as closing-line value. This is the method most likely to change the answer. |
| 3 | Persistence filter | Require the edge to be present on N consecutive cycles before entry (N = 2 or 3). One-cycle edges are where a stale Kalshi or Pinnacle quote is most likely. Test offline on stored observations with the closing-line report before adopting. |
| 4 | Shrink the fair value toward the Kalshi mid | Kalshi's price moved toward our side by only +0.19¢ on average while Pinnacle moved away by 0.49¢: the market price carries information. A blended fair `w × Pinnacle + (1 − w) × Kalshi mid`, with `w` fitted to minimise closing-line error, generalises the fixed drift haircut. Needs a few hundred closed events. |
| 5 | Stake sizing | Flat $10 ignores edge size. Fractional Kelly on the haircut edge, `f = k × edge / (1 − ask)` with k ≈ 0.25 and a cap, only once rank 1 shows a positive edge; with zero edge Kelly stakes nothing. |
| 6 | Evaluate settled results by version | 2.0.0 (27 trades, longshots) vs 2.1.0 vs 2.2.0, clean entries only, against `settled_expected_net_pnl`. Dozens of correlated-by-slate bets prove nothing either way; read with closing-line value. |
| 7 | Near-start coverage | Check the share of candidates that end `censored`. If common, give leagues with an event starting within 45 minutes extra Owls slots. |
| 8 | API latency under runner load | One CPU and a 780 MB SQLite file: list endpoints take 1–10 s while the runner writes. The frontend now hides this with a 15 s cache. Index review, WAL checkpointing and pruning old observations would fix the cause. |
| 9 | Tennis retirement and NFL tie semantics against Pinnacle | Kalshi pays scalar on a retirement (settled correctly). Pinnacle's reference price assumes its own rules. |
| 10 | Frontend | `origin/codex-customizable-dashboard-preview` (2 unmerged commits, home board) needs an owner decision. |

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
