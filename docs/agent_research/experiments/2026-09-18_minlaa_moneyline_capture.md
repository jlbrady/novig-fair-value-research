# First capture under corrected selection: MLB MIN@LAA moneyline

## Metadata
Worker role: parent (capture and integration)
Date: 2026-09-18
Repository commit: `172bc81` (capture run), evidence committed after analysis
Branch: main
Task: observe a near-term matched MLB moneyline with freshest-possible references and quantify dislocation and venue response
Status: complete
Relevant project phase: Cycle 10 measurement

## Question Investigated
With alternate lines retained and watch-selection fixed, what does a fresh, synchronized
MLB moneyline sample show about (a) the dislocation distribution and (b) whether Kalshi
reacts to sharp price moves?

## Evidence Inspected
Live 55-minute capture 2026-09-18T00:32:37Z–01:27:37Z on
`KXMLBGAME-26SEP172138MINLAA-LAA` (start 01:38:00Z, fee multiplier 0.5 pregame).
Artifacts: `data/derived/latest_longer_window.json`,
`data/derived/longer_window_opportunities.jsonl` (5,286 rows),
`data/derived/capture_bundle.json`, `data/raw/kalshi_ws.jsonl`,
`data/raw/owls_insight.jsonl`. Budgets: 111 Owls requests (limit 130), 5 Kalshi REST
(limit 30), 1 WebSocket, 0 errors.

## Findings
- EMPIRICAL OBSERVATION: 1 snapshot, 1,998 deltas, 8,702 exchange-wide lifecycle frames,
  **0 errors, 0 replay mismatches**, 5,286 decision rows, 880 with fresh references
  (price clock and refresh clock both inside 120s), 464 valid reference marks — all of
  zero reference movement (the fair probability only moved at discrete source updates).
- EMPIRICAL OBSERVATION: **303 positive raw-edge rows**, largest **+0.2927 cents** per $1
  payout (NO side, fair 0.4929 vs executable ask 0.49, 01:13:44Z, price clock 71s old).
  The required raw edge for this contract is **0.055** (fee 0.00875 + 0.045 allowances +
  0.005 threshold); the best observed dislocation is **5.3% of it, ~19× short**.
- EMPIRICAL OBSERVATION: three Pinnacle price changes were observed (fair YES 0.51411 →
  0.51287 → 0.51178 → 0.50707; magnitudes 0.12, 0.11 and 0.47 cents). Kalshi's book moved
  within 300s after two of them (65s and 299s) and not at all after the third; both moves
  were one tick, and neither was directionally aligned with the fair move (after the
  −0.47-cent fair decline the YES bid *rose* from 0.50 to 0.51).
- VERIFIED FACT: selection worked as designed — the EPL candidate was rejected
  `OUTSIDE_SELECTION_WINDOW` and the near-term MLB market was watched while its refresh
  clock was frozen at selection; the clock reactivated at 00:41:45Z and fresh references
  began immediately.
- INFERENCE: with sub-tick fair moves, Kalshi's one-cent tick quantization dominates any
  lead/lag signal; a venue-response study needs fair moves of at least one tick, of which
  the record contains exactly one (1.73 cents).

## Important Negative Findings
- No dislocation anywhere near the required 5.5 cents was observed; the market quotes a
  one-cent spread around the sharp fair value.
- Two of three "responses" were within-noise tick changes in the opposite direction to the
  fair move, so counting any book change as a response overstates venue responsiveness.

## Assumptions
One MLB moneyline over 55 pregame minutes; the event's own price clock was quiet for most
of the window, so most rows are stale by the price gate and excluded from scoring.

## Unresolved Questions
Whether high-attention events (playoffs, lineup news, near-simultaneous multi-book sharp
moves) produce fair moves of a full tick or more often enough to study.

## Risks / Failure Modes
The 0.045 allowance stack is uncalibrated; if it were much too conservative, a +0.29-cent
dislocation still would not clear a 0.9-cent maker fee plus any nonzero allowance, so the
conclusion is insensitive to moderate allowance error at this magnitude.

## Recommended Next Action
Settle this contract and feed it to `research/outcome_calibration.py`; do not spend more
capture budget on liquid MLB moneylines without a reason to expect larger moves.

## Reusable Artifacts
`data/derived/capture_bundle.json`, `research/capture_bundle.py`,
`research/refresh_price_coupling.py`, `research/trade_dislocation.py`,
`tests/test_capture_bundle.py`, the raw window in `data/raw/`.

## Conclusion
Under the corrected pipeline, a fresh MLB moneyline shows a maximum executable
dislocation of +0.29 cents against a 5.5-cent requirement, with venue responses
indistinguishable from tick noise.

## Reuse Status
CURRENT
