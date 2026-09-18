# Durable store services and read API

## Metadata

- Date: 2026-09-18
- Area: experiments (persistence / application services / read API)
- Author: worker `services_layer` (parent-owned integration), with an independent milestone
  harness written by the same worker against the frozen spec
- Prompts: `docs/KALSHI_GUIDING_PROMPT_UPDATED_2.md` (Cycle 13),
  `docs/NEXT_CYCLE_PROMPT.md` (Cycle 13), `docs/PERSISTENCE_AND_API_SPEC.md` (v1, binding)
- Budget used: zero external requests; local SQLite only

## Question Investigated

Can the project's research results be represented canonically, persisted durably, updated
idempotently by repeated runs, queried historically, used to record demo/paper trades,
summarised into strategy performance, and exposed through a small versioned read API — without
changing any quantitative formula, gate or allowance?

## Evidence Inspected

- `docs/PERSISTENCE_AND_API_SPEC.md` §1–§9 (frozen tables, identity rules, units, module
  interfaces, API surface, configuration, required invariants, write scopes)
- `src/nfr/persistence/**` (committed at `669c7a1`, extended here with the census-observation
  schema and `OpportunityRepository.find`)
- `src/nfr/pipeline.py` (the single handoff, child of this cycle)
- `data/derived/longer_window_opportunities.jsonl` (21,802 recorder decision rows; the
  backfill source and the round-trip evidence)
- `silly-sports-dash/Sports-app-dash` (read-only frontend recon, see negative findings)

## Findings

- VERIFIED FACT — The store round-trips real research rows. Importing the first 200 rows of
  `longer_window_opportunities.jsonl` records **192 observations across 4 events, 4 markets
  and 2 opportunities**, and rejects 8 rows with a stated reason. Re-running the identical
  import records **0** new observations, reports **192 duplicates** and creates **0** new
  opportunities.
