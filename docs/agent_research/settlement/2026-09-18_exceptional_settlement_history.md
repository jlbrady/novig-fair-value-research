# Exceptional settlement measured from the venue's own settled history

## Metadata
Worker role: parent (research lead); measurement implemented in `research/settlement_history.py`
Date: 2026-09-18
Repository commit: uncommitted at time of writing; integrated with the Cycle 11 Q4 pass
Branch: main
Task: bound the exceptional (non-binary) payout state from Kalshi's own settled history
Status: complete, pending independent red team
Relevant project phase: Cycle 11 step 4 (settlement evidence gap)

## Question Investigated

The settlement blocker has always been that Kalshi's contract terms allow an
exchange-determined fair-price payout for suspended, abandoned, rescheduled or relocated
games, and no probability for that state was ever evidenced. In the venue's own settled
history for the series this project trades, how often did a market settle at anything other
than a full binary 0/1 payout with a recorded outcome?

## Evidence Inspected

`GET /historical/cutoff` (one request; historical tier ends 2026-07-19) and
`GET /historical/markets?series_ticker=…` (two pages of 100 per series, eleven requests
total, budget twelve) for `KXMLBGAME`, `KXNFLGAME`, `KXNFLSPREAD`, `KXWTAMATCH`,
`KXEPLTOTAL`. Raw responses were **not** persisted by the first version of the script; only
the derived artifact `data/derived/settlement_history.json` and the printed per-series counts
existed. Commit `882e0bb` closed that gap: pages and the cutoff document are now written
through the raw store before parsing and `research/settlement_history.py --offline` rebuilds
every field of the artifact from disk, reproducing the recorded counts exactly.

## Findings

- EMPIRICAL OBSERVATION: 1,000 settled markets / 362 settled events were read. Eight markets
  in `KXWTAMATCH` — four events — settled as `result: "scalar"` with
  `settlement_value_dollars` 0.82/0.18, 0.44/0.56 and 0.37/0.63.
- EMPIRICAL OBSERVATION: exceptional event rate 4.0% of the 100 WTA events scanned; zero in
  MLB (100 events), NFL games (100), EPL totals (50) and NFL spreads (12 events).
- VERIFIED FACT (about the classifier, not the world): an earlier version counted an empty
  `expiration_value` as an exception and a push/`scalar` payout as unsettled, which
  mislabelled 166 settled NFL games. The payout field is the signal; the empty
  `expiration_value` is a completeness gap.
- INFERENCE: exceptional settlement is a real, league-specific state rather than a uniform
  rare tail. Zero counts are rule-of-three upper bounds (3.0%, 3.0% and 6.0% for MLB, NFL
  games and EPL totals; 25% for the twelve NFL-spread events), not zeros.

## Important Negative Findings

- No venue/provider disagreement is observable from Kalshi data alone. This bounds the
  venue's own payout behaviour and does not close the sportsbook-void comparison gap that
  the mapping disposition actually needs. Settlement stays UNRESOLVED.
- The sample cannot support pricing a small team-sport exceptional tail; the bounds are
  upper bounds from zero events, not measured rates.

## Assumptions

Each settled event is one independent observation and a market plus its complementary side
is one event, so the unit of analysis is the settled event. `result: "scalar"` means the
venue paid a fair price rather than a binary outcome.

## Unresolved Questions

- Does a sportsbook void/refund where Kalshi pays a fair price, or the reverse, on the same
  game? Unanswerable without a retained authoritative provider rule document.
- Is the two-page-per-series sample ordered by recency, and how much would a full series
  scrape shift the league rates?

## Risks / Failure Modes

The original artifact had no reproduction path; `882e0bb` fixed that and re-fetching
reproduced the recorded sample exactly, but the sample was collected once, so page ordering,
series imbalance and the 2026-07-19 cutoff can still bias the per-league rates. The WTA
"scalar" cases could be retirements or walkovers rather than the suspension/venue-change
states the mapping disposition worries about; the artifact records `expiration_value` so the
distinction can be re-checked.

## Recommended Next Action

Persist raw pages in the tool (raw-before-parse), then have an independent worker red-team the
classification and the sampling frame before any settlement disposition changes.

## Reusable Artifacts

`research/settlement_history.py`, `tests/test_settlement_history.py`,
`data/derived/settlement_history.json`.

## Conclusion

The exceptional payout path is measured, league-specific and non-zero in WTA; it is not a
uniform rare tail, and the team-sport zeros are small-sample bounds rather than zeros.
Settlement dispositions remain UNRESOLVED because the provider-side comparison is still
missing.

## Reuse Status

CURRENT
