# Cycle 10 report — executable-price evidence and the closing arithmetic

## Current project state

The read-only pipeline can now observe, normalize, map, price, record and replay
external (Owls/Pinnacle) quotes against synchronized Kalshi books, including alternate
provider lines. Three independent measurements now agree that the taker framing on this
universe is closed by arithmetic:

1. **Quoted dislocation.** Best fresh-reference raw edge observed in synchronized
   captures: **+0.00232** per $1 payout.
2. **Recovered near-kickoff move.** The strongest source move measured (alternate-line
   NFL −5.5, 1.729 cents) does not clear the **1.750 cent** taker fee alone at a 0.50 ask
   (`data/derived/taker_fee_bound.json`).
3. **Executed-price dislocation (new).** `research/trade_dislocation.py` matches public
   Kalshi trade prints to the as-of recorded fair value, using only prints whose taker
   side matches the contract side under test and only fresh references. For the NFL
   matched ticker: 2,201 fresh-reference YES prints, 15 with a positive edge, maximum
   **+1.0 cent**, and **zero** prints clearing the 0.0175 NFL fee.

Maker arithmetic does not rescue the framing either: Kalshi's own API reference states
the standard maker multiplier is **0.25** (0.5 for the combo variant) and the changelog
records maker fees being enabled 2026-08-20, so maker fills are not free; even with a zero
maker fee the 0.045 allowance stack exceeds the largest dislocation measured. Evidence:
`docs/evidence/kalshi_maker_fees_evidence.md`, `data/derived/maker_break_even.json`
(retrieved and hash-verified independently; the fee-schedule PDF itself is behind a bot
checkpoint and remains unread).

## Findings this cycle

**Frozen refresh clock means quiet, not unavailable.** `research/refresh_price_coupling.py`
replays every saved Owls payload: across 6,237 consecutive poll pairs a price never changed
while the provider's event-refresh clock stayed frozen (**0** cases); all 115 observed
changes coincided with a refresh advance. Price changes concentrate near start — 4.2% of
pairs inside 30 minutes, 6.0% at 30–60 minutes, 0.04% beyond three hours. Consequence:
selection decides what to *watch* and may be permissive, while the 120-second policy still
decides what counts as a valid reference.

**Selection policy corrected.** Watching is now limited to markets whose exact source pair
is present and whose start is inside a three-hour pregame window, ranked by time to start.
This removes the recorded failure mode (a two-day-out EPL total was watched while the
intended near-term market was momentarily unquotable) without weakening the scoring gate.

**Near-kickoff capture failure was instrumentation, already fixed.** The 23:54 window
watched the wrong market because the provider's main spread had migrated from −5.5 to −5
and normalization discarded `alternateLines`; alternate lines are now retained with
`line_source` provenance and the recovered move is the largest in the record.

**Trade prints alternate across the spread; that is not repricing.** In the saved NFL tape
the NO price flips between 0.50 and 0.51 with a median 0.4s between prints, which a naive
"price changed" metric would read as constant repricing. Per-minute bands are stable at
0.50–0.51 through the window, so trade-based repricing metrics must use bands or midpoints,
not consecutive prints.

## Running capture

A 55-minute synchronized capture on `KXMLBGAME-26SEP172138MINLAA-LAA` (MLB moneyline,
multiplier 0.5, fee ≈0.00875 at 0.50) started 2026-09-18T00:33Z with the corrected
selection: exact pair present, 65 minutes to start. Its provider refresh clock was frozen at
selection (14 minutes stale) with an unchanged price, which the coupling evidence shows is a
quiet market rather than an unusable one. Book state and deltas stream normally; the capture
is the first to run under the corrected policy and will be reported with its own artifact
once it completes.

## Remaining uncertainties

1. Outcome-based calibration: the 0.045 allowance stack is assumption, not measurement.
   Settled contracts are needed (matched games settle hours after capture).
2. Whether another market family (props, thin series, live) carries structurally larger
   dislocations than liquid mainlines.
3. Settlement and account precision for unconditional scoring.

## Red-team notes

The trade-print analysis uses executed prices, not resting asks; only taker-side prints are
used so the comparison is not flattered, and the as-of reference must be inside the
freshness policy. Zero prints cleared the fee in the NFL sample, but that sample is one
contract over about 40 minutes. The allowance stack has never been calibrated, so the
"closed" conclusion is conditional on those conservative values: a zero-fee, zero-allowance
world would need a dislocation above ~0.9 cents (MLB) or ~1.75 cents (NFL), and the largest
measured is 1.73 cents with no allowance reduction evidence.
