# Adversarial review: durable store, services and read API

## Metadata

- Date: 2026-09-18
- Area: red_team
- Scope: `src/nfr/persistence/**`, `src/nfr/services/**`, `src/nfr/api/**`,
  `scripts/{seed_demo_data,import_existing_results}.py` against
  `docs/PERSISTENCE_AND_API_SPEC.md` §8
- Author: parent session (`services_layer`), **not an independent worker**. Two independent
  workers spawned for this review (`persistence_verification`, `api_layer`) produced no files
  and were interrupted; see "Independence" below. Every finding here was reproduced by hand
  before being fixed, and each fix carries a regression test.

## Question Investigated

Can the invariants in the frozen spec be falsified — duplicate records under repeated or
interleaved ingestion, overwritten observation history, unit or float leakage, naive
timestamps reaching the store, trade/opportunity conflation, wrong P&L, broken pagination,
silently ignored filters, ORM or secret leakage, any write-capable route, synthetic data
mixing with live, or a wildcard CORS origin?

## Evidence Inspected

- The frozen spec's §8 invariant list and §4a row contract
- `src/nfr/persistence/{models,records,identity,repositories}.py`
- `src/nfr/services/{record,trading,performance}.py`
- `src/nfr/api/{app,schemas,routes}.py`
- `tests/test_persistence.py` (11 cases), `tests/test_services.py` (18), `tests/test_api.py` (13)
- `research/verify_store_api.py` (15 end-to-end checks, all passing)

## Findings

- VERIFIED FACT — **Defect (medium): a naive `received_at` was silently replaced with "now".**
  Reproduced: a row carrying `received_at = "2026-09-18T12:00:00"` was accepted and stored
  with `observed_at = 2026-09-18 02:53:02+00:00`. The stored value was timezone-aware, so the
  "no naive datetime is persisted" invariant held, but the time axis was silently wrong by ten
  hours. Fixed in `src/nfr/services/record.py`: a *missing* receipt time may still default to
  now, a present-but-naive or unparseable one now fails closed with
  `MISSING_OR_NAIVE_RECEIVED_AT`. Regression test added to the fail-closed parameterisation.
- VERIFIED FACT — **Defect (low/medium): a wildcard CORS origin was accepted.**
  Reproduced: `API_ALLOWED_ORIGINS=*` returned `["*"]` from `allowed_origins()`, contradicting
  the spec's "no wildcard" rule. Fixed in `src/nfr/api/app.py`: a wildcard or an empty origin
  list now raises `ValueError` at app construction, so a misconfiguration fails closed instead
  of publishing the API to every origin. Regression test added.
- VERIFIED FACT — **Defect (medium): a concurrent identical scan raised instead of being
  idempotent.** Reproduced with three threads recording the same rows: no duplicate rows were
  created (the unique identity key held), but two of the three writers raised
  `IntegrityError: UNIQUE constraint failed: events.identity_key`. Fixed in
  `src/nfr/persistence/repositories.py` with a SAVEPOINT-protected get-or-create
  (`_get_or_create`): a lost race now re-reads the winner's row and reports the record as a
  duplicate. Re-verified with three concurrent writers — 0 errors, exactly one creator per
  record, one row each in `events`, `markets`, `opportunities` and `observations` — plus a
  deterministic regression that simulates the lost race by missing the first lookup.
- VERIFIED FACT — Repeated ingestion does not duplicate anything: importing the same 200-row
  artifact twice records 192 observations the first time and reports 192 duplicates the second,
  with 0 new events, markets or opportunities.
- VERIFIED FACT — Observation history is append-only. Two observations in the same minute
  with different content are distinct rows; identical rows are detected as duplicates; a later
  status change leaves the earlier observation's exact decimal text untouched.
- VERIFIED FACT — No write surface exists: the app exposes `GET`/`HEAD` only and
  `POST /api/v1/opportunities` returns 405.
- VERIFIED FACT — No ORM or secret leakage: opportunity, observation and trade DTOs carry no
  `identity_key`, `created_at`, `updated_at`, provider credential, raw payload or account
  field; a test asserts `identity_key` absence on trades.
- VERIFIED FACT — Units and money are exact: `market_price` round-trips
  `0.123456789123` exactly through the store; `probability_edge = fair − implied`;
  `expected_return` is signed and never clamped into `[0, 1]`; probabilities serialise as JSON
  numbers, timestamps as UTC with `Z`.
- VERIFIED FACT — Pagination boundaries behave: `total` is stable across pages, an offset past
  the end returns an empty page with the correct total, `limit > 200` and negative offsets are
  422, and pages are newest-first.
- EMPIRICAL OBSERVATION — Filters that cannot match return `total = 0` rather than ignoring
  the filter (`league=NHL`, `min_expected_value=0.5`), and an unknown `environment` or a bad
  `bucket` is 422.

## Important Negative Findings

- VERIFIED FACT — **The review is not independent.** The two workers spawned for it stalled
  (no files, no reply to status requests, interrupted after ~20–28 minutes), so the same
  session that wrote the code also attacked it. A second, genuinely independent adversarial
  pass remains outstanding and is recorded as such in the Cycle 13 checklist.
- UNKNOWN — Whether a future frontend would prefer different enum spellings or pagination
  shapes; nothing in the mounted `silly-sports-dash` repository constrains them because it has
  no EV concepts at all.

## Assumptions

- INFERENCE — `Settings(api_allowed_origins="")` is the right way to test the empty-origin
  failure, because `env_ignore_empty=True` means an empty environment variable falls back to
  the default rather than reaching the validator.
- HYPOTHESIS — The two confirmed defects were both *silent* failures rather than crashes,
  which is the class most likely to corrupt research records; future reviews should bias
  towards "what does this accept without complaining?" rather than "does it crash?".

## Unresolved Questions

- UNKNOWN — Postgres-specific behaviour (constraint names, `ON CONFLICT` text, numeric
  round-tripping) is untested: the suite runs on SQLite only.
- EMPIRICAL OBSERVATION — Concurrency is now tested for identical writers in one process
  (three threads, SQLite). Multi-process writers against PostgreSQL are still untested.

## Risks / Failure Modes

- The census-observation schema change (nullable `opportunity_id`) is implemented and tested,
  but any older database file created before 2026-09-18 will lack the `market_id`/`selection`
  columns; `create_all` will not alter it. Re-initialise or migrate before upgrading a live
  store.
- `expire_silent_opportunities` transitions only rows that are still `active`; a row already
  `event_started` is never re-evaluated, so a late settlement state must come from the
  settlement path, not this helper.

## Recommended Next Action

Spawn a genuinely independent reviewer (fresh agent, checked brief, adversarial framing) to
attack the fixed surfaces; add a parallel-writer test; and run the suite once against
PostgreSQL before any production deployment. None of this blocks the milestone.

## Reusable Artifacts

- `tests/test_persistence.py` (11 cases) — the persistence layer's missing coverage
- The two regression tests for the defects above (services fail-closed parameterisation and
  API CORS configuration test)

## Conclusion

Three real defects were found and fixed (silent naive-timestamp substitution, wildcard CORS
acceptance, and a concurrent writer raising instead of degrading to a duplicate); every other
invariant in the spec's §8 held under direct attempts to break it. The remaining gap is
independence, not coverage.

## Reuse Status

CURRENT. Supersedes nothing; supersedes the assumption that the persistence commit shipped
with tests (it did not).
