# Astra cross-repository review — handoff

Prepared 2026-09-18 for a one-time review of the Python research backend against the
SillySportsDash frontend. Everything below is stated as either **verified** (a command or
file backs it, and the evidence is named) or **assumption** (reasoning, not yet tested).

Backend: `/home/james-brady/projects/novig-fair-value-research`
Frontend (read-only for this project): `/home/james-brady/projects/silly-sports-dash/Sports-app-dash`

## 1. Repository snapshot

| Item | Value |
| --- | --- |
| Branch | `deepseek_model` (in sync with `origin/deepseek_model`) |
| HEAD | `c6ce51d5835d07dca7fce0113987eafbdabbba46` — "Prepare the MVP: API container, entrypoint and convergence plan" |
| Tag | `good-combo-2026-09-18` → `e39e870` |
| Uncommitted changes | **none** at snapshot time; this handoff file is the only addition since, and it is intentionally left uncommitted |
| Frontend HEAD | not modified by this project; its working tree is owned by the frontend agent |

## 2. What the backend implements

Read-only research system, no order path anywhere in the repository.

- **Ingestion and normalisation** — Owls Insight (Pinnacle) REST and Kalshi public REST plus
  a signed WebSocket book stream; raw payloads persisted before parsing
  (`src/nfr/owls.py`, `src/nfr/kalshi.py`, `src/nfr/providers.py`, `src/nfr/storage.py`).
- **Identity and mapping** — canonical event/market model with explicit YES/NO semantics,
  exact participant/line/start matching, Kalshi milestone-start verification, rules-hash and
  contract-terms provenance (`src/nfr/domain.py`, `src/nfr/mapping.py`, `src/nfr/sports.py`).
- **Fair value** — proportional de-vig of two-sided sharp quotes (`src/nfr/fair_value.py`);
  both freshness clocks retained (price-change time vs provider re-observation time).
- **Edge and economics** — fee-resolved net edge with a per-series/event fee regime
  (`src/nfr/signals.py`, `src/nfr/fees.py`), settlement bounds fail-closed
  (`src/nfr/settlement.py`).
- **Durable store** — SQLAlchemy 2.0; events, markets, opportunities, observations and demo
  trades are separate tables with deterministic identity keys, idempotent upserts, exact
  decimal text storage and timezone-aware timestamps (`src/nfr/persistence/**`).
- **Application services** — `record_scan`/`record_row`, `expire_silent_opportunities`,
  `open_demo_trade`/`settle_demo_trade`/`close_demo_trade`, `summary`/`series`
  (`src/nfr/services/**`), plus the research→store handoff (`src/nfr/pipeline.py`).
- **Read API** — FastAPI, GET-only, versioned under `/api/v1` (`src/nfr/api/**`).
- **Operational tooling** — `scripts/init_db.py`, `scripts/seed_demo_data.py` (deterministic
  synthetic dataset), `scripts/import_existing_results.py` (backfill), `scripts/export_openapi.py`,
  `scripts/export_examples.py`, `scripts/docker_entrypoint.sh`, `Dockerfile` (serves the API).

## 3. API surface — endpoints, schemas, nullability, defaults

Generated from the live app into `api/openapi.json`; the authoritative human contract is
`docs/API_CONTRACT.md`. Ten paths, all `GET`:

| Endpoint | Response schema | Query parameters (name — default — nullable) |
| --- | --- | --- |
| `/api/v1/health` | `HealthDTO` | none |
| `/api/v1/opportunities` | `OpportunityPage` | `status[]`, `sport`, `league`, `market_type`, `is_live`, `min_expected_value`, `detected_after`, `detected_before`, `environment` — all nullable, none defaulted in the schema; `limit` — 50; `offset` — 0 |
| `/api/v1/opportunities/{opportunity_id}` | `OpportunityDTO` | `observation_limit` — 50; `observation_offset` — 0 |
| `/api/v1/opportunities/{opportunity_id}/observations` | `ObservationPage` | `limit` — 50; `offset` — 0 |
| `/api/v1/markets/{market_id}` | `MarketViewDTO` | `limit` — 20; `offset` — 0 |
| `/api/v1/markets/{market_id}/observations` | `ObservationPage` | `selection` nullable; `limit` — 50; `offset` — 0 |
| `/api/v1/trades` | `TradePage` | `status[]`, `sport`, `event_id`, `opened_after`, `opened_before`, `strategy_id`, `environment` — all nullable; `limit` — 50; `offset` — 0 |
| `/api/v1/trades/{demo_trade_id}` | `TradeDTO` | none |
| `/api/v1/performance/summary` | `PerformanceSummaryDTO` | `strategy_id`, `environment` — nullable |
| `/api/v1/performance/series` | array of `PerformancePointDTO` | `strategy_id`, `environment`, `since` — nullable; `bucket` — `day` (`hour` also accepted) |

