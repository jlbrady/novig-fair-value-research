# Longer-window observation report — 2026-09-17

## Completed

Continued the longer-window observation cycle without repeating completed discovery.
The bounded recorder (`research/longer_window.py`, added by the previous session) was
validated, repaired and exercised on three windows; an offline source-refresh analysis
and a raw-frame book replay were added as evidence tools. No orders, cancellations,
subscription changes, purchases or cloud resources were used.

1. **Recorder repairs.** The post-capture raw-frame replay tool crashed on
   `Book.records` (a property, not a method); fixed and now runs clean. The
   post-capture summary is serialised from JSON-safe primitives and a failed analysis
   pass can no longer lose the collection result.
2. **Global lifecycle discovery and fix.** Kalshi's `market_lifecycle_v2` channel is an
   exchange-wide stream, not a per-subscription feed. A 54-second window received 2,337
   lifecycle frames, **none** of which concerned the selected markets; the recorder was
   re-scoring on every one and exhausted its 10,000-observation budget after ~54s.
   Scoring now triggers only on frames that reference a selected market or event
   (`triggers_scoring`), with a regression test.
3. **Freshness-first selection.** Candidate mappings are ranked by observed provider
   event-refresh age and only the freshest are revalidated and watched. The scoring gate
   is unchanged; selection only chooses which exact models to observe. Earlier windows
   watched the stalest matched event in each league because selection was positional.
4. **Offline source-clock evidence** (`research/source_refresh_intervals.py`, no
   external requests): per-market refresh advances, price changes, refresh ages and
   advance intervals recovered from all saved Owls quotes.

## Captures

| Window (UTC) | Mode | Selected | Deltas | Snapshots | Lifecycle frames | Decision rows | Valid reference marks | Raw-frame mismatches |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 22:21:06–22:24:06 | positional selection, 60s poll | 4 (WTA/MLB/NFL/EPL) | 512 | 4 | 12 | 1,424 | 0 | 0 of 1,424 |
| 23:02:16–23:03:11 | freshness-first, 30s poll | 2 (MLB/NFL) | 100 | 2 | 2,337 | 10,000 (cap) | 0 | n/a (aborted) |
| 23:04:22–23:09:57 | freshness-first, 30s poll | 2 (MLB/NFL) | 651 | 2 | 53 | 1,566 | 1,005 | 0 of 1,566 |
| 23:11:00–23:21:00 | freshness-first, 60s poll | 2 (MLB CWS/DET, NFL DET/BUF) | 1,223 | 2 | 169 (+38 fee updates) | 2,926 | 1,324 | 0 of 2,926 |

The 23:02 window stopped early because of the lifecycle-scoring defect. The 23:04 window
stopped at ~5.6 minutes when its Owls attempt budget (24) was exhausted by two-league
polling; the capture is valid but shorter than the 420s target. Both are recorded,
including the defective run, rather than discarded.

Selection evidence from the 23:04 window: NYM/PHI 57s, NFL DET/BUF 70s, CWS/DET 87s,
EPL/Aston Villa 5,761s observed refresh age at selection time.

The 23:11 window ran its full ten minutes with no errors (1,223 deltas, 2 snapshots,
2,926 rows, 2,926/2,926 decision replays and raw-frame ladder reconstructions matching,
2,926/2,926 checked book states). Selection ages were CWS/DET 14s, NFL DET/BUF 112s and
EPL 6,158s; EPL was cut by the freshness ranking.

## Findings

**Source event-refresh stamps advance and prices change.** Across saved Owls snapshots
the MLB board advanced refresh timestamps for 4 of 8 markets in the 22:21 window, 7 of 7
in the 23:04 window and 2 of 7 in the 23:11 window (4 of 14 saved MLB market-sessions
overall). The NFL spread board advanced refresh timestamps for 8 of 8 observed markets in
both the 23:04 and 23:11 windows. Two MLB moneylines changed price
within a polling window. Observed advance intervals were bounded by poll cadence
(46–63s at 60s polling), so these are upper bounds on the upstream period, not the
upstream period itself.

**Fresh references are attainable.** 990 of 1,566 rows in the 23:04 window (64%) passed
the 120s event-refresh policy at scoring time; the remaining 576 were stale and produced
no reference marks. This is the first capture in the project with valid reference
markouts (1,005 marks) after repeated zero-reference windows. Reference freshness is
event-specific and time-varying, not a fixed property of the provider.

**First conditional raw edge observed.** For `KXNFLSPREAD-26SEP17DETBUF-BUF6` YES
(Buffalo −5.5) the de-vigged Pinnacle probability was 0.50232 while the executable Kalshi
ask was 0.5000, a raw conditional edge of **+0.00232 per $1 payout** held for the whole
window. Fee per contract was 0.02 (series multiplier 1), so the conditional net edge was
**−0.0577** and the decision remained NO_RESEARCH_CANDIDATE. No other side showed a
positive raw edge.

