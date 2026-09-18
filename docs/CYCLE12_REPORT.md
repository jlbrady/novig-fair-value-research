# Cycle 11/12 report — from a structural screen to a population-scale negative

Subordinate to `docs/KALSHI_GUIDING_PROMPT_UPDATED_2.md`. Read-only research; no orders, no
subscriptions, no credentials, no infrastructure, no gate weakened.

This report consolidates the cycles that follow `CYCLE10_REPORT.md`: the structural family
screen and provider-coverage check (Cycle 11), the discovery-matching defect and the 55-minute
MLB capture (Cycle 12a/b), the whole-board census, the signal-validity test (Cycle 12c), the
allowance-component audit (Cycle 12d) and the first settled contract. Durable worker reports
live under `docs/agent_research/` with an index and a generated brief; they are provenance,
the canonical documents are authoritative.

## Completed

- **Family screen** (`research/family_screen.py`, 5 bounded public GETs, 5,000 markets,
  49 series): no family is simultaneously wide-spread and sharp-source-matched. The screen
  converts a spread into the staleness a family must show, `fair - mid >= R + spread/2`, so
  wide venue spreads raise the bar rather than lowering it: the wide families need 8-52 cents
  of mid staleness, the tightest need about 5.4-5.9, and the only family ever matched measured
  a largest sharp move of 1.73 cents over ~43 market-hours.
- **Provider coverage** (`research/provider_market_coverage.py`, 6 bounded Owls polls): the
  wide families are not merely unmatched, they are unquotable by this provider - no player-prop
  family at all, and only full-game, first-half and first-quarter periods, so second-half,
  second-quarter and fourth-quarter Kalshi series have no counterpart even in principle.
- **Fee multipliers** (`research/fee_multiplier_table.py`): the retained schedule's
  `Non-Standard Fees` table is parsed rather than inferred, and its taker column validated
  against live public series metadata. `KXMLBGAME`'s maker multiplier is 1, so at the
  discounted pregame taker multiplier the maker fee is *half* the taker fee, not a quarter.
- **Exceptional settlement measured** (`research/settlement_history.py`, 11 bounded public
  reads, 1,000 settled markets / 362 events): 4 of 100 settled WTA events paid a scalar fair
  price; MLB games, NFL games and EPL totals showed none in 100/100/50 events (rule-of-three
  95% bounds 3.0%/3.0%/6.0%; NFL spreads only 12 events, 25%).
- **Venue/provider settlement mismatch** (`docs/evidence/kalshi_vs_pinnacle_settlement.md`):
  Pinnacle's payout function is binary-or-void, Kalshi's is binary-or-scalar, so the two
  disagree on the *payout* in the same exceptional state; the error term is the order of the
  allowance stack, which weakens candidates rather than rescuing one.
- **Discovery matching defect found and fixed** (`380e439`): proposals compared aliases,
  participants, strikes and rule text but never the date, so the same teams on a different day
  matched and produced the census's largest "edge". The check is now a bounded window around
  the provider's scheduled start, and an undated market fails closed.
- **Whole-board census** (`research/board_census.py`, 24 polls): 5,872 contract-side rows, 256
  distinct matched sides across seven families, 226 scored inside the 120s policy.
- **Signal-validity test** (`research/forward_information.py`, zero requests): 42,726 forward
  pairs across six horizons pair each gap with the venue's *later* mid.
- **First settled matched contract**: `KXMLBGAME-26SEP171915PHINYM-NYM` settled `no`.
- **Instrumentation repairs**: the family screen no longer claims a sharp source it never
  checked and no longer counts a repeated page (`d5f4101`); the settled-history pages are
  persisted so the settlement rate is replayable (`882e0bb`); a fair-price settlement is no
  longer reported as permanently pending (`12d6043`).

## Tests

241 pass; lint and format clean. Coverage added this cycle includes the alternate-line
normalizer, the coverage and selection policies, the fee-bound arithmetic, the census and its
distinct-side summary, forward information, the three-way settlement state, the family-screen
flag and offline rebuild, and the settled-history offline replay.

## Findings

1. **The executable gap is real but small, at population scale.** Across 256 matched contract
   sides the largest raw edge was **+1.473 cents**: exactly one side cleared its own modeled
   fee (`KXNFLGAME-26SEP20MIASF-SF` away, +0.01338 against a 0.0100 fee) and still nets
   **-3.662 cents** after the recorded allowance stack. No side anywhere had a positive net
   edge. The best raw gap is ~3.7x short of the required ~5.5 cents.