List responses share the envelope `{items, total, limit, offset}`; `limit` is capped at 200.

**Nullability that matters (verified from `api/openapi.json`):**

- `PerformanceSummaryDTO.since` and `.until` are **nullable strings** — they are `null` when
  no demo trade has closed yet. This is deliberate: there is no honest window for an empty
  ledger.
- `HealthDTO.schema_version` is non-null (defaults to `"unknown"` if the migrations row is
  unreadable); `HealthDTO.data_environment` ∈ `live | synthetic | mixed | none`.
- `ObservationDTO.opportunity_id` is nullable **by design**: an observation may be a census
  row for a market/selection that never had a positive edge.
- `TradeDTO.event`/`.market` are nullable; `OpportunityDTO.latest_observation` is nullable
  before the first observation exists.

**Environment defaults (verified in code, and this is subtler than the schema suggests):**

- The OpenAPI schema shows `environment` with `default = null` because the Python signature
  is `str | None = None`. The **effective runtime default** is resolved by
  `default_environment()` in `src/nfr/api/routes.py`: `API_DEFAULT_ENVIRONMENT` if set to
  `live|synthetic|all`, otherwise **`live`**.
- `environment=all` returns live and synthetic rows together; each row still carries its own
  `data_environment`, so nothing is silently mixed.
- `research/verify_store_api.py` and `tests/test_api.py::test_default_environment_is_configurable_for_demo_servers`
  cover both the default and the override.

## 4. Canonical examples and contract verification

- Generated examples: `api/examples/*.json` — eight real API responses over the deterministic
  seed (health, opportunities, opportunity detail, market observations, trades, trade detail,
  performance summary, performance series). Regenerate with `scripts/export_examples.py`;
  `--check` fails on drift.
- OpenAPI: `api/openapi.json`, generated by `scripts/export_openapi.py` (`--check` fails on
  drift). Never hand-edited.
- Cross-repo conformance: `research/contract_conformance.py` diffs `api/openapi.json` against
  the frontend's `lib/research/types.ts`. Latest run: **125 fields matched, 0 drift, 3
  classified divergences, 0 stale exceptions, 2 nullability risks.** It resolves the
  frontend's type aliases and compares enum members, so a renamed field or a narrowed union
  fails the gate.
- The three classified divergences are intentional: `OpportunityDto.event_id` and
  `.market_id` are CLIENT-DERIVED (the row carries nested `event`/`market`), and
  `OpportunityDto.observations` is DEFER (history stays on the dedicated endpoint).

## 5. Verification already performed (commands and results)

| Command | Result |
| --- | --- |
| `.venv/bin/python -m pytest -q` | **292 passed**, 3 warnings |
| `.venv/bin/ruff check .` | clean |
| `.venv/bin/python research/verify_store_api.py` | **15/15 checks pass** (fresh DB init, scan persistence, idempotent replay, census observation without opportunity, demo-trade settlement P&L for won/lost/push/void, performance summary and series, environment separation, API health/pagination/detail/read-only/units/timezone) |
| `.venv/bin/python research/contract_conformance.py` | 0 drift; 3 classified divergences; 2 nullability risks (`since`, `until`) |
| `DATABASE_URL=… scripts/export_openapi.py --check` | matches the live app |
| `python scripts/export_examples.py --check` | 8 examples match the live API |
| Real `uvicorn` smoke on `127.0.0.1:8123` over a fresh DB | health `{opportunities: 7, observations: 401, trades: 5}`; opportunities, market-observations, trades, summary and series all returned data; `POST` → **405**; CORS header `access-control-allow-origin: http://localhost:3000` |
| Frontend fixtures vs our examples (checked for this handoff) | all six frontend `lib/research/fixtures/*.json` are **byte-identical** to `api/examples/*.json` |

## 6. Explicit answers to the three requested checks

1. **Is frontend fixture replacement complete?** — **Yes, complete as of this snapshot, with a
   drift caveat.** `lib/research/fixtures.ts` imports six JSON files and documents them as
   copies of `novig-fair-value-research/api/examples/*.json`; I compared them field-by-field
   and they are currently byte-identical. Nothing verifies that equality automatically across
   repositories, so it can silently rot; see question Q4.
