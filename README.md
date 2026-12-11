# SillySportsDash research backend

SillySportsDash looks for pregame sports contracts on **Kalshi** whose executable ask is
cheaper than a fair probability derived from **Pinnacle** odds (read through Owls Insight). It
simulates the resulting trades (paper trading, always on) and, when the owner switches it on,
mirrors them as real Kalshi orders inside hard limits.

**Release: v1.0.0, "Live Trading Release - (Kalshi Supported)"** (2026-12-01; see
[`CHANGELOG.md`](CHANGELOG.md)). Paper trading runs continuously. Real money is an owner-gated
mirror of it: OFF by default, turned on from the website with the site password, $10 per order
(owner, 2026-12-04; was a $1 trial), $100/day loss limit, 50 open positions. Design and gates:
[`docs/LIVE_TRADING.md`](docs/LIVE_TRADING.md). Running the server by hand:
[`docs/SERVER_OPERATIONS.md`](docs/SERVER_OPERATIONS.md).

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
| Paper entry | `ssd-paper-ev` `2.5.0` (see `docs/PAPER_DEMO_CONTRACT.md`): enters whenever EV after the fee is above 0 on a fresh, liquid, settleable pregame market. It assumes a $10 taker fill at the observed ask. This is an **assumption, not a confirmed execution**. Limits: one position per game (the best line), 50 open. |
| Best-venue paper (`ssd-paper-ev-best` 1.1.0) | On in production. A $10 paper strategy (1.0.0 was $1) across Kalshi, Novig and ProphetX, priced against the same Pinnacle fair: per event only the venue with the highest expected profit of the $10 position opens; the others are recorded as alternatives. Fees and settlement rules per venue: `config/venue_fees.yaml`. See `docs/PAPER_DEMO_CONTRACT.md`. |
| Live order | When real money is ON, the executor sends the same position as a real Kalshi immediate-or-cancel limit at that ask: $10 per order (owner, 2026-12-04; was a $1 trial), only if expected profit is still positive at the live-size fee (`docs/LIVE_TRADING.md`). Recorded in `live_orders`, including skipped signals and why. |
| Open position | A paper entry whose event has not received a finalized Kalshi result. |
| Realized P&L | Settled paper trades only: `quantity × settlement price − stake − fees`. Settlement uses only Kalshi's finalized `yes`/`no` result. Anything else stays `unresolved`. |
| Closing-line value | `GET /api/v1/evaluation/closing-line` (`clv-v1`): for each candidate whose raw edge beat the fee, it reports whether the last valid pre-start Pinnacle price confirmed the edge. This is evidence about the method, not P&L. |
| Synthetic | Seeded demo rows (`data_environment = synthetic`), for local development and tests only. Production holds none: they were purged on 2026-11-14, and `scripts/purge_synthetic.py --apply` removes any that appear. |

**Latest evidence (final review, 2026-12-01):** the taker strategy's clean closing-line value is
−0.74¢ ± 0.32¢ per contract over 64 events, so no edge is demonstrated (`docs/FINAL_REVIEW_2026-12-01.md`).

**Earlier evidence (2026-11-14).** Version 2.0.0, which used proportional de-vig only, opened 27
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
kalshi-research live-executor              every 5 s: fresh paper trades → gates + limits →
  (executor container, trade key)          Kalshi IOC limit order (POST /portfolio/events/orders)
nfr.api (FastAPI: GET everything; POST only /live/control, the arm switch)
                                  ← SillySportsDash (Next.js on Vercel) via RESEARCH_API_BASE_URL
