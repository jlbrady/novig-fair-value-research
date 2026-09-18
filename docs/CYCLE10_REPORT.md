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
3. **Executed-price dislocation (new, corrected).** `research/trade_dislocation.py`
   matches public Kalshi trade prints to the as-of recorded fair value, taker-side prints
   only, and now requires the provider *price* clock inside 120s as well as the refresh
   clock. Under that standard the saved NFL tape yields **zero** scorable prints: the
   sharp line had not moved, so every as-of reference carried a price 17–57 minutes old.
   An earlier version accepted those references and reported a +1.0-cent YES edge; against
   the recovered fresh fair for the same strike (BUF 0.482708) that edge is **−0.0073**,
   and the NO side is **+0.0073** — both below the 0.0175 fee. The uncorrected comparison
   is retained only as the `price_stale_included` diagnostic in the artifact, with both
   clocks reported per print.

Maker arithmetic does not rescue the framing either: Kalshi's own API reference states
the standard maker multiplier is **0.25** (0.5 for the combo variant) and the changelog
records maker fees being enabled 2026-08-20, so maker fills are not free; even with a zero
maker fee the 0.045 allowance stack exceeds the largest dislocation measured. Evidence:
`docs/evidence/kalshi_maker_fees_evidence.md`, `data/derived/maker_arithmetic.json` and
`data/derived/passive_fill_measurement.json`. The fee-schedule PDF was retrieved on a retry
(sha256 `c326a69f596a11e8f8be2620402d39a8d4823920c21cc97c93a114d862699601`, effective
2026-07-07) and documents the maker formula `round up(M x 0.0175 x C x P x (1-P))` with the
maker multiplier defaulting to 0; an earlier 429 from the same URL was a transient bot
checkpoint, not an unreadable source.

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

**Passive entry fills and still fails (Cycle 11 Q2-adjacent measurement).** Aggressor side is
recorded on public prints, so the "a resting order never fills" objection is measurable. In
the 20.6 pregame minutes after the recovered NFL move, 1,323 prints at NO 0.50 or better had
the taker on the YES side - exactly the flow that fills a resting NO buy - for 323,404
contracts, with zero aggressive NO buyers competing at or below that price. At a resting 0.50
the trade nets +1.29 cents per contract at the conservative maker fee (+1.73 at zero fee), so
the fee is not the obstacle; the 0.045 allowance stack leaves -3.21 to -2.77 cents and would
have to fall 61.6% (zero-fee bound) to 71.3% (series-multiplier bound) to break even. Artifact:
`data/derived/passive_fill_measurement.json`. The fill side is measured; the dislocation is
carried forward from one alternate-line observation and is not.

**No other scanned family has a structural advantage (Cycle 11 Q1).** `research/family_screen.py`
scanned 5,000 open markets closing within seven days across 49 series (five bounded public
GETs, raw persisted before parsing). Buying at the ask requires the venue mid to sit
`R + spread/2` below the sharp fair, so a wide venue spread raises the bar rather than lowering
it. Twenty-four series cannot qualify on structure at all; the 25 with spreads at or above the
requirement are the illiquid ones - NFL receiving/rushing yards at a 13-cent median spread,
second-half spreads at 15 cents, minor cup games at 94 cents - needing 8 to 52 cents of mid
staleness, and none has a matched sharp source. The tightest mainline families need about
5.4-5.9 cents, and the only family ever matched and scored measured a largest sharp move of
1.73 cents over ~43 observed market-hours. Artifact: `data/derived/family_screen.json`.

**The wide families are unquotable by our provider (Cycle 11 Q1b).** `research/provider_market_coverage.py`
polled each sport once (six bounded Owls requests) and collapsed every provider market key into
a family and a period. Pinnacle publishes full-game (`p0`), first-half (`p1`) and first-quarter
(`p3`) game markets plus alternate lines, but **no player-prop family at all** - so the NFL
receiving/rushing/passing-yard and anytime-touchdown series cannot be matched at any cadence -
and no second-half or second-quarter market, so a 2H/2Q Kalshi series has no counterpart even in
principle. The period families that can be matched are the tight ones: first-half spread needs
about 7.2 cents of mid staleness and first-half total about 5.9. No scanned family is
simultaneously wide and source-matched, so a bounded capture is not justified by structure.
Artifact: `data/derived/provider_market_coverage.json`.

## Running capture

A 55-minute synchronized capture on `KXMLBGAME-26SEP172138MINLAA-LAA` (MLB moneyline,
multiplier 0.5, fee ≈0.00875 at 0.50) started 2026-09-18T00:33Z with the corrected
selection: exact pair present, 65 minutes to start. Its provider refresh clock was frozen at
selection (14 minutes stale) with an unchanged price, which the coupling evidence shows is a
quiet market rather than an unusable one. Book state and deltas stream normally; the capture
is the first to run under the corrected policy and will be reported with its own artifact
once it completes.

### Capture result (completed 2026-09-18T01:27:37Z)

