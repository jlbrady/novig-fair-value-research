# Frontend integration status

Concise, current view of the backend↔SillySportsDash contract. Update after every
meaningful backend cycle; keep it short. The Python repository owns quantitative meaning.

| Field | Value |
| --- | --- |
| Current API version | `v1` (in progress; no released surface yet) |
| Implemented endpoints | none yet — persistence foundation merged (`669c7a1`); services and API workers in flight |
| Endpoints in progress | `GET /api/v1/health`, `/opportunities`, `/opportunities/{id}`, `/opportunities/{id}/observations`, `/markets/{id}`, `/markets/{id}/observations`, `/trades`, `/trades/{id}`, `/performance/summary`, `/performance/series` |
| OpenAPI location | `api/openapi.json`, generated from the live FastAPI app by `scripts/export_openapi.py` (never hand-edited) |
| Human contract | `docs/API_CONTRACT.md` (semantics, units, enums, examples) |
| Frozen interface spec | `docs/PERSISTENCE_AND_API_SPEC.md` (persistence + API + 14 invariants) |
| Known frontend contract gaps | SillySportsDash is **not mounted** on this machine, so its `docs/API_CONTRACT_REQUESTS.md`, EV dashboard types and adapters have not been inspected; nothing has been accepted or rejected from it yet. Opportunity list semantics (why raw-positive but cost-negative rows appear) must be explained in the adapter. Auth model is read-only and unauthenticated for local development. |
| Pending frontend requests | none received |
| Breaking changes | none (pre-release) |
| Current integration milestone | 1 (canonical models + persistence) complete; 2 (stable read API) and 3 (OpenAPI contract) in progress; 4 (deterministic integration dataset) in progress |
| Last successful API smoke test | not yet run |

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