2. **Can `since`/`until` be null?** — **Yes.** They are nullable in
   `PerformanceSummaryDTO` and are `null` when no demo trade has settled. The frontend's
   `lib/research/types.ts` (lines 131–132) declares `since: string; until: string;`
   non-null — this is the one outstanding nullability risk the conformance gate reports.
3. **How is synthetic versus live mode selected?** — Two independent switches, verified in
   code: the **frontend** sets `environment` explicitly on every research call from
   `getResearchEnvironment()`, which is `RESEARCH_API_ENVIRONMENT ?? "all"` (so the dashboard
   shows synthetic lab rows alongside live ones unless pinned); the **backend** uses the
   request's `environment` when present and otherwise resolves `API_DEFAULT_ENVIRONMENT`,
   defaulting to `live`. Row-level `data_environment` is always present, so the two sets stay
   distinguishable in the payload.

## 7. Known issues, disagreements and blockers

**Verified issues**

1. `since`/`until` nullability mismatch (above).
2. OpenAPI does not express the effective `environment` default (schema says `null`,
   runtime says `live`). Behaviour is tested, but a client reading only the schema would
   guess wrong — an argument for a schema-level default or an explicit enum.
3. Fixture copies can drift from `api/examples/*.json` with nothing to catch it.
4. The frontend's own `docs/INTEGRATION_STATUS.md` has been stale at times (it once described
   the backend as unimplemented). Our `docs/INTEGRATION_STATUS.md` is the current source.

**Unresolved research disagreements (not contract issues)**

5. The population negative (best raw edge +1.47¢ across 226 scored sides vs a 5.5–6.5¢
   requirement) rests almost entirely on quiet windows: only 110 rows / 10 sides / 2.14
   side-hours were captured inside six hours of start. The pre-kickoff slate is the one
   regime that could still change the conclusion.
6. The 1.729¢ recovered move came from a single alternate-line observation; whether such
   moves occur often enough to matter is unresolved.
7. The 0.045 allowance stack is an assumption, not a calibration; moving it requires ~2,401
   settled contract sides (12 referenced, 0 settled at the last check).

**Deployment blockers (need the user, not an agent)**

8. No hosting decision or credentials for the API. The image is ready
   (`Dockerfile` + `scripts/docker_entrypoint.sh`) and needs a volume for `/data`.
9. `API_ALLOWED_ORIGINS` must be set to the deployed frontend origin; the app refuses `*`.
10. The frontend needs `RESEARCH_API_BASE_URL` set server-side in its host.
11. MVP data policy undecided: synthetic seed, backfilled real rows, or a budgeted scheduled
    ingestion loop (`docs/AUTONOMOUS_SLATE_OPERATION.md`).

## 8. Questions for Astra

- **Q1 (change one side, which?)** — For `since`/`until`, should the backend always emit a
  window (e.g. the requested window or the ledger's first/last activity) to satisfy a
  stricter frontend type, or should the frontend widen to `string | null`? Backend prefers
  the latter (null is honest); confirm nothing else depends on non-null.
- **Q2 (schema default)** — Should `environment` be expressed as an enum with an explicit
  default in the OpenAPI schema so generated clients cannot mis-guess the runtime default?
- **Q3 (MVP data policy)** — Which dataset should the deployed MVP serve: deterministic
  synthetic seed (safe demo), backfilled real census rows (real but all cost-negative), or
  live scheduled ingestion (real, costs provider quota)? This is also the review's main
  product question.
- **Q4 (fixture drift)** — Should the frontend fixtures be generated from our examples
  (or fetched at test time) instead of copied, and should a cross-repo check fail when they
  diverge? If yes, who owns the generator?
- **Q5 (deployment shape)** — Single container with a volume-backed SQLite file, or Postgres
  from the start? Nothing in the code assumes SQLite, but only SQLite has been exercised.
- **Q6 (research framing)** — Given the negative result, is the MVP's purpose to display
  live research honestly (including "no profitable opportunities") or to demonstrate the
  pipeline on synthetic data? This changes what "done" means for the dashboard.
- **Q7 (pre-kickoff gap)** — Is one bounded pre-kickoff slate capture in scope before the MVP
  ships, or does that wait until after deployment?

## 9. What this handoff does not claim

- No profitability claim of any kind. The research conclusion is a negative for liquid
  pregame mainlines on the tested universe.
- The frontend's browser-verification result is reported from its own status document; this
  project did not independently re-run it.
- Postgres, multi-process serving and deployed-network behaviour are untested.
