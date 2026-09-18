# Cycle 9 report — feasibility, two-clock freshness and settlement provenance

## Completed

Cycle 9 was executed from `docs/NEXT_CYCLE_PROMPT.md`. No discovery was repeated, no
gate was weakened, and no order, subscription change, purchase or deployment occurred.

- **Q1 (offline, zero external cost).** `research/cycle9_feasibility.py` now computes,
  from saved captures only: the raw edge a conditional candidate would need given the
  recorded strategy, the best raw edge actually observed per contract side, the
  two-clock freshness cross-tab by time-to-start, and source-change responsiveness.
  Artifact: `data/derived/cycle9_feasibility.json`. Reconnaissance artefacts
  `research/freshness_feasibility.py` / `data/derived/freshness_feasibility.json` remain
  the reproducible base-rate source.
- **Q2 (bounded external).** One near-start window was run for 20 minutes across the
  2026-09-18T00:15Z NFL kickoff (23:54:25–00:14:25Z; 30 Owls requests, 5 Kalshi REST
  GETs, 590 observations, 0 replay mismatches). It did **not** watch the NFL spread:
  selection ranked a 2.4-hour-stale EPL total above it, because the spread's exact source
  pair was reported missing. That report was an artifact of our own normalizer, not
  provider staleness — see "Near-start probe" and "Alternate-line coverage" below.
- **Q3 (bounded, cheap).** Verified from official documentation that Kalshi exposes a
  public, paginated `GET /markets/trades` endpoint (trades carry ticker, price, quantity,
  timestamp; block trades flagged, `limit` 1–1000, cursor pagination). Retrieved the
  authoritative Pinnacle betting-rules page (HTTP 200, 119,592 bytes, sha256
  `63d6432114be131dfbab98baf91f8777a98549221a59c288fa76916c3d8303fd`), retained it under
  `data/reference/`, and recorded its American Football abandonment clauses against
  Kalshi `FOOTBALLSPREAD` on the NFL mapping.

**Realised liquidity is now measured, and displayed size is not executable size.**
`research/market_liquidity.py` (8 public GETs, no authentication) pulled recent trades for
the three matched tickers:

| Ticker | Trades | Window | Contracts | Median | p99 | Max | Traded NO prices |
| --- | ---: | --- | ---: | ---: | ---: | ---: | --- |
| NFL DET/BUF −5.5 | 3,000 | ~57 min | 573,127 | 43 | 1,932 | 77,295 | 0.50–0.51 |
| MLB NYM/PHI | 3,000 | ~4 h | 369,502 | 18 | 1,823 | 18,225 | 0.40–0.58 |
| MLB CWS/DET | 1,826 | ~2 days | 239,094 | 19 | 2,270 | 8,928 | 0.39–0.50 |

Two conclusions follow. First, the 1.94M contracts shown at one ladder level is not
executable size: realised prints are two to four orders of magnitude smaller, with a
median near 20–40 contracts, so a 1–2 cent fee on a few hundred contracts is the same
order as the whole gross edge. Second, the MLB market's Kalshi price moved 18 cents over
the day while our 6–10 minute windows sat on a static book: repricing happens, but in
episodes that wall-clock windows rarely sample.

**Owls line history is reachable but empty for our events.** `research/owls_history_probe.py`
made six bounded `GET /api/odds/history` calls across three observed events and two markets
(48-hour windows): every call returned HTTP 200 with `history_points: 0`, `openingLine: null`,
`dataPoints: 0`. The history capability is therefore entitled but cannot currently replace
live capture for these events; the reason (archived-only coverage, recording gap, or event-id
namespace) is unresolved and must not be assumed.

## Findings

**The binding constraint is edge magnitude, not freshness or sample size.** With the
recorded strategy the required raw edge is **0.055** per $1 payout for MLB (multiplier
0.5) and **0.065** for NFL/EPL/WTA — the fee (0.01/0.02) plus a 0.02 uncertainty floor,
0.005 latency, 0.005 adverse-selection, 0.01 model-risk and 0.005 threshold allowance.
Across 15,888 recorded rows (12,246 with fresh references) the best fresh-reference raw
edge is **+0.00232**, a shortfall factor near **28**. The allowance stack is the dominant
cost, not the taker fee.

**The largest apparent dislocations were stale-data artifacts.** The +0.0157 WTA NO and
+0.0038 EPL YES "edges" came exclusively from rows whose references failed the freshness
policy; those two contracts have **zero** fresh-reference rows in the entire record.
Excluding them, no fresh side ever priced better than 0.23 cents below the sharp fair
value, while fees alone are 1–2 cents.

