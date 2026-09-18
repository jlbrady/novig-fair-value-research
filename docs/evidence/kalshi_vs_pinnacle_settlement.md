# Settlement compatibility: Kalshi payouts vs Pinnacle rules (2026-09-18)

Both sides of the comparison are now retained primary sources, so the settlement
question can be stated as a measured mismatch instead of an unresolved unknown.

| Side | Document | sha256 |
| --- | --- | --- |
| Provider rules | `data/reference/pinnacle_betting_rules_20260917.html` (Pinnacle, retrieved 2026-09-17) | `63d6432114be131dfbab98baf91f8777a98549221a59c288fa76916c3d8303fd` |
| Venue terms | `data/reference/KXNFLSPREAD.pdf`, `KXMLBGAME.pdf`, `KXWTAMATCH.pdf`, `KXEPLTOTAL.pdf` (Kalshi contract terms) | see the mapping's `contract_terms.sha256` |
| Venue payouts | `data/derived/settlement_history.json` (public `GET /historical/markets`, 1,000 markets / 362 events) | - |

## 1. The provider's payout function is binary-or-void

Pinnacle, verbatim:

> **Tennis** If a competitor retires or is disqualified bets on the Match Money Line market
> will have action as long as one Set has been completed, otherwise these bets will be
> voided.

> **American Football** If a game is suspended with fewer than 55 minutes completed and is
> not completed within 12 hours of suspension, all bets on the Game-period will be voided
> and bets on completed periods will have action. If a game is suspended after 55 minutes of
> play and not resumed within 12 hours of suspension, then regardless of whether the game is
> completed at a later date or not, all bets will have action and the score when the game was
> suspended will be considered final.

> **Soccer** If a match is deemed void because it finished early or was abandoned, periods
> that were played to completion (such as the First Half) will have action. If a match starts
> and isn't completed within 12 hours of kickoff, then all bets on uncompleted periods will be
> voided. The exception to this rule is a referee ending a match after at least 85 minutes of
> play.

> **General** If a fixture is started and isn't completed within 30 hours of its officially
> planned starting time, then all bets on that fixture will be voided.

So the provider's money line resolves at 0 or 1, or is voided and the stake returned.

## 2. The venue's payout function is binary-or-scalar

Kalshi's contract terms allow an exchange-determined fair price for suspended, abandoned,
rescheduled or relocated games, and the settled history shows that state occurring rather
than being hypothetical (`research/settlement_history.py`):

| Series | Settled markets | Events | Exceptional events | Rate | 95% upper bound if zero |
| --- | ---: | ---: | ---: | ---: | ---: |
| `KXMLBGAME` (MLB game) | 200 | 100 | 0 | 0% | 3.0% |
| `KXNFLGAME` (NFL game) | 200 | 100 | 0 | 0% | 3.0% |
| `KXNFLSPREAD` (NFL spread) | 200 | 12 | 0 | 0% | 25% (weak sample) |
| `KXWTAMATCH` (WTA match) | 200 | 100 | **4** | **4.0%** | - |
| `KXEPLTOTAL` (EPL total) | 200 | 50 | 0 | 0% | 6.0% |

The four WTA events settled with `result: "scalar"` at fair prices - 0.82/0.18,
0.44/0.56, 0.37/0.63 and 0.65/0.35 - i.e. a fractional payout that no binary
formula produces.

## 3. Why this is a mismatch, not a rounding difference

For a retirement the provider either voids the bet (stake back, zero P&L) or keeps it live
and settles 0/1, depending on whether a set was completed. The venue instead pays a fair
price between 0 and 1. The two functions therefore disagree on the *payout* in the same
state, not merely on the probability, and the disagreement is not symmetric: a void returns
the stake while a scalar payout returns the prevailing fair value, so the sign of the
difference depends on where the fair value sat when the match stopped.

The impact bound is the order of the allowance stack, not a rounding error. Changing a payout
from 0/1 to a fair price moves the per-contract expectation by at most ~1.0, so an
exceptional-state frequency of 4% can move it by up to ~0.04 and a 3% upper bound by up to
~0.03 - the same order as the 0.045 allowance stack that already blocks every candidate.
Scoring a tennis market with the binary formula is therefore unsupported on this evidence,
and the team-sport bounds are small-sample, not zeroes.

## 4. What this does and does not settle

* It **does** establish a concrete, primary-source settlement incompatibility for tennis and
  a documented rule difference for NFL/EPL exceptional states, replacing "unresolved" with
  a specific disagreement and a measured frequency.
* It **does not** provide per-event retirement timing for the four WTA settlements, so the
  applicable Pinnacle clause for each is inferred from the general rule text, not matched
  case by case.
* It **does not** price the state, and it does not license using a sportsbook fair
  probability as an unconditional Kalshi payout expectation.

Consequence for the project: settlement dispositions stay `UNRESOLVED` / unapproved, tennis
cannot be scored with the binary formula, and no gate is relaxed. This evidence strengthens
rather than weakens the existing rejection, because it shows a settlement-induced error term
of the same order as the allowance stack on a universe whose measured dislocations are
already 2.6-2.9x too small.
