# Maker fills, the allowance stack, and calibration power

## Metadata
Worker role: Quality Sentinel / Economics (worker `/root/quality_sentinel`), integrated by the parent
Date: 2026-09-18
Repository commit: findings committed by the worker (`b3db195`, `3c90fdf` lineage); tree at 182 tests
Branch: main
Task: can passive entry, or outcome calibration, rescue the taker rejection?
Status: complete
Relevant project phase: Cycle 10 escapes

## Question Investigated
Do (a) maker fills and (b) outcome-calibrated allowances make an executable edge possible
at the dislocations actually measured?

## Evidence Inspected
`data/derived/passive_fill_measurement.json`, `data/derived/taker_fee_bound.json`,
`data/derived/post_move_response_trades.jsonl` (public `GET /markets/trades`),
`data/reference/kalshi_fee_schedule.pdf`, `config/risk.yaml`, `src/nfr/fees.py`.

## Findings
- EMPIRICAL OBSERVATION: in the 20.6 pregame minutes after the recovered 1.729-cent move
  (23:54:26Z–00:14:59Z), the matched NFL ticker printed **1,323 YES-side taker trades for
  323,404 contracts at 0.50/0.51 with zero aggressive NO buyers**. A resting NO buy at
  0.50 was therefore fillable; the "no fills" objection does not rescue or block the case.
- EMPIRICAL OBSERVATION: at 0.50 the passive raw edge is +1.729 cents; the conservative
  maker fee (1 × 0.0175 × 0.5 × 0.5 = 0.004375) leaves +1.29 cents before allowances and
  **−3.21 cents after** the 0.045 allowance stack. Breaking even requires a 61.6–71.3%
  reduction of that stack.
- INFERENCE (statistical): detecting a 0.02 systematic fair-value error at 95% confidence
  needs ≈2,401 settled distinct contract sides (0.045 → 475; 0.01 → 9,605). Twelve
  contract sides are referenced and **none** have settled.
- VERIFIED FACT (from the retained schedule, independently re-read by the parent): maker
  fees are `M × 0.0175 × C × P × (1−P)` with M defaulting to 0, enabled 2026-08-20, so
  maker fills are cheap but not automatically free.

## Important Negative Findings
- The maker route does not rescue the framing; the binding constraint is the allowance
  stack, not the fee and not fill probability.
- Outcome calibration is not reachable in practical time at the current matched rate.

## Assumptions
The measured dislocation is carried from one alternate-line observation; per-series maker
multipliers are bounded, not read individually.

## Unresolved Questions
Whether a licensed sharp source covering props or other wide families would change the
arithmetic (a scope decision, not a measurement).

## Risks / Failure Modes
If the true uncertainty of the fair-value model is far below 0.02, the allowance stack is
over-conservative and the rejection could reverse; that is exactly what the calibration
sample would test.

## Recommended Next Action
After settlement, run `research/outcome_calibration.py` to record Brier/log loss for the
referenced sides, and report it with the power statement rather than as a verdict.

## Reusable Artifacts
`research/passive_fill_measurement.py`, `research/outcome_calibration.py`,
`research/maker_arithmetic.py`, `data/derived/passive_fill_measurement.json`,
`data/derived/family_screen.json`, `data/derived/provider_market_coverage.json`,
`tests/test_passive_fill_measurement.py`, `tests/test_outcome_calibration.py`.

## Conclusion
Passive entry clears the fee and fills but fails the allowance stack; reducing that stack
needs thousands of settled sides, which the project does not have.

## Reuse Status
CURRENT
