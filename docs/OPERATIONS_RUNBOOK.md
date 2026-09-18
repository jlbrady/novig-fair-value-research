# Operations runbook

Clean checkout to a served API. Every command in sections 3–6, 8 and 9 was executed as written
while this document was written; section 7 is the networked research instrument, documented
from its CLI and covered by tests rather than run here because it spends provider quota.
Paths are relative to the repository root and use the project virtualenv.

## 1. Install

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

## 2. Configure

```bash
cp .env.example .env
```

| Variable | Default | Meaning |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///data/research.db` | store location; PostgreSQL needs only this URL plus its driver |
| `API_ALLOWED_ORIGINS` | `http://localhost:3000` | comma-separated browser origins; never `*` |
| `API_HOST` | `127.0.0.1` | bind address for `python -m nfr.api.app` |
| `API_PORT` | `8000` | bind port |

No secret is required for the read API. Provider keys are only for research runs and are
never returned by any endpoint.

## 3. Initialise the database

```bash
.venv/bin/python scripts/init_db.py
```

Creates `events`, `markets`, `opportunities`, `observations`, `demo_trades` and
`schema_migrations` (version `2026-09-18-v1`). Re-running is a no-op. Alembic is the
documented production migration path and is deliberately not installed yet; until then a
schema change means a new migration row plus a deploy-time `create_all`.

## 4. Seed synthetic demo data (optional)

```bash
.venv/bin/python scripts/seed_demo_data.py --database-url sqlite:///data/demo.db
```

Writes five labelled `synthetic` observations, four opportunities and five demo trades
(one open, one won, one lost, one push, one void). Synthetic rows never appear in a default
(`environment=live`) query.

## 5. Import existing research artifacts

```bash
.venv/bin/python scripts/import_existing_results.py \
    --path data/derived/longer_window_opportunities.jsonl --limit 200
```

Backfills events, markets, opportunities and observations from a JSONL artifact. Re-running
the same file imports nothing new (it reports them as duplicates) and never deletes history.
A row that fails identity (no participants, no start, no executable price) is counted and
reported with a reason, never stored with an invented value.

## 6. Run the API

```bash
.venv/bin/python -m nfr.api.app
# equivalently: .venv/bin/uvicorn nfr.api.app:create_app --factory --port 8000
```

```bash
curl -s http://127.0.0.1:8000/api/v1/health
curl -s "http://127.0.0.1:8000/api/v1/opportunities?status=active&limit=5"
curl -s http://127.0.0.1:8000/api/v1/performance/summary
curl -s http://127.0.0.1:8000/api/v1/performance/series
```

Interactive documentation is at `http://127.0.0.1:8000/docs`; the OpenAPI schema is at
`/openapi.json`. The contract is written up in `docs/API_CONTRACT.md`.

## 7. Run a research scan into the store

```bash
.venv/bin/python -m research.board_census --polls 1 --max-minutes 3   # persists by default
.venv/bin/python -m research.board_census --polls 1 --no-persist      # artifact only
```

This step needs provider access (`OWLS_INSIGHT_API_KEY`) and spends the recorder's enforced
request budget; it is the only step here that makes external calls. Use `--database-url` to
point a verification run at a scratch store instead of the real one.

The census writes its JSONL provenance artifact first and then hands the finished rows to
`nfr.pipeline.persist_scan_rows`; a store failure is recorded in the run artifact and never
loses the measurement.

## 8. Verify

```bash
.venv/bin/python -m pytest -q
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python research/verify_store_api.py      # end-to-end milestone check
```

`research/verify_store_api.py` runs the whole milestone on a throwaway database: schema,
scan persistence, replay idempotency, census observations, demo-trade arithmetic,
performance, every read endpoint, read-only enforcement, and unit/timezone checks. It prints
one line per check and writes `data/derived/store_api_verification.json`.

## 9. Operate

* **Back up**: stop the API, copy `data/research.db` (SQLite) or `pg_dump` the configured
  database. The store is append-mostly, so a copy is a consistent history snapshot.
* **Change database**: set `DATABASE_URL`, run `scripts/init_db.py`, re-run
  `scripts/import_existing_results.py` for the artifacts you want to keep warm. No research
  code changes.
* **Expose beyond loopback**: set `API_HOST=0.0.0.0` only behind a private network or a
  reverse proxy, and set `API_ALLOWED_ORIGINS` to the real frontend origin. The API has no
  authentication because it is read-only and contains no credentials or account data; do not
  add one without adding authentication first.
* **Observability**: the API logs one line per request through uvicorn; persistence events
  (opportunity created/expired, observation appended, trade opened/settled) are visible as
  row changes and in the scan summaries returned by the service layer.

## 10. Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `no such table: events` | database not initialised: run `scripts/init_db.py` |
| `ModuleNotFoundError: nfr` | run through the venv (`pythonpath` is set by `pyproject.toml` for tests only) |
| Empty `opportunities` | no scan has been imported yet, or the scan found no positive raw edge: run `scripts/import_existing_results.py` |
| `422` on a filter | check the enum values in `docs/API_CONTRACT.md`; `limit` must be ≤ 200 |
| Rows appear under `synthetic` but not `live` | correct: seed data is separated by design |