- VERIFIED FACT — A scan that finds no edge is still a census. Rows with `raw_edge <= 0`
  persist their event, market and an observation with `opportunity_id = NULL` (15 of the 20
  rows in the harness's live import); nothing is invented to attach them to.
- VERIFIED FACT — Demo-trade arithmetic is exact on hand-computed values. Stake 100 at
  `entry_price = 0.50`, fee 0.02/contract: won → `payout 200`, `gross 100`, `net 96.00`,
  `return_fraction 0.96`; lost → `net −102.00`; push and void → `net −2.00` (fee only).
- VERIFIED FACT — The read API is read-only by construction: the only methods on the app are
  `GET` and `HEAD`; a `POST` to `/api/v1/opportunities` returns 405.
- VERIFIED FACT — Units are preserved end to end: `market_implied_probability == market_price`
  for a Kalshi contract, `probability_edge = fair_probability − market_implied_probability`,
  `expected_return` is the signed net figure (−0.005 in the worked example), probabilities
  serialise as JSON numbers in `[0, 1]`, and every timestamp is UTC with a `Z` suffix.
- EMPIRICAL OBSERVATION — `research/verify_store_api.py` runs 15 independent checks against a
  throwaway database (schema, scan persistence, replay idempotency, census observations,
  settlement arithmetic, performance summary/series, live/synthetic separation, every
  endpoint, pagination, filters, read-only enforcement, unit and timezone format) and passes
  **15/15**.
- EMPIRICAL OBSERVATION — The runbook's documented commands were executed as written,
  including a real `python -m nfr.api.app` server answering `curl` on
  `/api/v1/health`, `/opportunities`, `/performance/summary`, `/performance/series` and
  `/openapi.json` against a scratch database seeded with 192 imported live observations.
- INFERENCE — Because market identity excludes the venue ticker (spec §3), two contract sides
  of one Kalshi market collapse to one `markets` row with two opportunities (HOME and AWAY).
  This is correct and was confirmed by the tests, but it means a UI must read `selection` from
  the opportunity, never from the market row.
- INFERENCE — The census-observation rule required a schema change: observations carry
  `market_id` + `selection` and a **nullable** `opportunity_id`, so a never-positive market is
  still recorded without fabricating an opportunity. This is recorded in the spec (§3, §4a,
  §5) in the same commit as the code.

## Important Negative Findings

- VERIFIED FACT — **There is no EV frontend contract to reconcile against on this machine.**
  `/home/james-brady/projects/silly-sports-dash/Sports-app-dash` is `ny-sports-webapp-dash`, a
  Next.js scores/schedule dashboard: `lib/sports/types.ts` (81 lines) has teams, games and
  standings; a repository-wide search for `opportunit`, `probability_edge`, `expected_return`
  and `fair_probability` returns nothing, including on the
  `origin/codex-customizable-dashboard-preview` branch. The contract is therefore written from
  this project's domain model with the backend authoritative, and the field-by-field
  reconciliation is recorded as an open item rather than assumed.
- VERIFIED FACT — Rows without an executable price cannot become observations. Eight of the
  200 imported rows failed closed (`NO_EXECUTABLE_PRICE`): the store's `market_price` is
  non-nullable, and inventing a price would be worse than counting the row as rejected. The
  rejection is reported with its reason, not swallowed.
- VERIFIED FACT — Two sibling builder agents (`services_layer`-named spawn and `api_layer`)
  produced no files for ~28 minutes and did not answer status requests; the API worker was
  interrupted. Their replacement work is this report's subject. Nothing of theirs was
  discarded because nothing had been written.

## Assumptions

- HYPOTHESIS — A future EV frontend will accept backend-computed probabilities, edges and P&L
  rather than recompute them; the DTOs are designed on that basis and `docs/API_CONTRACT.md`
  carries an explicit DTO → TypeScript mapping table.
- INFERENCE — `source = "owls_insight"` is the right default provenance label for a scan row
  whose fair value comes from the provider quote; venue prices inside the same row are the
  executable side and are not modelled as a second observation.

## Unresolved Questions

- UNKNOWN — Whether the EV dashboard's eventual field names and enum spellings match the
  DTOs; the reconciliation checklist is written but cannot be executed until it exists.
- UNKNOWN — Whether any production deployment needs PostgreSQL migrations (Alembic) in this
  cycle's scope; the store is URL-portable but no migration tooling is installed.

## Risks / Failure Modes

- A market whose identity collides (same event, type, period, strike) but whose venue ticker
  changes will keep one market row and gain a new ticker only if the ticker is the newest seen;
  the observation still records `source_market_id`, so the history is not lost.
- `import_existing_results.py` requires participants in the artifact. Older census artifacts
  written before 2026-09-18 lack them and are rejected by design; re-running the census now
  emits them.
- The API has no authentication because it is read-only and loopback-bound; exposing it
  without a private network or proxy would publish research data (never credentials).

## Recommended Next Action

Reconcile `docs/API_CONTRACT.md` against the EV frontend when it appears (field names, enum
spellings, pagination shape, unit conventions), and point the slate dashboard's API mode at
`/api/v1/opportunities` once the runner writes live rows. No quantitative work is unblocked by
this layer; it is a record, not a discovery instrument.

## Reusable Artifacts

- `src/nfr/services/{record,trading,performance}.py` — the only write path into the store
- `src/nfr/api/{app,schemas,routes}.py` — the read-only v1 surface
- `scripts/{init_db,seed_demo_data,import_existing_results}.py` — schema, synthetic seed,
  artifact backfill
- `research/verify_store_api.py` — 15-check end-to-end milestone harness (writes
  `data/derived/store_api_verification.json`)
- `tests/test_services.py` (17 cases), `tests/test_api.py` (12 cases)
- `docs/API_CONTRACT.md`, `docs/OPERATIONS_RUNBOOK.md`

## Conclusion

The second half of the standing first milestone is met: a research scan persists canonically
and idempotently, history is append-only, demo trades are explicit and exact, performance is
derived, and a read-only versioned API serves it all with backend-computed semantics. No
formula, gate, threshold or allowance changed, and no external request was made.

## Reuse Status

CURRENT. Supersedes nothing; it is the first durable account of the persistence/services/API
layer. The frontend reconciliation stays open by evidence, not by omission.
