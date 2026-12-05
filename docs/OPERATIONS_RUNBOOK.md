# Operations runbook

> Production server operations (SSH, `.env`, the three containers, deploys, backups, key
> rotation, nginx, real-money commands) are in [`SERVER_OPERATIONS.md`](SERVER_OPERATIONS.md).
> This runbook covers local setup and the research pipeline.

> **Current procedure:** the root [README](../README.md) is the canonical guide to production
> operations, the CI/deploy pipeline (`scripts/deploy.sh`), backup and rollback. This document
> keeps supporting detail; where the two differ, the README wins.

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
| `API_DEFAULT_ENVIRONMENT` | `live` | data environment list endpoints default to; `all` exposes the seeded synthetic rows |

No secret is required for the read API. Provider keys are only for research runs and are
never returned by any endpoint.

## 3. Initialise the database

```bash
.venv/bin/python scripts/init_db.py
```

Creates `events`, `markets`, `opportunities`, `observations`, `demo_trades` and
`schema_migrations` (latest version `2026-11-13-paper-v1.1`). Re-running is a no-op and
also applies the additive paper-trade provenance columns to an earlier v1 database. Alembic is the
documented production migration path and is deliberately not installed yet; until then a
schema change means a new migration row plus a deploy-time `create_all`.

## 4. Seed synthetic demo data (optional)

```bash
.venv/bin/python scripts/seed_demo_data.py --database-url sqlite:///data/demo.db
```

Writes nine labelled `synthetic` observations, five opportunities and five demo trades
(one open, one won, one lost, one push, one void). Synthetic rows never appear in a default
(`environment=live`) query — serve with `API_DEFAULT_ENVIRONMENT=all`, or pass
`?environment=all`, to see them.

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
| Runner exits at once with `budget_exhausted` | this window's attempt budget is spent: read `remaining` in `runner-status`, wait for the window to roll, or lower cadence |
| Runner refuses to start with `another runner is active` | a live process holds the single-instance lock; stop it or wait. A lock left by a dead pid is recovered automatically |

## 11. Continuous research runner (bounded, restartable cycles)

`kalshi-research runner-start` runs bounded research cycles on an interval. It is an
ordinary restartable application, not a resident agent: it exits when the plan, the budget
or the stop flag ends the run. There is no live order path.

```bash
# what is it doing right now?
.venv/bin/kalshi-research runner-status

# check every minute, rotating six league boards per cycle
.venv/bin/kalshi-research runner-start --supervise --interval 60 \
    --worker ".venv/bin/python -m research.board_census \
        --polls 1 --owls-limit 6 --rest-limit 80 --kalshi-rescan-at 30 --max-minutes 5 --paper"

# keep running across budget windows instead of exiting when one window is exhausted
.venv/bin/kalshi-research runner-start --supervise \
    --worker ".venv/bin/python -m research.board_census \
        --polls 1 --owls-limit 6 --rest-limit 80 --kalshi-rescan-at 30 --max-minutes 5 --paper"

# stop cleanly after the current cycle (honoured during backoff too)
.venv/bin/kalshi-research runner-stop
```

State lives under `data/runner/live/`: `budget.json` (attempts reserved per provider),
`state.json` and `heartbeat.json` (the current view), and the `stop` flag. The ledger is
written **before** a worker starts and reconciled afterward, so a crash can over-count but
never under-count, and a restart resumes the same window instead of starting a fresh one.
The runner reserves the worker's declared `--owls-limit` and `--rest-limit` flags, then
refunds unused attempts only when the worker reports `request_attempts` or `requests_used`
in its JSON output. A failed worker or a missing usage report keeps the full reservation;
that is conservative and visible in `runner-status`. WebSocket usage is one connection per
worker invocation by construction; it is not treated as a cumulative request counter.

`--supervise` changes budget exhaustion from a terminal state into `waiting_budget`: the
runner sleeps in interruptible slices until the persistent window rolls, then resumes the
cycle plan. `runner-stop` remains effective during that wait. `runner-status` and
`/api/v1/monitoring` expose the blocking provider, remaining allowance and
`next_eligible_scan_at` whenever the runner is waiting.

The scheduler paces from the previous cycle start, so a 60-second interval means a new
checkpoint every minute rather than 60 seconds after a worker finishes. The runner refreshes
`heartbeat.json` every 30 seconds while a worker process is running, so a long capture is not
misreported as stale merely because the worker has not exited.

