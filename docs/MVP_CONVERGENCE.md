# MVP convergence plan

Definition of the initial product for the two-repo system (Python research backend +
SillySportsDash), what is already true, and exactly what the next update must finish.
Subordinate to `docs/PERSISTENCE_AND_API_SPEC.md`; status lives in
`docs/INTEGRATION_STATUS.md`.

## The MVP in one sentence

A deployed read-only research API, fed by this repository's own pipeline, rendered by
SillySportsDash, where every number on screen is backend-computed and every claim is
traceable to a stored observation.

**What the MVP is not:** a betting product. The honest research state is that no liquid
pregame mainline opportunity clears costs, so the dashboard will mostly show raw-positive,
cost-negative rows and a small synthetic demo ledger. That is the correct MVP output; a
dashboard full of +EV rows would mean something is broken.

## Acceptance criteria

1. `GET /api/v1/health` from the deployed API reports `database: ok`, a schema version and
   the data environment in use.
2. The deployed frontend renders all four research routes from that API with
   `RESEARCH_API_BASE_URL` set and no console or request errors.
3. Every displayed edge, expected return and P&L value comes from the API; the frontend
   performs no quantitative derivation (verified by the conformance gate and code review).
4. Synthetic seed rows and real research rows remain distinguishable end to end
   (`data_environment` on every row; the UI labels fixtures).
5. `research/contract_conformance.py` reports 0 drift against the frontend's types, and
   `pytest` is green at the tagged commit.
6. A stranger can reproduce the local pair in three commands from the README.

## Already true (verified)

| Piece | Evidence |
| --- | --- |
| Research pipeline + evidence | 292 tests; census, captures and freeze artifacts under `data/derived/`; cycle reports |
| Durable store | events / markets / opportunities / observations / demo_trades, deterministic ids, idempotent upserts (`src/nfr/persistence`) |
| Read API | 10 GET-only `v1` paths, generated `api/openapi.json`, nine pinned example payloads |
| Contract | R-1…R-8 answered; conformance 127 fields, 0 drift, 3 classified divergences, 0 nullability risks |
| Frontend consumption | frontend reads the API over `RESEARCH_API_BASE_URL`; browser verification passed locally on all four routes |
| Packaging | `Dockerfile` now serves the API; `scripts/docker_entrypoint.sh` initialises the schema then runs uvicorn |

## The gap between here and MVP

Everything above is local. What is missing is **deployment plus configuration**, not
features:

1. **Host the API.** Needs a decision and, unless it runs on hardware you already control,
   new spend — which is a user-authorised action, not something an agent may take.
   Cheapest options, in order:
   - a small container/VM running the image with a volume at `/data` (SQLite file), or
   - any always-on machine you already own, exposed over HTTPS.
2. **Point the frontend at it.** Set `RESEARCH_API_BASE_URL` server-side in the frontend's
   host (Vercel project env) and set `API_ALLOWED_ORIGINS` on the API to that origin.
3. **Decide the data policy for MVP.** Three legitimate choices: synthetic seed only
   (a demo), backfilled real census rows (`scripts/import_existing_results.py`), or a
   scheduled ingestion loop (`docs/AUTONOMOUS_SLATE_OPERATION.md`). The first two need no
   further provider quota; the third spends Owls requests and should be
   budget-constrained.
The `since`/`until` and fixture-drift items in the previous version of this plan were resolved on
2026-09-18: the frontend now tolerates `null`, its fixtures are generated from
`api/examples/*.json`, and expanded rows load the dedicated observations endpoint rather than
expecting an embedded history.

## Configuration matrix

| Where | Variable | MVP value |
| --- | --- | --- |
| API | `DATABASE_URL` | `sqlite:////data/research.db` (volume-backed) |
| API | `API_ALLOWED_ORIGINS` | the deployed frontend origin, comma-separated, never `*` |
| API | `API_DEFAULT_ENVIRONMENT` | `live` in production; `all` for a demo server |
| API | `PORT` / `LOG_LEVEL` | platform-provided / `info` |
| Frontend | `RESEARCH_API_BASE_URL` | the deployed API base URL (server-side only) |

Postgres remains a URL change plus a driver; nothing in the research or API layers assumes
SQLite.

## Readiness checklist

| Item | Owner | State |
| --- | --- | --- |
| Read API + OpenAPI + examples | backend | done |
| Container that serves the API | backend | done (`Dockerfile`, `scripts/docker_entrypoint.sh`) |
| Deterministic seed + backfill | backend | done |
| Conformance gate green | both | done (rerun after any type change) |
| Hosting decision + credentials | **user** | blocked, needs authorisation |
| Frontend env var + redeploy | frontend | pending the API URL |
| `since`/`until` decision | both | done — frontend tolerates `null`; conformance reports 0 nullability risks |
| Data policy for MVP | user | open (seed, backfill, or scheduled ingestion) |
| Browser verification against the deployed pair | frontend | pending |

## Risks and their owners

- **Deployed API reachability** (CORS, HTTPS, cold starts): backend sets
  `API_ALLOWED_ORIGINS`; a health probe is available for uptime checks.
- **SQLite on ephemeral storage**: backend must mount a volume for `/data`, otherwise the
  dataset resets on redeploy.
- **Fixture drift in the frontend**: resolved for the current v1 examples by copying the generated
  payloads; future contract changes still require a coordinated fixture refresh.
- **Over-reading the dashboard**: the UI must keep the "no profitable opportunities" state
  legible rather than implying an edge exists.

## Definition of done for the MVP update

The six acceptance criteria above hold against the deployed pair, with the deployment
recorded in `docs/INTEGRATION_STATUS.md` (API URL, environment, data source, verification
date) and the conformance gate re-run at the deployed commit.