2. **A fresh, synchronized capture agrees.** The 55-minute MLB moneyline window produced 464
   valid reference marks, zero candidate episodes and a largest raw edge of +0.293 cents
   against a 0.055 requirement - a ~19x shortfall.
3. **The gap carries no forward information.** Of 42,726 pairs, the mean venue movement toward
   the sharp fair was between -0.008 and +0.024 cents depending on horizon; 99.4% of venue mids
   were unchanged at the horizon and the largest convergent movement was one tick. This is the
   decisive test: the observed gaps are the *reference's* lag, not the venue's staleness, so no
   fee or allowance revision rescues them.
4. **The binding constraint is the allowance stack, not the fee.** Taker entry fails on the
   fee alone for the recovered 1.729-cent dislocation (1.75 cents at a 0.50 ask); passive entry
   clears the fee and fills (1,323 prints, 323,404 contracts, zero aggressive competition) but
   still fails, and the stack would have to fall 61.6-71.3% to break even.
   A delegated red team then decomposed the population census by tier and found the negative is
   *stronger* than the allowance framing implied: **1 of 226 scored sides ever cleared its own
   fee, 0 cleared fee + 0.005 and 0 cleared fee + 0.045**. The fee alone rejects ~99.6% of
   matched sides, so the rejection does not rest on the conservative allowance stack, and a
   censoring attack failed (excluded rows carry the same small gaps). The single fee-clearing
   side is also the least trustworthy row: it sits at a ~0.877 favourite where the de-vig method
   spread (1.85-2.61 cents) exceeds its whole 1.338-cent edge.
5. **Exceptional settlement is real, league-specific and mispriced by the binary formula.**
   It is 4% of settled WTA events and bounded at 3.0%/3.0%/6.0% for MLB/NFL/EPL by
   rule-of-three. Tennis is unscorable under the binary formula, and the venue/provider payout
   mismatch costs the order of the allowance stack.
6. **The venue's own prices are near-efficient and near-unbiased** at T-60min (52 markets,
   Brier 0.115) and its mid tracks our de-vigged fair to a fraction of a cent.

## Current Hypotheses

Supported: venue pricing is near-efficient; the constraint is cost structure, not signal
discovery; the sharp reference does not lead the venue on any measurable horizon.

Rejected: sharp external prices identify repeatable, executable positive EV on Kalshi pregame
markets at this scale; maker entry rescues it; wide/coarse families host larger gaps; outcome
calibration is practically reachable on this sample.

Unresolved: settlement-state pricing; the undocumented `refreshedAt` basis; whether a different
sharp source covering player props changes the arithmetic.

## Problems / Uncertainties

Roughly 100 matched side-hours were observed in total, and the negative is established for
**quiet windows**: the red team's decomposition shows only 110 rows / 10 sides / 2.14 matched
side-hours inside six hours of start, where the maximum raw gap was +0.744 cents. The negative
therefore does not yet cover the in-slate regime, which is precisely where provider refresh
clocks advance and where coverage rises from about 12% to about 69%.

The first settled contract is one observation: our 5-minute-pregame fair for NYM was 0.5372
against a venue mid of 0.535, the contract lost, and the resulting Brier 0.2886 / log loss
0.7704 are indistinguishable from climatology (0.25 / 0.693) at n=1. Detecting a 0.02 error
needs ~2,401 settled sides against the 12 referenced sides the project holds, so the allowance
stack cannot be revised with evidence on any practical horizon.

## Decisions

Read the maker multiplier from the schedule rather than inferring it; treat exceptional
settlement as measured and league-specific; treat tennis as unscorable under the binary
formula; require temporal consistency in discovery; never quote a census artifact written
before the cross-date fix; keep every gate and threshold unchanged; no market is approved.

## Next Highest-Value Step

Run the census instrument inside a **pre-kickoff slate window**. Coverage is a function of time
to start - the 120s policy admits only about 12% of matched sides at the hour the first census
ran and about 69% within six hours of start - so the population maximum should be re-measured
when provider refresh clocks are actually advancing. If any side clears fee plus allowance,
review one mapping and run a single strict synchronized capture. Keep the calibration path warm
as contracts settle, and report Brier and log loss only with the explicit power statement.

## User Action Required

One optional decision: authorize a sharp source covering player props or another wide Kalshi
family. That is the only reopening condition the evidence leaves, and it is a licensing
decision rather than a measurement the project can make itself.

## Cost / Resource Usage

Read-only throughout. Provider and public venue requests stayed inside every declared budget
(the census's 120 provider / 192 venue reads across 24 polls, the capture's 130/30, 12
calibration reads, 11 historical reads). No purchases, subscriptions, cloud resources or
orders.