The purchased Owls MVP plan allows 300,000 REST requests/month and 400/minute. Six
rotating league-board reads per minute have a raw upper bound of 8,640/day (267,840 in a
31-day month), below that monthly allowance. Kalshi meters reads with a token
bucket (600 tokens, 200/s); discovery is paced against it (research.board_census) and capped at
80 attempts per cycle, with three of those reserved for settlement. A cycle reads Kalshi twice:
the main pass, and a re-scan 30 s in (`--kalshi-rescan-at`, owner request 2026-12-05) that scores
fresh Kalshi prices against the same Pinnacle quotes, so a Kalshi-side move is acted on ~30 s
sooner. Every attempt, retry and page is reserved before it is sent. The persistent six-hour
ceilings are therefore 2,160 Owls and 28,800 Kalshi REST attempts (80 x 360 cycles; 7,200 until
2026-12-05, which ran out ~4 h into busy windows and paused scanning, then 14,400 for one
pass a cycle). `config/runner.yaml` may lower them; a higher number is refused. A deliberate
ceiling change migrates the ledger in place and preserves its window, spend and lifetime
totals. Two runners cannot share a ledger: `runner-start` refuses while a live pid holds the
lock and recovers a lock whose process died.

`--dry-run` exercises the same scheduling, persistence, exhaustion, backoff and stop paths
against `data/runner/dryrun/` with no provider call at all. Its records are mechanics only
and are never strategy evidence.

## 12. Prospective paper ledger

The prospective record is deliberately separate from the research store and from synthetic
or replayed results: `data/prospective/` holds append-only `decisions.jsonl`, `fills.jsonl`
and `settlements.jsonl`. A decision is written **before** its outcome exists, carrying the
source observation ids, fair value, executable price, modelled fee, latency and uncertainty
allowances, expected EV, strategy version, execution assumption and size.

The ledger refuses anything that would contaminate the record: non-prospective provenance, a
qualified decision without positive size and positive expected value, a fill on a rejected
decision, a fill larger than the authorised size, a maker fill without explicit evidence,
settlement of an unfilled position, and settlement before the decision. A touched price is
never treated as a fill.

```bash
.venv/bin/kalshi-research prospective-status    # decisions, rejections, open, realized P/L, drawdown
```

## 13. Monitoring endpoint

`GET /api/v1/monitoring` answers the operational questions a dashboard needs, without
reading JSON on disk and without touching the research tables:

```json
{
  "runner": {"status": "running", "stale": false, "last_success_at": "...",
             "heartbeat_age_seconds": 12.5, "cycles_completed": 34, "cycles_failed": 2,
             "budget": {"limits": {...}, "spent": {...}, "remaining": {...}}},
  "prospective": {"decisions": 0, "rejected": 0, "open": 0, "settled": 0,
                  "realized_net_pnl": "0", "max_drawdown": "0"},
  "generated_at": "..."
}
```

It is read-only and side-effect free — polling it cannot create runner state or disturb a
cycle in flight — and it reports `"status": "never_started"` with zeroed budgets when
nothing has run, rather than implying activity. `stale` becomes true when a run claims to be
`running` but its heartbeat is older than `stale_after_seconds`, which is how a dead or
wedged process is distinguished from a quiet one. Adding this endpoint does not change any
existing v1 payload: it is additive, and `research/contract_conformance.py` remains
CONFORMANT with 0 drift and 0 unmapped interfaces.

SillySportsDash consumes it from the research-lab page (`components/research/monitoring-panel.tsx`):
system status, stale heartbeat, budget spent/remaining per provider, and the prospective paper
record (decisions, rejections, open, settled, uncertain fills, realized P&L, drawdown). The
frontend has no fixture for this surface, so in fixtures mode the panel states that operational
monitoring needs the API rather than inventing a healthy system. `scripts/verify-integration.sh`
asserts the panel renders from the live API.

## 14. System health (server, storage, pipeline, budget, API)

`GET /api/v1/system/health` is the end-to-end view behind SillySportsDash's **System** page. It
returns a list of checks, each `ok`, `warn`, `critical` or `unknown` (no data is never shown as
healthy), the overall `status` (the worst check), 24 h of server history in 10-minute buckets,
a disk forecast, runner/pipeline state, request budget and the API's own report cache.

Server measurements come from `scripts/host_agent.py`, run every minute by cron
(`deploy/cron-sillysportsdash`) because the API container cannot see the machine. It writes
`data/ops/host.json` and appends to `data/ops/host_history.jsonl` (7 days). It measures CPU
(with the busiest processes, mapped to their container), memory, disk, systemd services,
containers, the journal's 5-minute line rate, the TLS certificate, clock sync, storage
(database, raw/normalized/derived logs, deploy backups) and the last run of
`scripts/rotate_raw.sh` and `scripts/disk_guard.sh` (`data/ops/rotation.json`,
`data/ops/disk_guard.json`). Its errors go to `/var/log/sillysportsdash-host-agent.log`.

Thresholds live at the top of `src/nfr/api/system.py`; each names the failure it would have
caught (2026-11-19: disk full, rsyslogd/journald at 100% CPU for nine days). `/api/v1/health`
also reports `degraded` when the disk is under 4 GB free or the disk guard has paused the
runner, so every research page's status pill shows a server fault too.

