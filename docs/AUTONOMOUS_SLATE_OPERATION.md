# Autonomous slate operation — scheduling, cadence, budgets and review surface

Subordinate to `docs/KALSHI_GUIDING_PROMPT_UPDATED_2.md`. If anything here conflicts with
the governing prompt (gates, budgets, safety rules), the governing prompt wins. Read
`docs/AGENT_RESEARCH_PROTOCOL.md` for the durable-report requirements that every run and
worker must satisfy.

## 1. Purpose and honest framing

The runner is an **inexpensive monitor plus an evidence accumulator**, not a candidate
factory. The measured state is: 226 scored matched sides in seven families with a best raw
edge of +1.47 cents against a 5.5–6.5 cent requirement, and a forward-information test
showing the venue does not follow the sharp reference (mean movement toward fair ≈ 0).
`research/forward_information.py`, `data/derived/board_census.json`.

The negative now rests on the **fee**, not on the contested allowance stack: 1 of 226 scored
sides ever cleared its own fee, and none cleared fee + 0.005 or fee + 0.045
(`docs/agent_research/experiments/` census red-team reproductions). Account fee precision is
closed conservatively (six-decimal rounding, $0.01/$0.0001 alignment, rebate capped at zero
net fee), so the runner reuses the recorded model rather than re-deriving it.

The one regime that is **not** established is the pre-kickoff window: only 110 rows across
10 sides and 2.14 side-hours were captured inside it. Closing that gap is the runner's
primary evidential purpose.

So the runner exists to catch a rare, large dislocation if one appears, and to accumulate
matched market-hours, settlement outcomes and calibration data. It must never be described
as producing opportunities, and it must carry an explicit quiet-down rule (§8).

## 2. Operating model

```text
daily discovery pass (one per day, before the first slate)
        ↓
deterministic candidate matching + venue revalidation (proposal-only, fail closed)
        ↓
tiered source polling per league  +  one Kalshi WebSocket subscription per window
        ↓
trigger-based scoring (book frame | source price change | selected-market lifecycle)
        ↓
escalation ladder (§6)  →  strict capture bundle when a threshold is crossed
        ↓
settlement pass (§7)  →  calibration artifacts
        ↓
domain services (record_scan / open_demo_trade / settle_demo_trade)  →  durable store (§13)
        ↓
per-run artifact + dashboard regeneration (§9)  →  read API v1 (§13)  →  durable report
```

Slate-following means the runner wakes for windows that actually contain events, not 24/7.

## 3. Cadence tiers (measured, not guessed)

Source price-change rates from `data/derived/refresh_price_coupling.json` (6,237 poll pairs):

| Time to start | Share of poll pairs with a price change | Cadence |
| --- | ---: | --- |
| > 3 h | 0.04% | one poll per 10–15 min |
| 1–3 h | 2.1% | one poll per 3–5 min |
| 30–60 min | 6.0% | one poll per 60 s |
| < 30 min | 4.2% (and the largest moves) | one poll per 15–30 s |
| after start | excluded by the pregame gate | settlement check only |

Rules that follow from the data:

- Cadence is a function of **time to start**, not a fixed interval.
- One Owls request returns the whole league board (all events, all markets, alternate
  lines), so polling cost is per league, never per market.
- A frozen `refreshedAt` means the market is quiet, not unavailable — 0 of 6,237 pairs
  changed price while the clock was frozen. The runner still watches such a market, and
  still refuses to score it as a valid reference until the price clock is inside policy.
- Each poll's scoring must be trigger-based; heartbeat scoring at 30–60 s exists only to
  snapshot unchanged state.

## 4. Budget model

Owls allowance: 300,000 units/month. Kalshi: ≤ 12 requests/second aggregate.

- A 4–6 hour slate window over four leagues at the tiered cadence costs roughly
  1,500–2,500 Owls requests per day (~45–75k/month).
- Flat 24/7 polling at 30 s across four leagues would cost ~350k/month and is therefore
  **prohibited**; it exceeds the allowance and buys nothing the tiers do not.