55 minutes on `KXMLBGAME-26SEP172138MINLAA-LAA`, started 65 minutes before the 01:38Z
kickoff with the corrected watch policy. 111 Owls requests, 5 Kalshi REST reads, one
WebSocket, **0 errors, 0 replay mismatches**: 1 snapshot, 1,998 deltas, 8,702 exchange-wide
lifecycle frames, 5,286 decision rows, **880 fresh-reference rows** and 464 valid reference
marks (all zero movement — the fair value only moved at discrete source updates).

- **Dislocation ceiling:** 303 positive raw-edge rows, largest **+0.2927 cents** (NO,
  fair 0.4929 vs ask 0.49 at 01:13:44Z). Required raw edge for this contract is **0.055**
  (fee 0.00875 + 0.045 allowances + 0.005 threshold), so the best observed dislocation is
  **~19× short**.
- **Venue response (first measured):** three Pinnacle price changes (0.12, 0.11 and 0.47
  cents of fair value). Kalshi's book changed within 300s after two of them (65s and 299s)
  and not after the third; both moves were one tick and neither was directionally aligned
  with the fair move (after the −0.47-cent decline the YES bid rose one cent). With
  sub-tick fair moves the one-cent tick grid dominates, so a response study needs
  ≥1-tick fair moves — of which the whole record contains one (1.73 cents).
- **Selection behaved as designed:** the two-day-out EPL candidate was rejected
  `OUTSIDE_SELECTION_WINDOW`, while the near-term MLB market was watched through a frozen
  refresh clock, which reactivated at 00:41:45Z and immediately produced fresh references.

Full evidence: `docs/agent_research/experiments/2026-09-18_minlaa_moneyline_capture.md`,
`data/derived/capture_bundle.json`, `research/capture_bundle.py`.

## Remaining uncertainties

1. Outcome-based calibration: the 0.045 allowance stack is assumption, not measurement.
   Settled contracts are needed (matched games settle hours after capture).
2. Whether another market family carries structurally larger dislocations than liquid
   mainlines. Partly answered by the Cycle 11 Q1 screen: props and thin series are
   structurally *harder* (their wide spreads raise the required mid staleness) and have no
   matched sharp source, so the open question is now narrower - whether any wide family can
   first be matched to a sharp provider at all. Live markets remain untested and out of the
   current pregame scope.
3. Settlement and account precision for unconditional scoring.

## Red-team notes

The trade-print analysis uses executed prices, not resting asks; only taker-side prints are
used so the comparison is not flattered, and the as-of reference must be inside the
freshness policy. Zero prints cleared the fee in the NFL sample, but that sample is one
contract over about 40 minutes. The allowance stack has never been calibrated, so the
"closed" conclusion is conditional on those conservative values: a zero-fee, zero-allowance
world would need a dislocation above ~0.9 cents (MLB) or ~1.75 cents (NFL), and the largest
measured is 1.73 cents with no allowance reduction evidence.

### Appendix — falsification attempt on `research/trade_dislocation.py` (2026-09-18)

The red-team note above states that the as-of reference must be inside the freshness policy.
Inspection of the committed tool shows that is not implemented, and the counterexample
reverses the sign of the most informative measurement in the sample.

**What the code does.** `asof_fair` accepts the latest row for the ticker/side whose
`fair_value.valid` is true and whose `research_reasons` do not contain `STALE*`. It computes
`reference_age_seconds = print_time − reference_receipt_time` and reports it, but never
compares it against the 120s policy, and the artifact labels the count
`prints_with_fresh_reference`.

**Counterexample.** The `KXNFLSPREAD-26SEP17DETBUF-BUF6` rows in
`data/derived/longer_window_opportunities.jsonl` end at 23:21:00Z with fair probability
0.500000 — fresh at receipt, 57 minutes old at the 00:18Z prints the tool scores. The sharp
book moved at 23:54:25Z to BUF 0.482708 / NO 0.517292 (recovered alternate line,
`data/derived/alt_line_coverage.json`), and that observation is absent from the row stream the
tool reads. Consequently:

| Print at 00:18Z | Tool's fair (stale) | Tool's edge | Fresh fair | True edge |
| --- | ---: | ---: | ---: | ---: |
| YES at 0.49 | 0.500000 | **+0.0100** | 0.482708 | **−0.0073** |
| NO at 0.50 | 0.500000 | ≈0 | 0.517292 | +0.0073 |
| NO at 0.51 | 0.500000 | −0.0100 | 0.517292 | +0.0073 |

The reported "largest positive edge" is therefore an artifact of a stale reference, and the
reported "no NO side cleared the fee" is an artifact of the same error in the opposite
direction.

**Resolving experiment (not yet run).** Gate the as-of reference on age ≤ 120s, or state
plainly that the analysis is age-agnostic and rename the field; feed the recovered
alternate-line observations into the reference stream so post-move prints are scored against
the post-move fair value; then re-run before any family-screen decision uses the artifact.
Until then, no conclusion about "no positive-edge prints" rests on
`data/derived/trade_dislocation.json`.
