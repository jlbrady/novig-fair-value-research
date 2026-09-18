# Kalshi maker-fee evidence (retrieved 2026-09-18)

Primary-source capture supporting `research/passive_fill_measurement.py` and the Cycle 10
conclusion. Hashes are of the full documents as retained in `data/reference/` or fetched at
retrieval time.

## Sources

| Document | URL | sha256 |
| --- | --- | --- |
| Fee schedule PDF (12 pages, effective 2026-07-07) | https://kalshi.com/docs/kalshi-fee-schedule.pdf | `c326a69f596a11e8f8be2620402d39a8d4823920c21cc97c93a114d862699601` |
| Machine-readable API spec (`openapi.yaml`) | https://docs.kalshi.com/openapi.yaml | `30e750f714ab37e17f453af11a659f12a300cf8d44241696c473b2e415aa227f` |
| API reference, Get Series / `FeeType` | https://docs.kalshi.com/api-reference/market/get-series.md | `76b79fe5581c8e88196f6fa4d17e9375fce392b6526a184c23fdd30f2b4af60a` |
| API documentation, Fee Rounding | https://docs.kalshi.com/getting_started/fee_rounding.md | `7591cf0fb277eaf8fac8aedaf1645e58b61dacb22b5fed20ba7d8ea9f76ffa22` |
| API changelog | https://docs.kalshi.com/changelog.md | retained at `data/reference/kalshi_changelog.md` |

The fee-schedule URL is served behind a bot checkpoint that returned HTTP 429 on the first
attempt of this session and succeeded on a later retry; the retained PDF is the primary
source used below. Nothing here is taken from a secondary summary.

## 1. Maker fees: documented formula and defaults

Fee schedule PDF, "Trading Fees" (verbatim):

> Trading fees are only charged for orders that are immediately matched with orders sitting
> on the orderbook. Trading fees are not charged for orders placed that are not immediately
> matched and are instead left as resting orders on the orderbook unless they are included
> in our "Maker Fees" section.
>
> fees = round up(M x 0.07 x C x P x (1-P))
>
> P = the price of a contract in dollars (50 cents is 0.5); C = the number of contracts
> being traded; M = the multiplier for each contract (default is 1 unless otherwise
> indicated); round up = rounds up such that the fee + positionCost is rounded to a
> centicent

Fee schedule PDF, "Maker Fees" (verbatim):

> fees = round up(M x 0.0175 x C x P x (1-P))
>
> P = the price of a contract in dollars (50 cents is 0.5); C = the number of contracts
> being traded; M = the multiplier for each contract (**default is 0 unless otherwise
> indicated**); round up = rounds up such that the fee + positionCost is rounded to a
> centicent
>
> Maker fees are charged for orders placed that are not immediately matched and are instead
> left as resting orders on the orderbook. These fees are only charged when a trade is
> ultimately executed, there are no fees associated with canceling a resting order.

So `0.0175 = 0.07 x 0.25`: at the same multiplier a maker fill costs a quarter of the taker
fee for that price, while a series that indicates no maker fee effectively has `M = 0` and
pays nothing. Which of the two applies is the per-series question left open below.

## 2. Which series charge a maker fee

`GET /series/{ticker}` (public, observed 2026-09-18):

| Series | `fee_type` | `fee_multiplier` |
| --- | --- | --- |
| `KXNFLSPREAD` | `quadratic_with_maker_fees` | 1 |
| `KXMLBGAME` | `quadratic_with_maker_fees` | 0.5 |
| `KXWTAMATCH` | `quadratic_with_maker_fees` | 1 |
| `KXEPLTOTAL` | `quadratic` | 1 |

The API reference defines the type names (verbatim):

> FeeType is a string representing the series' fee structure... 'quadratic' is described by
> the General Trading Fees Table, 'quadratic_with_maker_fees' is described by the General
> Trading Fees Table with maker fees described in the Maker Fees section,
> 'quadratic_with_combo_maker_fees' is the same maker-fee structure with a 0.5 maker
> multiplier instead of 0.25, 'flat' is described by the Specific Trading Fees Table.

Changelog, update labelled **August 22, 2026** (verbatim):

> * Maker fees will be enabled at 5:00 AM ET on Thursday, August 20, after the maintenance
>   window.
>
> For combo trades, if a quoter executes against an order that has rested on the book for
> less than five seconds, both parties' fees will be adjusted: the quoter will pay the maker
> fee, and the resting counterparty will pay the taker fee. The maker fee uses a fee
> multiplier of `0.5`, rather than the standard `0.25`.

The only maker-fee exemption found in the changelog is for markets composed entirely of
independent NFL components (`KXMVECROSSCATEGORY0-SHARD1`); none of the mapped markets is
such a combo market.

## 3. Balance precision

Fee Rounding page (verbatim):

> User balances have a target precision before and after every fill: Direct member balances
> are aligned to `$0.0001` (`0.01c`); Non-direct member balances are aligned to `$0.01`
> (`1c`).
>
> The fee accumulator is maintained per order across all fills regardless of whether the
> fills are taker or maker.

The project's `.01` balance-precision assumption is therefore conservative for a direct
member (`$0.0001` target) and exact for a non-direct member. Which one this account is
remains unverified.

## 4. What is still unverified

* The fee schedule's Non-Standard Fees table lists per-series Maker and Taker multipliers in
  a two-column layout that did not extract cleanly. Page-by-page checks of all 12 pages show
  `KXNFLSPREAD` and `KXEPLTOTAL` appear nowhere in the schedule text, while `KXMLBGAME` and
  `KXWTAMATCH` appear adjacent to `1 1` values whose row association the extraction does not
  establish (the plain and `-layout` extractions interleave the two columns differently).
  Under the schedule's "`M` defaults to 0", an absent series would pay no maker fee - which is
  why both the `M = 0` and the series-multiplier bounds are reported in
  `data/derived/passive_fill_measurement.json` rather than assuming either. The recovered
  dislocation fails under both, so the ambiguity does not change the conclusion.
* Whether a `quadratic_with_maker_fees` series absent from that table has `M = 0` or inherits
  its taker multiplier is exactly the unresolved question; the recovered one-cent dislocation
  fails under both.
* Account-level fee precision and any account fee overrides remain unverified.
