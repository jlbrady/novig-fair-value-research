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
| Fair probability | Pinnacle two-way price, de-vigged proportionally (each side's implied probability divided by their sum). The **robust fair** is the least favourable of the proportional, power and Shin de-vigs. Proportional alone over-weights longshots. |
| Raw edge | fair probability − Kalshi executable ask for that side (the YES ask, or the NO ask, which sits on the YES bid). |
| Fee | Kalshi taker fee `ceil_to_cent(0.07 × M × Q × P × (1−P))` for the whole simulated order (Q ≈ $10 / ask), divided by Q. |
| Net edge / EV | robust fair − ask − fee: the strict expected profit per $1-payout contract. The old 4¢ allowance stack is kept only as the `allowance_adjusted_edge` diagnostic. |
| Maker paper strategy | **Retired 2026-11-15** (stale-reference defect; no edge once stale bids are cancelled, see `docs/PAPER_DEMO_CONTRACT.md`). `ssd-paper-maker` `1.0.0` was simulated resting bids one cent or more below the ask, filled only when a later snapshot shows a trade printed below the bid (or the ask through it), paying the maker fee. A frozen, pre-registered test of the offline maker result; see `docs/PAPER_DEMO_CONTRACT.md`. Orders: `GET /api/v1/paper/maker/orders`. |
| Paper entry | `ssd-paper-ev` `2.3.0` (see `docs/PAPER_DEMO_CONTRACT.md`): enters whenever EV after the fee is above 0 on a fresh, liquid, settleable pregame market. It assumes a $10 taker fill at the observed ask. This is an **assumption, not a confirmed execution**. Limits: one position per event (the best line), 50 open. |
| Open position | A paper entry whose event has not received a finalized Kalshi result. |
| Realized P&L | Settled paper trades only: `quantity × settlement price − stake − fees`. Settlement uses only Kalshi's finalized `yes`/`no` result. Anything else stays `unresolved`. |
| Closing-line value | `GET /api/v1/evaluation/closing-line` (`clv-v1`): for each candidate whose raw edge beat the fee, it reports whether the last valid pre-start Pinnacle price confirmed the edge. This is evidence about the method, not P&L. |
| Synthetic | Seeded demo rows (`data_environment = synthetic`), for local development and tests only. Production holds none: they were purged on 2026-11-14, and `scripts/purge_synthetic.py --apply` removes any that appear. |

**Current evidence (2026-11-14).** Version 2.0.0, which used proportional de-vig only, opened 27
live positions in its first hour, nearly all 8–28¢ longshots that are not profitable under power
or Shin de-vig. Version 2.1.0 requires profit under all three methods. The 2.0.0 trades settle
unchanged as a control group. The
edges are small: replayed over the day's observations, v2 would have entered about 34 events,
with a median expected profit of 0.45¢ per contract (about 9¢ per $10 trade) and a maximum of
1.6¢. Edges this small are within reference-price noise, so settled results and the
closing-line report (split into main and alternate lines) are what will show whether they are
real. A short winning streak proves nothing.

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
.venv/bin/python scripts/seed_demo_data.py          # optional synthetic data, local only
API_DEFAULT_ENVIRONMENT=all .venv/bin/python -m nfr.api.app   # http://127.0.0.1:8000/docs
.venv/bin/python scripts/export_openapi.py          # after any API schema change (a test pins it)
```

CI runs these same checks on every PR (see the pipeline below).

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

## Build, CI and deploy pipeline

1. **Branch and PR.** Work on a branch and open a PR to `main`.
2. **CI** (`.github/workflows/ci.yml`, GitHub Actions) runs on every PR and every push to
   `main`:
   - `ruff check`, `ruff format --check` and `pytest`;
   - a Docker build of the production image, with a `/api/v1/health` smoke test inside it.
3. **Merge** once CI is green. If the API schema changed, regenerate first with
   `scripts/export_openapi.py` and `scripts/export_examples.py`; a test fails if you forget.
4. **Deploy** from your machine, which holds the server key: `scripts/deploy.sh`. It
   - backs up the database, runner state and the current source to
     `/opt/sillysportsdash/backups/`, keeping the newest 3 of each kind (`KEEP_BACKUPS`; a
     database backup is ~800 MB; other files there are never touched), and prints the free
     disk space;
   - rsyncs a clean `git archive` of `origin/main` (never `data/`, `secrets/` or `.env`) and
     writes `DEPLOYED_COMMIT`;
   - rebuilds while the runner is idle between cycles, and installs the hourly raw-archive
     rotation (`deploy/cron-sillysportsdash` → `/etc/cron.d/sillysportsdash`);
   - fails unless the API is healthy, the runner completes two more cycles with no failures,
     and exactly one runner container exists.

   Use `SERVICES=api scripts/deploy.sh` for an API-only change, or
   `scripts/deploy.sh <commit>` to deploy a specific commit.
   `VERIFY_ONLY=1 scripts/deploy.sh` runs only the health checks.

Deploys are deliberately manual: the server key is not stored in GitHub. The frontend deploys
itself, because Vercel builds `main` of `Sports-app-dash` on every merge.

**Disk.** The droplet has 48 GB. Raw provider archives grow ~500 MB/hour (Kalshi `/markets`
pages are ~660 KB each), and `normalized/quotes.jsonl`, `normalized/rejections.jsonl` and
`derived/board_census_rows.jsonl` grow too. `scripts/rotate_raw.sh` runs hourly: each of those
files and every `data/raw/*.jsonl` over 100 MB is renamed to `<stream>-<UTC timestamp>.jsonl`
and gzipped (~20:1); a segment a failed run left behind is finished first. Nothing is deleted.
Tools that read history must read every segment: `nfr.storage.iter_jsonl_lines(path)` (or
`iter_raw_lines(raw_dir, stream)`) yields the rotated `.jsonl.gz` files in time order, then
the live file. Older one-off research scripts read only the live file.
`scripts/disk_guard.sh` runs every 5 minutes: below 3 GB free it stops the runner, and it
restarts it above 6 GB. (2026-11-19 to 11-28 the disk was full and rsyslogd/journald spent
nine days at 100% CPU logging each other's write errors.) Deploys gzip their database backup
and abort if the plain copy would leave less than 2 GB free. Check `df -h /` in the deploy
output.

**Rollback.** Run `scripts/deploy.sh <previous-commit>`. `DEPLOYED_COMMIT` and the backup names
record each previous version. You can also restore `backups/source-*.tar.gz` by hand and rebuild. Restore the database only if the release changed it: stop both services, delete
`data/research.db-wal` and `data/research.db-shm` (the store runs in WAL mode; a leftover
WAL would be replayed onto the restored file), copy `backups/research-*.db` to
`data/research.db`, then start them again. Paper-trade and budget
history are append-only, so never restore an older database over newer live records without
taking a backup first.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Website shows no data or synthetic data | `curl https://162-243-122-231.sslip.io/api/v1/health`. Also check the frontend's `RESEARCH_API_BASE_URL`. |
| `runner.stale: true` in `/monitoring` | Run `docker compose … ps` and `logs runner`. The supervisor restarts the worker, and `restart: unless-stopped` restarts the container. |
| Status `waiting_budget` | The persistent window (6 h) is exhausted. `remaining_allowance` and `next_eligible_scan_at` say when it resets. Do not raise limits without checking the provider plan. |
| Many `stale/future external data` rows | Pinnacle event refresh older than 120 s, mostly NHL. This is a real source condition, not a parser bug. |
| A few 502s on the website for ~10 s | Expected while `scripts/deploy.sh` recreates the API container. The frontend retries once and shows the last good data as Stale. Persistent 502s: check `docker compose … ps` and `logs api`. |
| `api/openapi.json is stale` test failure | Run `scripts/export_openapi.py` and commit the result. |
| Status filter tests fail after a date passes | Fixtures must use far-future start times, because status is derived from the wall clock. |

## Further reading

`docs/PAPER_DEMO_CONTRACT.md` (strategy rules), `docs/API_CONTRACT.md` (endpoints, units, CLV),
`docs/ARCHITECTURE.md`, `docs/PERSISTENCE_AND_API_SPEC.md`, `docs/REMOTE_DEPLOYMENT.md`, and
`docs/IMPROVEMENT_BACKLOG.md` (ranked next steps). Older cycle reports and prompts under
`docs/` are historical research records, not current instructions.
