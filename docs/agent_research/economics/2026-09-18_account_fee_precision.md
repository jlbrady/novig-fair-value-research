# Account fee precision and rounding: the pipeline's cent assumption is an upper bound

## Metadata
Worker role: parent (evidence closure); no subagent
Date: 2026-09-18
Repository commit / git SHA: `c70cfc6`
Branch: main
Task: close the "account fee precision" evidence gap that appears in ASSUMPTIONS.md as a
conservative .01 assumption
Status: complete
Relevant project phase: Cycle 12d (allowance/fee audit)

## Question Investigated

The pipeline models fees as "round up to the nearest cent" per fill, and ASSUMPTIONS.md records
account precision as an unverified, conservative .01 assumption. Does the venue's authoritative
documentation show that assumption is conservative, generous, or wrong - and is any part of
account-level fee handling still unverified in a way that could make a candidate look better than
it is?

## Evidence Inspected

`https://docs.kalshi.com/getting_started/fee_rounding.md`, fetched 2026-09-18 and retained at
`data/reference/kalshi_fee_rounding.md`, sha256
`7591cf0fb277eaf8fac8aedaf1645e58b61dacb22b5fed20ba7d8ea9f76ffa22` - identical to the hash
already recorded for this page in `docs/evidence/kalshi_maker_fees_evidence.md`, so the two
independent fetches agree. One bounded public GET; no venue account endpoint was called.

## Findings

VERIFIED FACT (verbatim excerpts):

> Direct member balances are aligned to `$0.0001` (`0.01c`). Non-direct member balances are
> aligned to `$0.01` (`1c`).

> Fees are six-decimal dollar amounts (`$0.000001` granularity) ... Every fill produces three fee
> components: Trade fee (fee from the fee model, rounded up to the nearest `$0.000001`), Rounding
> fee (adjustment that restores the user's target balance precision), Rebate (refund from
> accumulated rounding overpayment, aligned to the user's target balance precision). Net fee =
> trade fee + rounding fee - rebate (always >= $0.00).

> The fee accumulator is maintained per order across all fills regardless of whether the fills
> are taker or maker ... Rebates use the user's target balance precision: `$0.0001` for direct
> members and `$0.01` for non-direct members.

EMPIRICAL OBSERVATION (implication, not a venue statement): the modelled "round up to the cent"
fee is an **upper bound** on the trade fee for a direct member (whose grid is $0.0001) and the
per-fill worst case for a non-direct member, which the per-order accumulator then partially
rebates. The documented net fee can never be negative and the rebate only restores accumulated
overpayment, so no reading of this document makes a marginal candidate cheaper than the model's
cent-level bound in a way the model does not already capture.

VERIFIED FACT: the rounding fee is charged on fills whose revenue is finer than the user's
balance grid; the accumulator converges an order's total fee to "what a single equivalent fill
would cost". A single-fill evaluation (which is what the pipeline scores) therefore sits at the
top of the documented range.

## Important Negative Findings

- The public documentation states no per-account fee-precision override mechanism, and the
  pipeline still does not know whether the research account is direct or FCM-cleared. That
  remains UNKNOWN, but the unknown resolves only within the documented bands, both of which the
  cent-level model covers: the model stays on the conservative branch.
- The page does not change the fee *formula* (verified separately against the schedule PDF,
  sha256 `c326a69f...`), so the earlier 42/42 schedule-row reproduction stands.

## Assumptions

The research account's membership class is unknown; the conservative reading (non-direct, $0.01
grid, no rebate credit taken) is what the pipeline assumes. Multi-fill orders would only reduce
the net fee through the accumulator, so ignoring the accumulator cannot flatter a candidate.

## Unresolved Questions

- Whether the research account is direct or FCM-cleared. This is only knowable from the account
  holder and does not change any scored number under the conservative branch.
- How the accumulator behaves on partially filled orders that are cancelled; documented at the
  order level, untested here, and again only able to move fees downward.

## Risks / Failure Modes

- Reading "trade fee = ceil to 6dp" as *cheaper* than the model would be an error for a
  non-direct account, where the rounding fee can add up to a cent on a single fill; the pipeline
  already charges the cent, so the risk is one-directional (conservative).
- The document is HTML-rendered documentation that can change; the retained copy and hash make a
  future change detectable.

## Recommended Next Action

Close this gap: keep the cent-level fee as the conservative bound and stop listing account fee
precision as an open uncertainty in the canonical assumption register. No further requests are
needed, and no allowance changes as a result.

## Reusable Artifacts

`data/reference/kalshi_fee_rounding.md` (retained copy, sha256
`7591cf0fb277eaf8fac8aedaf1645e58b61dacb22b5fed20ba7d8ea9f76ffa22`), referenced from
`docs/evidence/kalshi_maker_fees_evidence.md`.

## Conclusion

The venue's fee-rounding documentation shows the pipeline's cent-level fee model is a
conservative upper bound, not an approximation that could flatter a candidate: trade fees are
rounded up to six decimals, balances align to $0.0001 (direct) or $0.01 (non-direct), and the
per-order accumulator only ever rebates. Account fee precision can therefore be removed from the
open-uncertainty list; the account's membership class stays unknown but is handled conservatively.

## Reuse Status

CURRENT
