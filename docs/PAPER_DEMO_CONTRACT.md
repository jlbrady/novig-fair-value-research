# Paper demo contract v1.1

Status: agreed 2026-11-13 for the official SillySportsDash paper-trading demo.

This is an additive extension to the frozen v1 read contract. Existing fields and endpoint
semantics do not change. The backend remains the only owner of opportunity qualification,
trade sizing, execution assumptions, settlement and P&L.

## Safety boundary

- Every position is simulated and must expose `is_simulated: true`.
- There is no order, cancellation or withdrawal endpoint.
- An observed quote is not evidence of a fill. Automated demo entries use
  `execution_assumption = "assumed_taker_fill_at_observed_ask"`.
- Eligible entries require live data, a valid and fresh source, an executable ask with
  sufficient displayed liquidity, verified fee inputs, positive net EV, a future event and no
  prior entry for the same venue contract, selection and strategy version.
- Missing, stale, ambiguous or exceptional settlement remains unresolved. It is never mapped to
  win, loss, push or void without authoritative venue evidence.

## Strategy `ssd-paper-ev-v1`

The first operational strategy is intentionally small and reproducible:

- fixed simulated stake: `$10.00` per qualifying contract selection;
- quantity: `stake / observed_ask`, with no rounding credit;
- entry: observed Kalshi ask, labelled as an assumed taker fill;
- fee: the backend's recorded per-contract fee times quantity;
- source reference age must be at most 120 seconds at scoring time;
- the reference must be valid and scored after receipt;
- the event must not have started, and the market must not be in-play;
- executable ask, fee and net edge must be present;
- net edge must be strictly positive and at least the recorded required threshold;
- displayed size at the ask must cover the full computed quantity;
- at most 20 live paper positions may be open for this strategy;
- at most one open position per event, counted across every version of the strategy
  (since `1.1.0`). Moneyline, spread and alternate total lines on one game are one
  correlated bet; later qualifying lines are rejected with a `correlated exposure` reason;
- only one position may be opened for a `(venue_ticker, selection, strategy_version)` tuple.

Version history: `1.0.0` (2026-11-13) had no per-event cap; `1.1.0` (2026-11-14) adds it after
production showed four simultaneous fee-clearing alternate totals on one NCAAF game. No live
`1.0.0` position was ever opened, so no historical result is reinterpreted.

No qualifying opportunity is a valid outcome. The system must not manufacture a trade to fill
the page.

The same strategy applies to every source-backed profile in this order:
`NHL, NBA, NCAAB, NFL, MLB, NCAAF, EPL, UCL, ATP, WTA`. Hockey and basketball are sampled first;
one failed or empty league cannot remove the request allocation for later leagues. A default
cycle is capped at 10 Owls requests, 22 Kalshi market-list requests and 10 settlement reads,
within the existing runner window.

Supported paper lifecycles are full-game two-way moneyline, half-point spread and half-point
total markets. NHL includes overtime/shootout, NBA/NCAAB/NCAAF/NFL include overtime, MLB includes
extra innings, soccer totals are regulation-only, and tennis is match winner. Integer/quarter
lines, soccer three-way winners, player props, futures and live markets are excluded. A missing
or unsupported lifecycle rejects the entry rather than creating an unresolved position.

## Durable trade fields

`GET /api/v1/trades` and `GET /api/v1/trades/{demo_trade_id}` add these optional fields:

```text
entry_source: string | null
entry_observed_at: ISO-8601 UTC | null
entry_quote_age_seconds: number | null
entry_available_liquidity: number | null
entry_fees_total: number | null
execution_assumption: string | null
settlement_status: "pending" | "resolved" | "unresolved"
settlement_source: string | null
settlement_observed_at: ISO-8601 UTC | null
settlement_note: string | null
```

Legacy and explicitly seeded trades may leave these fields `null`, except
`settlement_status`, which defaults to `pending`. Frontends must label missing provenance
instead of inventing it.

`entry_observed_at` is the source quote timestamp. `opened_at` is when the simulated decision
was recorded. `payout`, `gross_pnl`, `net_pnl` and `return_fraction` retain their v1 meanings and
are populated only when `settlement_status = "resolved"`.

## Settlement

The only automated settlement source in this phase is the public Kalshi market record:

1. poll `/markets/{venue_ticker}` after the scheduled event start;
2. require `status = "finalized"`, a `result` of `yes` or `no`, and `settlement_ts`;
3. derive the selected contract value from the stored `yes_side`, the selected canonical side
   and the venue result;
4. record `settlement_source = "kalshi_market_result"` and the settlement timestamp;
5. apply the entry fee and store realized P&L through the existing backend settlement service.

If the market is still active or closed, the trade remains `open` with
`settlement_status = "pending"`. If a closed event has no authoritative result for more than 48
hours, it remains `open` but is marked `settlement_status = "unresolved"` with a reason. A
partial or exceptional settlement is unresolved unless its authoritative result semantics are
implemented and tested.

## Frontend presentation

The SillySportsDash research section must:

- show a persistent `Paper Trading / Demo` label;
- show live versus synthetic provenance per row and never merge them unlabelled;
- show quote freshness and source timestamps for opportunities;
- show runner status, heartbeat age, budget and last ingest time;
- show entry price, size, fee, execution assumption and settlement provenance for trades;
- keep estimated entry EV visibly separate from realized paper P&L;
- state that a positive estimate or a winning sample does not guarantee profitability.

## Additive multi-sport summary fields

`GET /api/v1/performance/summary` adds:

```text
breakdown_by_league: [{
  sport: string,
  league: string,
  total_trades: integer,
  open_trades: integer,
  closed_trades: integer,
  wins: integer,
  losses: integer,
  pushes: integer,
  voids: integer,
  total_staked: number,
  realized_net_pnl: number,
  realized_return_fraction: number
}]
```

The backend computes every row. The frontend may filter or sort these rows but must not rederive
their P&L. An empty list means no settled paper performance by league, not that the sport is
unsupported.

`GET /api/v1/monitoring` adds:

```text
paper_coverage: {
  generated_at: timestamp | null,
  leagues: [{
    sport: string,
    league: string,
    events: integer,
    observations: integer,
    fresh_eligible_markets: integer,
    positive_net_ev_candidates: integer,
    paper_entries: integer,
    rejection_reasons: [{reason: string, count: integer}],
    settlement_coverage: string,
    coverage_gap: string | null
  }],
  unsupported: [{sport: string, league: string | null, reason: string}]
}
```

Coverage is persisted after each bounded cycle and survives process restarts. It is operational
diagnostics, not performance. Missing coverage data is displayed as unavailable rather than as a
series of zeroes.

## Operational contract

- Polling and retries are bounded by the existing persistent runner budget.
- A repeated scan or worker retry is idempotent and cannot create a second entry.
- The durable database is the source of truth for opportunities and trades.
- The read API is side-effect free; only the runner's application services write.
- The deployed frontend obtains the API URL from the server-only
  `RESEARCH_API_BASE_URL`. Fixtures remain a labelled fallback, never presentation of live
  performance.
