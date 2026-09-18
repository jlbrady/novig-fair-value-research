# Falsification attempt: the taker-fee rejection

## Metadata
Worker role: Red Team (worker `/root/redteam_taker_bound`), integrated by the parent
Date: 2026-09-18
Repository commit: `93ec75a` at assignment; findings integrated into `1ee67b7`..`a75de92`
Branch: main
Task: attempt to falsify "the strongest measured dislocation does not clear the taker fee alone"
Status: complete
Relevant project phase: Cycle 9/10 economics

## Question Investigated
Is the taker-fee rejection an artifact of a wrong fee model, a mis-measured best
dislocation, a side/ask error, or an overlooked low-fee price region?

## Evidence Inspected
`data/derived/taker_fee_bound.json`, `data/derived/alt_line_coverage.json`,
`data/derived/longer_window_opportunities.jsonl`, `src/nfr/kalshi.py` (`fee_per_contract`,
`Book.prices`), `src/nfr/signals.py`, `config/risk.yaml`, `config/strategies.yaml`,
`docs/API_VERIFICATION.md`, `data/reference/kalshi_fee_schedule.pdf` (sha256 `c326a69f…`).

## Findings
- VERIFIED FACT: the retained official schedule states taker `round up(M x 0.07 x C x P x
  (1-P))` and maker `round up(M x 0.0175 x C x P x (1-P))`; the modelled taker fee
  reproduces all 21 published rows at 1 and 100 contracts (42 checks, 0 mismatches).
- EMPIRICAL OBSERVATION: the largest recovered dislocation is 1.729 cents (NFL BUF −5.5
  alternate line, 23:20:03Z → 23:54:25Z). At a 0.50 NO ask the fee alone is 1.750 cents,
  so net is −0.00021 with every allowance set to zero (ratio 1.01). At a 0.51 ask the fee
  is 2.40× the raw edge.
- EMPIRICAL OBSERVATION: the fee is quadratic in price, so low |edge| clears only near the
  price extremes; no saved row shows an edge above the fee in any price bucket.
- INFERENCE: no fee-model error, side inversion, or allowance artefact explains the
  rejection; the rejection is arithmetic.

## Important Negative Findings
- The attempt failed: nothing in the repository falsifies the conclusion.
- A real quality defect was found in the parent's `research/trade_dislocation.py`: it
  scored prints against references that passed the 120s *refresh* clock while the last
  *price change* was 17–57 minutes old, manufacturing a +1.0-cent YES edge. Corrected:
  the tool now bounds the price clock and reports the stale view only as a labelled
  diagnostic; against the recovered fresh fair the edge is −0.0073 YES / +0.0073 NO.

## Assumptions
The series multiplier observed from `GET /series` applies to the evaluated event at the
evaluation time (later superseded by the event-override resolution in `src/nfr/fees.py`).

## Unresolved Questions
Per-series maker multipliers are bounded from the FeeType text, not read per series from
the schedule table.

## Risks / Failure Modes
The single 1.729-cent dislocation is one alternate-line observation carried across a
20-minute window; a genuinely larger move may exist unobserved in ~43 market-hours.

## Recommended Next Action
None for fees. If more evidence is wanted, increase matched market-hours rather than
re-deriving fee arithmetic.

## Reusable Artifacts
`data/derived/taker_fee_bound.json`, `research/taker_fee_bound.py`,
`tests/test_taker_fee_bound.py`, `data/reference/kalshi_fee_schedule.pdf`,
`docs/evidence/kalshi_maker_fees_evidence.md`, `research/trade_dislocation.py`.

## Conclusion
The taker-fee rejection stands under adversarial review; the fee model matches the venue's
own published table.

## Reuse Status
CURRENT
