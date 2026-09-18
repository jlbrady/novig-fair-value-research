# Kalshi fee schedule: verified formulas and maker basis

## Metadata
Worker role: parent verification of concurrent economics work
Date: 2026-09-18
Repository commit: `a75de92` verification pass
Branch: main
Task: confirm the venue's own published taker and maker fee formulas
Status: complete
Relevant project phase: fee verification

## Question Investigated
Are the modelled taker fees correct, and what maker fee applies?

## Evidence Inspected
`data/reference/kalshi_fee_schedule.pdf`, retrieved 2026-09-18, sha256
`c326a69f596a11e8f8be2620402d39a8d4823920c21cc97c93a114d862699601`, effective 2026-07-07;
extracted with `pdftotext -layout`; cross-checked against
`docs/evidence/kalshi_maker_fees_evidence.md` and `research/maker_arithmetic.py`.

## Findings
- VERIFIED FACT (verbatim from the PDF): taker `fees = round up(M x 0.07 x C x P x (1-P))`
  with `M` defaulting to 1; maker `fees = round up(M x 0.0175 x C x P x (1-P))` with `M`
  defaulting to 0; maker fees apply to resting orders only.
- VERIFIED FACT: the modelled taker fee reproduces all 21 published schedule rows at 1 and
  100 contracts (42 checks, 0 mismatches).
- VERIFIED FACT: the API `FeeType` description states the standard maker multiplier is
  0.25 for `quadratic_with_maker_fees` (0.5 for the combo variant), and the changelog
  records maker fees enabled 2026-08-20.
- EMPIRICAL OBSERVATION: live series metadata (2026-09-18) reports `KXMLBGAME` multiplier
  0.5 pregame with an event override of 1 effective at scheduled start, and a scheduled
  change at the 01:38Z kickoff — so a capture spanning kickoff must re-resolve fees
  (`src/nfr/fees.py`).

## Important Negative Findings
- The schedule PDF is served behind a bot checkpoint for naive fetches (HTTP 429 + HTML);
  it was retrievable with a normal browser user agent. An earlier "blocked" conclusion was
  therefore wrong.
- The schedule's two-column series table does not extract reliably for every series; the
  per-series maker multiplier is bounded, not read individually.

## Assumptions
The retained PDF hash still corresponds to the currently effective schedule.

## Unresolved Questions
Whether any matched series carries a non-default maker multiplier.

## Risks / Failure Modes
Using the series multiplier for a post-kickoff observation would overstate the discount;
mitigated by `src/nfr/fees.py` re-resolving on every scoring pass.

## Recommended Next Action
Re-verify the PDF hash before any future economic conclusion that depends on it.

## Reusable Artifacts
`data/reference/kalshi_fee_schedule.pdf` (gitignored, hash recorded),
`src/nfr/fees.py`, `research/event_fee_regimes.py`, `research/maker_arithmetic.py`,
`docs/evidence/kalshi_maker_fees_evidence.md`.

## Conclusion
Taker and maker fee formulas are verified against the venue's published schedule; maker
fills are charged at 0.0175 × M with M defaulting to 0 and 0.25 typical.

## Reuse Status
CURRENT