- The runner must carry a hard monthly counter and refuse to start a window that would
  exceed a configured monthly ceiling, and must record the ceiling in each run artifact.
- Public historical/trade endpoints throttle bursty pagination (observed HTTP 429). Pace
  them at ~1 request/second with bounded backoff; never treat the 12/s ceiling as a budget
  to spend, and keep one collector per endpoint family. Exception (owner, 2026-12-05): the
  runner's `/markets` series listings (~17 per cycle) run in parallel, paced against Kalshi's read
  bucket (600 tokens, 200/s; ~60 tokens per listing): a burst of ~10, then ~0.3 s apart (above
  the 12/s ceiling by owner decision); after any 429 the rest of that cycle's listings are spaced
  0.25 s apart, and each 429 is retried once. Watch `retries` in `board_census.json`.

## 5. Kalshi usage discipline

- WebSocket first for books: one connection, one subscription containing every selected
  ticker, re-snapshot after any reconnect.
- `market_lifecycle_v2` is an exchange-wide stream (observed 8,702 frames in 55 minutes).
  Only frames naming a selected market or event may trigger scoring.
- REST is for discovery, metadata, milestones, fee/rule revision and settlement reads.
- Sequence integrity is validated per sid across all sequenced frames; any gap invalidates
  the affected books and readiness until a new snapshot arrives.

## 6. Escalation ladder

Evaluate every scored row; the first threshold that applies wins:

| Raw edge (fair − executable ask) | Action |
| --- | --- |
| any | log the row; no behaviour change |
| ≥ 0.005 | mark `WATCH`; keep the row in the run artifact |
| ≥ 0.02 | escalate that market to 15 s polling and retain a strict capture bundle |
| ≥ fee per contract | mark `DIAGNOSTIC_ONLY` (still not a candidate) |
| ≥ required raw edge (5.5¢ MLB / 6.5¢ others) | freeze a research-grade capture, run the replay and red-team checklist, and stop the window |

Athrottled escalation must never widen the scoring gates; it only changes observation
density.

## 7. Settlement pass

After each matched event closes, poll the public market record until `result` is set (bounded
retries), record it in `data/derived/matched_market_results.json`, and run
`research/outcome_calibration.py`. Report the settled count **with the power floor**
(~2,401 settled sides to resolve a 0.02 systematic error) so a handful of outcomes is never
presented as calibration.

## 8. Quiet-down and kill rule

Per the stagnation protocol: if a configured number of consecutive slate windows (default 3)
produce no matched side above 2 cents raw edge and no data-quality incident, the runner
automatically drops to the >3 h tier (a passive monitor) and records that it did so. It
resumes full cadence only on a new trigger: a fresh slate after a season boundary, a newly
listed market family, a rule/fee change, a provider capability change, or a user decision.

## 9. Review surface (dashboard)

The dashboard is a **read-only view**. It holds no credentials and never renders account
balances or order controls. Two supported modes, in this order:

1. **Static mode (default, always available):** a generator reads `data/raw/*` and
   `data/derived/*` directly — no network, no server — and emits a static page plus
   `latest.json`. This is what the runner regenerates after each window, and it works with the
   API down.
2. **API mode:** the same generator (or the SillySportsDash frontend) reads the versioned
   read API in §13 instead of the files, so the page shows the durable store's history
   (opportunity lifecycles, observation time series, demo-trade ledger, performance series)
   rather than only the latest artifacts.

Both modes render the same five panels from the same canonical semantics; the API is the
source of truth when it is reachable, and the static page is the fallback. The API is
read-only, so the review surface can never mutate research state.

Minimum panels:

1. **Slate** — event, start, T-minus, mapping status, source fair, Kalshi bid/ask, fee, raw
   edge, net edge, decision, book state, both freshness clocks.
2. **Alerts** — threshold crossings (§6) and data-quality events (missing pair, main-line
   migration, WebSocket gap/reconnect, stale price clock, budget refusal).