**The 120s gate measures observation recency, not price recency.** `refreshedAt` advanced
on nearly every poll for the Buffalo −5.5 market while `lastUpdate` moved only at 22:02:32,
22:44:45, 23:03:12 and 23:15:50. Of 534 gated poll-observations, 478 (89.5%) carried a
price timestamp older than 120s and 422 (79.0%) older than 600s. By time-to-start: 52 of
118 gated observations within one hour of start, and 346 of 384 at three hours or more.
Far-out quiescence is expected; the point is that a gated quote can carry an old price, so
both clocks must be reported and the gate must not be read as price-freshness proof.

**Saved matched rows show no Kalshi response to the four source changes observed.** All
four events (two NFL source ticks, each seen on both contract sides) moved fair value by
~0.23 cents and produced zero top-of-book changes within 300s. All were sub-tick, so the
sample has no power to test lead/lag; it only shows that immaterial source moves do not
visibly move Kalshi.

**Feasibility of the observation program.** Earlier reconnaissance measured source moves
of ≥1 cent at 0.09 per matched market-hour (all MLB; none in 20 NFL market-hours), i.e.
~1,067 market-hours for 100 one-tick moves at 30–60s polling. Combined with the magnitude
shortfall, uniform observation of liquid pregame mainlines cannot produce candidates.

**Settlement provenance improved but the blocker stands.** Pinnacle voids Game-period
bets when a game is suspended with fewer than 55 minutes played and not completed within
12 hours (full-game markets have no action under 55 cumulative minutes) and settles on the
suspension score after 55 minutes. Kalshi `FOOTBALLSPREAD` resolves specified
suspended/abandoned/postponed states at an exchange-determined last fair price — a partial
payout, not a refund. The rules are therefore **not equivalent**, so the NFL mapping keeps
`disposition: UNRESOLVED`, a null exceptional bound and `validated: false`; unconditional
scoring remains unapproved and no probability was invented.

## Near-start probe

**The window answered a different question than intended, and the reason matters more
than the window.** Budgets: 20 minutes wall clock, poll 42s, 30/30 Owls requests, 5/24
Kalshi REST GETs, 1 WS connection, 590 decision rows. Frames: 1 orderbook snapshot, 58
deltas, 7,675 exchange-wide lifecycle frames, 0 book errors, 0 replay mismatches.

- Selected market: `KXEPLTOTAL-26SEP19TOTAVL-3` (EPL total, **2 days** from start) with an
  observed event-refresh age of 8,764s. The NFL `KXNFLSPREAD-26SEP17DETBUF-BUF6` was
  rejected `BELOW_FRESHNESS_RANK_CUT` because its exact source pair was absent, so
  `rank_candidates` scored it `null` and sorted it last.
- Result: 29 identical EPL snapshots (payload byte-identical, zero refresh advances, zero
  price changes), **0 valid reference marks of 588 rows** (588 stale), 0 candidate
  episodes, max raw edge +0.0038 on stale references. The window's information value is
  the failure mode, not the data.
- Why the pair was "missing": at 23:54:25 Pinnacle's DET@BUF **main** spread had migrated
  to BUF −5 / DET +5 (−104/−106), and the −5.5 strike survived only in `alternateLines`
  (BUF −5.5 @ +102, DET +5.5 @ −113). The event's refresh age at that instant was 30.6s,
  i.e. comfortably inside the 120s policy, and its spreads-market clock read 23:49:55.

### Alternate-line coverage (the corrected finding)

`research/alt_line_coverage.py` replays every saved Owls payload through the production
normalizer (`data/derived/alt_line_coverage.json`, zero external requests):

| Mapped strike | Snapshots | Via main line | Alternate-only | Moves ≥1 tick |
| --- | ---: | ---: | ---: | ---: |
| NFL BUF −5.5 | 32 | 31 | **1** | **1** |
| EPL TOTAVL 2.5 | 39 | 39 | 0 | 0 |

The alternate-only snapshot is the near-kickoff one. The move it hid is
**−0.01729** per $1 parity (0.5000 → 0.4827 on the BUF side, i.e. NO 0.5000 → 0.5173)
between 23:20:03 and 23:54:25.

**This falsifies the earlier statement that no source move of at least one Kalshi tick
had ever been observed.** One had been observed; our parser discarded it. Normalization
now retains two-way alternate lines (mirrored half-point strikes only, market-level
clock, `line_source`/`main_line` provenance); 8 regression tests cover it.

### Post-move response (bounded, public trades)

