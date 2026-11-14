# SillySportsDash research backend

SillySportsDash looks for pregame sports contracts on **Kalshi** whose executable ask is
cheaper than a fair probability derived from **Pinnacle** odds (read through Owls Insight). It
then simulates the resulting trades and tracks how those simulated trades settle.

**Stage: official paper testing.** Every trade is simulated. No code path places,
cancels or reconciles a real order, and none should be added.

- Website: <https://sillysportsdash.com/research> (frontend repo:
  [`jlbrady/Sports-app-dash`](https://github.com/jlbrady/Sports-app-dash)).
- Read API: <https://162-243-122-231.sslip.io> (interactive docs at `/docs`).
- **Start here**: this README covers the backend. The frontend README covers the website.

## What the numbers mean

| Term | Meaning |
| --- | --- |
| Fair probability | Pinnacle two-way price, de-vigged multiplicatively (each side's implied probability divided by their sum). |
| Raw edge | fair probability − Kalshi executable ask for that side (the YES ask, or the NO ask, which sits on the YES bid). |
| Fee | Kalshi taker fee `ceil_to_cent(0.07 × M × Q × P × (1−P))` for the whole simulated order (Q ≈ $10 / ask), divided by Q. |
| Net edge / EV | fair − ask − fee: the strict expected profit per $1-payout contract. The old 4¢ allowance stack is kept only as the `allowance_adjusted_edge` diagnostic. |
| Paper entry | `ssd-paper-ev` `2.0.0` (see `docs/PAPER_DEMO_CONTRACT.md`): enters whenever EV is above 0 on a fresh, liquid, settleable pregame market. It assumes a $10 taker fill at the observed ask. This is an **assumption, not a confirmed execution**. Limits: one position per event (the best line), 50 open. |
| Open position | A paper entry whose event has not received a finalized Kalshi result. |
| Realized P&L | Settled paper trades only: `quantity × settlement price − stake − fees`. Settlement uses only Kalshi's finalized `yes`/`no` result. Anything else stays `unresolved`. |
| Closing-line value | `GET /api/v1/evaluation/closing-line` (`clv-v1`): for each candidate whose raw edge beat the fee, it reports whether the last valid pre-start Pinnacle price confirmed the edge. This is evidence about the method, not P&L. |
| Synthetic | Seeded demo rows (`data_environment = synthetic`). The API defaults to `live` and never mixes the two unless asked (`environment=all`). |

**Current evidence (2026-11-14).** Typical edges are small. Replayed over 2026-11-14's
observations, v2 would have entered about 34 events, with a median expected profit of 0.45¢
per contract (about 9¢ per $10 trade) and a maximum of 1.6¢. Edges this small are within
reference-price noise, so the closing-line report, split into main and alternate lines, and
the settled results are what will show whether they are real. A short winning streak proves
nothing.

## How it fits together

```text
Owls (Pinnacle odds) ─┐
                      ├─> research/board_census.py  (one cycle: match, de-vig, fee, score)
Kalshi public REST ───┘        │  rows → data/derived/board_census_rows.jsonl (provenance)
                               ├─> nfr.pipeline.persist_scan_rows → SQLite (data/research.db)
                               └─> nfr.paper_demo  (qualify, open paper trades, settle)
kalshi-research runner-start --supervise   runs that worker every 60 s under a persistent
                                           request budget (data/runner/live/*.json)
nfr.api (FastAPI, read-only GET)  ← SillySportsDash (Next.js on Vercel) via RESEARCH_API_BASE_URL
```

Matching is exact: aliases, rule subjects, main or adjacent half-point lines, and a start-time
window. There is no fuzzy approval. The supported paper lifecycles are full-game moneyline,
half-point spreads and totals, regulation soccer totals, and tennis match winner. Integer and
quarter lines, three-way soccer, props, futures and in-play markets are excluded.

## Local development

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'
cp .env.example .env               # fill in locally; never commit
.venv/bin/pytest -q                # expected: all pass, ~5 skipped (they need local evidence files)
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/python scripts/init_db.py
.venv/bin/python scripts/seed_demo_data.py          # optional labelled synthetic data
API_DEFAULT_ENVIRONMENT=all .venv/bin/python -m nfr.api.app   # http://127.0.0.1:8000/docs
.venv/bin/python scripts/export_openapi.py          # after any API schema change (a test pins it)
```

There is no CI. The checks above are the merge gate.

Environment variables (names only): `OWLS_INSIGHT_API_KEY`, `KALSHI_API_KEY_ID`,
`KALSHI_PRIVATE_KEY_PATH`, `KALSHI_API_BASE`, `KALSHI_WS_URL`, `ODDS_API_KEY` (optional control
source), `DATA_DIR`, `DATABASE_URL`, `PAPER_ARTIFACT_DIR`, `API_ALLOWED_ORIGINS`,
`API_DEFAULT_ENVIRONMENT`, `API_HOST`, `API_PORT`.

**Do not run a second live runner.** `docker-compose.paper-demo.yml` includes a runner that
uses the same Owls key as production. Owls allows 300,000 requests per month, and production
uses about 6 per minute (roughly 268k in a 31-day month), so a second runner would exceed the
quota. Locally, use `docker compose -f docker-compose.paper-demo.yml up api web`, or run the
worker once with `--database-url` pointed at a scratch database.

## Production

The server is `root@162.243.122.231` (key `~/.ssh/sillysportsdash_server`). Code is deployed to
`/opt/sillysportsdash`, which is an rsync copy rather than a git checkout. The file
`DEPLOYED_COMMIT` records the deployed version. Compose file: `docker-compose.backend.yml`,
with services `api` (127.0.0.1:8000 behind Nginx with TLS) and `runner`. Data is bind-mounted
from `/opt/sillysportsdash/data`.

```bash
ssh -i ~/.ssh/sillysportsdash_server root@162.243.122.231
cd /opt/sillysportsdash
docker compose -f docker-compose.backend.yml ps
docker compose -f docker-compose.backend.yml exec -T runner kalshi-research runner-status
curl -fsS http://127.0.0.1:8000/api/v1/monitoring     # runner, budget, paper record
docker compose -f docker-compose.backend.yml logs --tail 50 runner
docker compose -f docker-compose.backend.yml stop runner          # stop the runner
docker compose -f docker-compose.backend.yml up -d api runner     # start or restart
```

**Deploy** (from a merged `main`):

```bash
R=$(mktemp -d); git archive origin/main | tar -x -C "$R"; git rev-parse --short origin/main > "$R/DEPLOYED_COMMIT"
ssh … 'cd /opt/sillysportsdash; T=$(date -u +%Y%m%dT%H%M%SZ);
  sqlite3 data/research.db ".backup backups/research-pre-deploy-$T.db";
  tar czf backups/runner-state-$T.tar.gz data/runner/live data/derived/paper_*_cursor.json;
  tar czf backups/source-$T.tar.gz --exclude=./data --exclude=./backups --exclude=./secrets --exclude=./.env .'
rsync -a --exclude data --exclude secrets --exclude .env --exclude backups "$R/" root@162.243.122.231:/opt/sillysportsdash/
# rebuild while heartbeat status is waiting_interval (between cycles); api only if the runner is unaffected
ssh … 'cd /opt/sillysportsdash && docker compose -f docker-compose.backend.yml up -d --build api runner'
```

After a deploy, confirm that `cycles_completed` advances at least twice with
`consecutive_failures = 0`, and that `/api/v1/health` responds.

**Rollback.** Restore the matching `backups/source-*.tar.gz` into `/opt/sillysportsdash`, rebuild,
and restart. Restore the database only if the release changed it: stop both services, copy
`backups/research-*.db` to `data/research.db`, then start them again. Paper-trade and budget
history are append-only, so never restore an older database over newer live records without
taking a backup first.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Website shows no data or synthetic data | `curl https://162-243-122-231.sslip.io/api/v1/health`. Also check the frontend's `RESEARCH_API_BASE_URL`. |
| `runner.stale: true` in `/monitoring` | Run `docker compose … ps` and `logs runner`. The supervisor restarts the worker, and `restart: unless-stopped` restarts the container. |
| Status `waiting_budget` | The persistent window (6 h) is exhausted. `remaining_allowance` and `next_eligible_scan_at` say when it resets. Do not raise limits without checking the provider plan. |
| Many `stale/future external data` rows | Pinnacle event refresh older than 120 s, mostly NHL. This is a real source condition, not a parser bug. |
| `api/openapi.json is stale` test failure | Run `scripts/export_openapi.py` and commit the result. |
| Status filter tests fail after a date passes | Fixtures must use far-future start times, because status is derived from the wall clock. |

## Further reading

`docs/PAPER_DEMO_CONTRACT.md` (strategy rules), `docs/API_CONTRACT.md` (endpoints, units, CLV),
`docs/ARCHITECTURE.md`, `docs/PERSISTENCE_AND_API_SPEC.md`, `docs/REMOTE_DEPLOYMENT.md`, and
`docs/IMPROVEMENT_BACKLOG.md` (ranked next steps). Older cycle reports and prompts under
`docs/` are historical research records, not current instructions.
