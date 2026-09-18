# Frontend integration status

Concise, current view of the backend↔SillySportsDash contract. Update after every
meaningful backend cycle; keep it short. The Python repository owns quantitative meaning.

| Field | Value |
| --- | --- |
| Current API version | `v1` (implemented and smoke-tested; local-development surface) |
| Implemented endpoints | `GET /api/v1/health`, `/opportunities`, `/opportunities/{id}`, `/opportunities/{id}/observations`, `/markets/{id}`, `/markets/{id}/observations`, `/trades`, `/trades/{id}`, `/performance/summary`, `/performance/series` — 10 paths, all GET/HEAD |
| Endpoints in progress | none; candidates for later: event-scoped listing, cursor pagination if the frontend asks |
| OpenAPI location | `api/openapi.json`, generated from the live FastAPI app by `scripts/export_openapi.py` (never hand-edited) |
| Human contract | `docs/API_CONTRACT.md` (semantics, units, enums, examples) |
| Frozen interface spec | `docs/PERSISTENCE_AND_API_SPEC.md` (persistence + API + 14 invariants) |
| Known frontend contract gaps | SillySportsDash is **not mounted** on this machine, so its `docs/API_CONTRACT_REQUESTS.md`, EV dashboard types and adapters have not been inspected; nothing has been accepted or rejected from it yet. Opportunity list semantics (why raw-positive but cost-negative rows appear) must be explained in the adapter. Auth model is read-only and unauthenticated for local development. |
| Pending frontend requests | none received |
| Breaking changes | none (pre-release) |
| Current integration milestone | 1–4 complete (models/persistence, read API, OpenAPI contract, deterministic dataset); 5 (frontend consumes local API) blocked on the frontend not being present on this machine |
| Last successful API smoke test | 2026-09-18, real `uvicorn` on 127.0.0.1:8123 over a fresh SQLite store: health reported 7 opportunities / 401 observations / 5 trades; opportunities, market-observations (census), trades, performance summary and series all returned data; `POST` returned 405; CORS returned `access-control-allow-origin: http://localhost:3000`; `api/openapi.json` matches the live app (`scripts/export_openapi.py --check`) |

## Canonical integration dataset

`scripts/seed_demo_data.py --reset` writes a deterministic, synthetic-labelled dataset
(fixed timestamps, stable IDs, `environment=synthetic`) covering every case the frontend
needs to render: an active opportunity with **three** observations, an expired/historical
opportunity (qualified, then stopped qualifying), two further single-observation
opportunities, a census-only market with a negative edge and **no** opportunity, and five
demo trades — one open, one won, one lost, one push, one void — plus a performance summary
and a cumulative series with four closed trades.

Live research rows are imported separately by
`scripts/import_existing_results.py --path data/derived/longer_window_opportunities.jsonl`
(392 observations, 4 events, 4 markets, 2 opportunities from 400 real recorder rows; 8 rows
rejected for having no executable price).

## Convergence checklist (per the cross-repository directive)

1. Canonical backend models + persistence — **done** (`src/nfr/persistence`, spec §3).
2. Stable read API — in progress (`src/nfr/api`).
3. OpenAPI contract — script + generation pending the API landing.
4. Deterministic integration dataset — `scripts/seed_demo_data.py` must cover: active
   opportunity, historical opportunity, multi-observation opportunity, open demo trade,
   winning settled trade, losing settled trade, push/void, performance summary and series.
5. Frontend consumes local API — blocked on the frontend being mounted.
6. End-to-end browser verification — not started.
7. Production deployment — not started (no cloud spend authorised).

## Standing rules

- The backend owns `fair_probability`, `market_implied_probability`,
  `probability_edge = fair_probability − market_implied_probability`,
  `expected_return` (net after fees and allowances per $1 payout), lifecycle states,
  trade settlement and performance maths. The frontend consumes them.
- Frontend requests are product requirements, not schema instructions: each is classified
  ACCEPT / CLIENT-DERIVED / REPLACE / DEFER, and important decisions are recorded in
  `docs/DECISION_LOG.md`.
- Nothing in the API exposes credentials, account data or storage-only fields.