3. **Tape** — recent source changes with the measured venue response and latency.
4. **Health** — polls used versus ceiling, WebSocket uptime, observation-cap headroom,
   replay-mismatch count, runner version and git SHA.
5. **Calibration** — settled sides, Brier/log loss when available, and the power floor.

Implementation path: start with the static HTML page plus `latest.json` (Cycle 12 W2), then
add the API-backed mode once the durable store and read API land. Upgrade to a local
Streamlit app only if interactive filtering is genuinely needed. The only data store is the
SQLite research database (PostgreSQL by `DATABASE_URL`); no cloud, no order-entry controls.

## 10. Failure modes the runner must handle

Each of these was observed and fixed once; the runner must keep the fix and its regression
test:

- Main line migrates off the mapped strike → alternate lines are retained and re-checked
  before a candidate is declared unquotable.
- Refresh clock frozen → watch, do not score; clock reactivation is the signal.
- Exchange-wide lifecycle flood → filter to selected markets before scoring.
- Observation budget exhaustion from row explosion → observation cap plus heartbeat
  throttle, both configurable and recorded.
- Serialization/post-capture failure → JSON-safe summary written before analysis; analysis
  failure cannot lose the collection result.
- Duplicate or missing windows → deterministic window boundaries recorded in the artifact;
  replay must reproduce every decision byte-for-byte.
- Date-blind matching → every proposal must match the event date (observed defect that once
  produced a 3.7-cent false edge; `380e439`).

## 11. Replication and provenance

Every run writes one artifact containing: git SHA, runner version, budget ceilings and
actuals, window boundaries, selection ranking and reasons, frame counts, replay-mismatch
count, and the escalation decisions taken. Material findings become a durable report under
`docs/agent_research/` per `docs/AGENT_RESEARCH_PROTOCOL.md`.

## 12. Explicit non-goals

- No order submission, cancellation, or any trading loop; read-only throughout.
- No subscription changes, purchases, cloud deployment or premium feeds.
- No widening of mapping, settlement, freshness, fee, liquidity or sequence gates.
- No shrinking of the allowance stack without settled-outcome calibration.
- No presentation of diagnostic rows as candidates.

## 13. Externally available read API (durable store front door)

Built per `docs/PERSISTENCE_AND_API_SPEC.md` (v1) and the Cycle 13 prompt in
`docs/NEXT_CYCLE_PROMPT.md`. The API is the **read-only** projection of the durable research
store; the runner never writes through it.

Separation of duties:

```text
quant scan result → domain services (record_scan, open/settle demo trade) → durable store
durable store     → read API v1 (FastAPI) → dashboard / SillySportsDash frontend
```

- **Read-only by construction.** There are no endpoints that insert, mutate, settle or
  trigger research. Writes happen only inside the research process through the service layer.
- **Never exposed:** credentials, account identifiers or balances, raw paid-provider payloads,
  internal storage-only columns. Venue tickers, prices and derived probabilities are fine.
- **Configuration:** `DATABASE_URL` (default `sqlite:///data/research.db`),
  `API_ALLOWED_ORIGINS` (comma-separated, default `http://localhost:3000`), `API_HOST`
  (default `127.0.0.1`), `API_PORT` (default `8000`). Binding to a non-loopback address is an
  explicit operator decision, and CORS never uses a wildcard.
- **Self-describing:** `/openapi.json` and `/docs` are the machine-readable contract; the same
  contract is written for humans in `docs/API_CONTRACT.md` with units, enums, timestamp
  format and worked examples. `docs/OPERATIONS_RUNBOOK.md` is the operator path from a clean
  checkout to a served API.
- **Environments:** `live` and `synthetic` records are distinguishable in every response and
  filterable; the API defaults to `live`. Seeded demo data is never research evidence.
- **Budget and safety:** the API makes no outbound requests, so it consumes no Owls or Kalshi
  quota and cannot affect the runner's ceilings. Serving it does not widen any gate.