```

Matching is exact: aliases, rule subjects, main or adjacent half-point lines, and a start-time
window. There is no fuzzy approval. The supported paper lifecycles are full-game moneyline,
half-point spreads and totals, regulation soccer totals, EPL/UCL three-way results and
Asian-handicap spreads (since 2.5.0), and tennis match winner. Integer and quarter lines,
props, futures and in-play markets are excluded.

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

Environment variables (names only): `OWLS_INSIGHT_API_KEY`, `KALSHI_API_BASE`,
`KALSHI_WS_URL`, `ODDS_API_KEY` (optional control source), `DATA_DIR`, `DATABASE_URL`,
`PAPER_ARTIFACT_DIR`, `API_ALLOWED_ORIGINS`, `API_DEFAULT_ENVIRONMENT`, `API_HOST`, `API_PORT`,
`API_ACCESS_TOKEN`; real money: `KALSHI_TRADE_KEY_ID` (+ `KALSHI_TRADE_KEY_PATH`, set by
compose), `LIVE_EXECUTION_ENABLED`, `LIVE_CONTROL_TOKEN`. Which container gets which is in
`docs/SERVER_OPERATIONS.md` §3. The legacy `KALSHI_API_KEY_ID` / `KALSHI_PRIVATE_KEY_PATH` are
blanked in every container.

**Do not run a second live runner.** `docker-compose.paper-demo.yml` includes a runner that
uses the same Owls key as production. Owls allows 300,000 requests per month, and production
uses about 6 per minute (roughly 268k in a 31-day month), so a second runner would exceed the
quota. Locally, use `docker compose -f docker-compose.paper-demo.yml up api web`, or run the
worker once with `--database-url` pointed at a scratch database.

## Production

The server is `<deploy-user>@<server-ip>` (key `<ssh-key>`). The real values of `<server-ip>`, `<deploy-user>` and `<ssh-key>` are kept privately by the owner (`docs/SERVER_OPERATIONS.local.md`, gitignored), not in this public repository. Code is deployed to
`/opt/sillysportsdash`, which is an rsync copy rather than a git checkout. The file
`DEPLOYED_COMMIT` records the deployed version. Compose file: `docker-compose.backend.yml`,
with services `api` (127.0.0.1:8000 behind Nginx with TLS), `runner` (scan + paper trading)
and `executor` (real money; the only holder of the Kalshi trade key). Data is bind-mounted
from `/opt/sillysportsdash/data`. **Full manual: [`docs/SERVER_OPERATIONS.md`](docs/SERVER_OPERATIONS.md).**

```bash
ssh -i <ssh-key> <deploy-user>@<server-ip>
cd /opt/sillysportsdash
docker compose -f docker-compose.backend.yml ps
docker compose -f docker-compose.backend.yml exec -T runner kalshi-research runner-status
docker compose -f docker-compose.backend.yml exec executor kalshi-research live-status
docker compose -f docker-compose.backend.yml exec executor kalshi-research live-disarm   # real money OFF
TOKEN=$(sed -n 's/^API_ACCESS_TOKEN=//p' .env)      # the API requires it; never print it
curl -fsS -H "x-research-token: $TOKEN" http://127.0.0.1:8000/api/v1/monitoring | head -c 400
docker compose -f docker-compose.backend.yml logs --tail 50 runner    # or api, executor
docker compose -f docker-compose.backend.yml stop runner              # stop the runner
docker compose -f docker-compose.backend.yml up -d api runner executor   # start or restart
```

## Build, CI and deploy pipeline

1. **Branch and PR.** Work on a branch and open a PR to `main`.
2. **CI** (`.github/workflows/ci.yml`, GitHub Actions) runs on every PR and every push to
   `main`:
   - `ruff check`, `ruff format --check` and `pytest`;
   - a Docker build of the production image, with a `/api/v1/health` smoke test inside it.
3. **Merge** once CI is green. If the API schema changed, regenerate first with
   `scripts/export_openapi.py` and `scripts/export_examples.py`; a test fails if you forget.
4. **Deploy** from your machine, which holds the server key. **First, on the server, turn
   real money off and stop the writers once the runner is between cycles**
   (`live-disarm`, then `docker compose -f docker-compose.backend.yml stop executor runner`):
   the database backup restarts on every write and cannot finish while the executor writes
   its 5 s heartbeat. Exact steps: `docs/SERVER_OPERATIONS.md` §6. Then run
   `scripts/deploy.sh`, which starts all three services again. It
   - backs up the database, runner state and the current source to
     `/opt/sillysportsdash/backups/`, keeping the newest 3 of each kind (`KEEP_BACKUPS`; a
     gzipped database backup is ~1.4 GB; other files there are never touched), and prints the free
     disk space;
   - rsyncs a clean `git archive` of `origin/main` (never `data/`, `secrets/` or `.env`) and
     writes `DEPLOYED_COMMIT`;
   - rebuilds `api runner executor` while the runner is idle between cycles, and installs the
     cron jobs (`deploy/cron-sillysportsdash` → `/etc/cron.d/sillysportsdash`);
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

**Rollback.** Stop `executor runner` as above, then run `scripts/deploy.sh <previous-commit>`
(or a tag, e.g. `v1.0.0`). `DEPLOYED_COMMIT` and the backup names
record each previous version. You can also restore `backups/source-*.tar.gz` by hand and rebuild. Restore the database only if the release changed it: stop all three services, delete
`data/research.db-wal` and `data/research.db-shm` (the store runs in WAL mode; a leftover
WAL would be replayed onto the restored file), decompress the backup into place
(`gunzip -c backups/research-pre-<commit>-<time>.db.gz > data/research.db`; full steps in
`docs/SERVER_OPERATIONS.md` §7), then start them again. Paper-trade, live-order and budget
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
| Deploy stuck on the database backup, CPU ~100% | The executor (or runner) is writing. Abort, kill the `sqlite3 .backup`, delete its partial `backups/research-pre-*.db`, stop `executor runner`, redeploy (`docs/SERVER_OPERATIONS.md` §6, §11). |
| Live toggle refuses to turn on | The message names the closed gate (executor offline, server switch, trade key, control token). `live-status` on the server; `docs/SERVER_OPERATIONS.md` §11. |
| `trade key unreadable: TypeError` | The Kalshi key is Ed25519 (Kalshi's default); this release needs an RSA key. |
| Status filter tests fail after a date passes | Fixtures must use far-future start times, because status is derived from the wall clock. |

## Further reading

`CHANGELOG.md` (releases), `docs/VENUE_VERIFICATION_NOVIG_PROPHETX.md` (paper-only venues), `docs/LIVE_TRADING.md` (real money), `docs/SERVER_OPERATIONS.md`
(server manual), `docs/SAFETY.md`, `docs/PAPER_DEMO_CONTRACT.md` (strategy rules),
`docs/API_CONTRACT.md` (endpoints, units, CLV),
`docs/ARCHITECTURE.md`, `docs/PERSISTENCE_AND_API_SPEC.md`, `docs/REMOTE_DEPLOYMENT.md`, and
`docs/IMPROVEMENT_BACKLOG.md` (ranked next steps). Older cycle reports and prompts under
`docs/` are historical research records, not current instructions.