| Contract side | Fair − ask (min/median/max) | Fair − bid (median) | Kalshi spread | Fee/contract |
| --- | --- | --- | --- | ---: |
| MLB NYM YES | −0.004 / −0.004 / −0.0028 | +0.006 | 0.01 | 0.01 |
| MLB NYM NO | −0.0072 / −0.006 / −0.006 | +0.004 | 0.01 | 0.01 |
| NFL BUF YES | +0.0023 (constant) | +0.0123 | 0.01 | 0.02 |
| NFL BUF NO | −0.0123 (constant) | −0.0023 | 0.01 | 0.02 |

**Kalshi top-of-book was static.** 1,595 valid bid marks were all zero movement; the 651
deltas changed size at existing levels rather than the best price, and the quoted spread
stayed at one cent. Size-only book activity is therefore not evidence of repricing.

**The 23:11 window showed one sub-tick source move and no Kalshi response.** Of 1,324
valid reference marks, 1,249 were exactly zero and 75 were the single ±0.00232 move in
the NFL fair probability when Pinnacle's BUF −5.5 price went −106 → −105 (visible only at
the 300s horizon). Throughout, Kalshi's BUF YES bid/ask stayed 0.49/0.50 with zero bid
movement, while the MLB CWS/DET market genuinely repriced: 69 one-cent bid movements
(42 on CWS YES, 27 mixed on CWS NO). A 0.23-cent fair-value change is smaller than
Kalshi's one-cent tick and spread, so this window cannot test lead/lag for actionable
moves; it does show that an immaterial source move produced no observable Kalshi change.
Maximum positive raw conditional edge in this window was +0.00232 (NFL YES, 522 rows)
and +0.0018 (CWS YES, 214 rows); maximum conditional net edge was −0.0482. Zero candidate
episodes again.

**The freshness field we score on is undocumented.** The public Owls API reference
(fetched 2026-09-17) documents `meta.freshness.ageSeconds/stale`,
`meta.feed.lastDataAgeSeconds` (sport-wide "time since this sport last produced any
data") and per-book `lastUpdate`/`ageSeconds`, where `ageSeconds` "measures how long since
that book last published, not how old its prices are". It contains **no** description of
the per-event `freshness.refreshedAt`/`refreshedAgeSeconds`/`seenAt` fields that the
research profiles use as the 120s freshness basis, and the pinned `owls-insight==0.20.0`
models do not type or document them either. The gate is therefore built on an
observed-but-undocumented provider field and stays provisional; it was not weakened or
replaced in this cycle.

**Displayed size is not yet executable-quantity evidence.** The NFL YES side reported
1.94M displayed contracts at the ask level (and a 10% participation cap of 193,989).
That magnitude is plausible only as aggregated market-maker depth; it has not been
reconciled against actual fills, fee tiers or per-order limits.

## Tests

107 tests pass; lint and formatting pass. New regression cases cover freshness-first
ranking (missing pairs last, selection flags), the JSON-safe summary shape whose earlier
failure required manual recovery, the `Book.records` property contract, and the
global-lifecycle scoring filter. Saved-data validation: 1,566/1,566 full-input decision
replays and raw-frame ladder reconstructions matched with zero book mismatches in both
the 23:04 window (651 deltas) and the 23:11 window (1,223 deltas).

## Red-team objections

Selection by observed refresh age is deliberate targeting and will overstate freshness
relative to random event sampling; it is recorded in every summary. Reference movement
marks are receipt-time as-of comparisons, not fills, and the 120s/60s policies are
provisional research settings. Offline source-clock intervals are bounded by polling
cadence. The single positive raw edge is one contract side in one event and is smaller
than the model's own 0.02 uncertainty allowance; it is not evidence of a tradable edge.
Conditional edges assume normal binary settlement; the unresolved exceptional-payout
question still blocks unconditional scoring and any live approval.

## Decisions and remaining uncertainties

Keep every mapping, fee, freshness, settlement and execution gate. Treat the lifecycle
stream as exchange-wide and score only selected-market frames. Continue bounded
observation with freshness-first selection; do not weaken the 120s reference policy to
manufacture candidates. Highest-value unresolved questions: (1) whether any matched
contract ever shows a raw edge that survives fees and buffers; (2) how long genuine
dislocations persist and whether Kalshi reprices after a sharp source move; (3) provider
event-refresh semantics versus true upstream update periods; (4) full settlement rules
and account fee precision required for unconditional approval.

## Cost and resources

Read-only. Window 1 used the previous session's 59 Kalshi REST + 29 Owls requests. This
cycle added 27 Kalshi REST + 50 Owls API requests across three windows (23:02: 9/5;
23:04: 9/24; 23:11: 9/21), plus one free documentation fetch. No purchases, subscription
changes, cloud deployment or trades. Owls quota consumption cannot be billed-inferred
from the responses.