`research/post_move_response.py` fetched 4,000 public `GET /markets/trades` prints for the
matched ticker (4 requests, 23:41:48–00:19:12Z, 970,830 contracts). Kalshi traded NO at
**0.5000–0.5100 in every one-minute bucket from 23:41 through 00:17**, median alternating
between 0.5000 and 0.5100; the band widened to 0.48–0.53 only at 00:18, in play. The last
synchronized book we hold (23:20:59) shows YES 0.49 bid / 0.50 ask, hence NO ask 0.51.

So the sharp strike moved 1.73 cents and the venue did not follow for the 25 minutes to
kickoff. Quantified: raw NO edge between **+0.0073** (NO ask 0.51) and **+0.0173** (NO ask
0.50) against the NFL required raw edge of 0.065 — still short by 3.8×–8.9×, with
conditional net edge ≈ −0.055. **The largest measured dislocation in the project remains
far below the threshold, which strengthens rather than weakens the magnitude conclusion.**

Caveat: the 0.51 NO ask is carried from 23:20:59, not from a synchronized book in the
near-start window; the trade prints corroborate, but a print is not an executable ask.

## Tests

Four new regression cases cover the required-edge calculation, the shortfall report, and
responsiveness detection including the unready-book case that previously produced a false
positive. Eight further cases cover alternate-line normalization (migrated main line,
integer and quarter alternates, unpaired and half-quoted lines, totals pairing, main-line
non-duplication, malformed prices, and a real-capture regression on the 23:54:25 payload)
and four cover the coverage analyser. Full suite: 130 passing; lint and formatting clean.

## Decisions

Recorded in `docs/DECISION_LOG.md`: treat the taker framing on liquid pregame mainlines as
magnitude-bounded; do not spend further windows without a regime or allowance change; keep
the 120s gate while reporting both clocks; use the public trades endpoint for liquidity
evidence; retain Pinnacle rule provenance without approving settlement; retain two-way
alternate lines as first-class quotes; never state that no ≥1-tick move exists without
running the alternate-line coverage check first.

## Next highest-value step

The near-start measurement now exists and is negative: the largest measured dislocation
(1.73 cents) is 3.8×–8.9× short of the 0.065 required raw edge. Before spending more
provider quota, choose explicitly between (a) obtaining outcome data to justify an
evidence-based reduction of the 0.045 allowance stack, (b) changing the universe to market
families with structurally wider dispersion (thin series, props, live), or (c) abandoning
the taker framing for the passive/maker direction, where the fee basis differs. Option (c)
is the only one that changes the fee arithmetic rather than the sampling regime.

## Taker fee floor — option (a) is closed by arithmetic

`research/taker_fee_bound.py` (`data/derived/taker_fee_bound.json`) tests the most
charitable version of option (a) by deleting every allowance except the fee. Against the
strongest dislocation the project has ever measured — the recovered alternate-line NFL
move of 1.729 cents, NO side — the modeled taker fee alone at a 0.50 NO ask is 1.750
cents: ratio **1.01**, net **−0.00021** with *zero* uncertainty, latency, adverse-selection,
model-risk or threshold allowance. At a 0.51 NO ask the fee is 2.40× the raw edge. The best
fresh-reference raw edges from the synchronized captures are worse still (fee/edge ratios
5.6× for MLB and 8.6× for NFL).

Consequence: the fee-only escape is closed. A zero-fee (passive/maker) entry would still
face the remaining 0.045 allowance stack, so to make the best measured dislocation
(1.73 cents) viable the allowances would have to shrink by roughly 62% — from 4.5 cents to
below 1.7 cents. That is a calibration question, not a fee question: it requires measured
fair-value error (Brier/log-loss against outcomes or closing lines) before any allowance
can be reduced, and it rests on a single 1.73-cent dislocation observed in ~45
market-hours of matched observation. Without that evidence the taker framing stays
rejected on this universe, and the remaining directions are allowance calibration backed
by outcomes, a market family with structurally larger dislocations, or passive quoting
where fill probability rather than the taker fee is the binding model.

## Integration fixes in this pass

- **Selector cannot silently substitute a hopeless market.** `rank_candidates` now takes a
  selection freshness policy, and freshness-first runs stop with
  `NO_CANDIDATE_INSIDE_SELECTION_POLICY` (after a bounded wait for a candidate to freshen)
  instead of watching a stale market. Regression tests cover the policy filter and the
  no-socket stop path.
- **The `alternates=true` request flag is unnecessary.** Live checks returned byte-identical
  realtime payloads with and without it (92,037 bytes, 386 alternate entries, 16 spread
  events), so realtime already carries alternate lines and the normalizer change alone is
  sufficient; a redundant transport change was reverted rather than left in the tree.
- **Provider availability probe.** `research/provider_availability_probe.py` records when
  events enter and leave the provider board; it exists because the near-kickoff window's
  selection failure was initially misattributed to the event disappearing.
