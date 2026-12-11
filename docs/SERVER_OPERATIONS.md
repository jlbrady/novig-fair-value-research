# Server operations guide

Everything needed to run, update and repair the production server by hand. Applies to
**v1.0.0, "Live Trading Release - (Kalshi Supported)"** (2026-12-01). For how real-money trading
works and its safety gates, read [`LIVE_TRADING.md`](LIVE_TRADING.md); for credential rules,
[`SAFETY.md`](SAFETY.md).

Conventions: **[laptop]** = your machine (it holds the SSH key and the git checkouts);
**[server]** = after `ssh` + `cd /opt/sillysportsdash`. Never paste secret values into chat,
tickets or commits; refer to variables by name.

---

## 1. The machine

| | |
| --- | --- |
| Host | DigitalOcean droplet `ubuntu-s-1vcpu-2gb-nyc2`, Ubuntu 24.04 LTS |
| Size | 1 vCPU, 2 GB RAM, 48 GB disk (fixed-price plan; never resize without the owner) |
| IP | `<server-ip>` |
| API hostname | `https://162-243-122-231.sslip.io` (free sslip.io DNS; Let's Encrypt TLS via `certbot.timer`) |
| Website | `https://sillysportsdash.com` (Vercel, repo `jlbrady/Sports-app-dash`) |
| App root | `/opt/sillysportsdash` (an rsync copy of a release, **not** a git checkout) |
| Deployed version | `cat /opt/sillysportsdash/DEPLOYED_COMMIT` |

### Connect

SSH and firewall hardening, with a check before and after each step: [`SERVER_HARDENING.md`](SERVER_HARDENING.md).

The real values of `<server-ip>`, `<deploy-user>` and `<ssh-key>` are kept privately by the owner (`docs/SERVER_OPERATIONS.local.md`, gitignored), not in this public repository. Server commands below are written as root; as a non-root
deploy user, run the ones that touch system files (`/etc`, `systemctl`, `nginx`, `docker`) with
`sudo`.

```bash
# [laptop]
ssh -i <ssh-key> <deploy-user>@<server-ip>
cd /opt/sillysportsdash
```

If the server says `Error opening terminal: xterm-ghostty` (Ghostty terminal), either prefix
commands with `TERM=xterm-256color` (e.g. `TERM=xterm-256color nano .env`), run
`export TERM=xterm-256color` once per login, or install the terminfo permanently from the laptop:

```bash
# [laptop], once
infocmp -x xterm-ghostty | ssh -i <ssh-key> <deploy-user>@<server-ip> -- tic -x -
```

Copy a file to the server (quote paths with spaces):

```bash
# [laptop]
scp -i <ssh-key> "/path/to/local file" <deploy-user>@<server-ip>:/opt/sillysportsdash/<dest>
```

## 2. Layout on the server

```
/opt/sillysportsdash/
  docker-compose.backend.yml   services: api, runner, executor
  .env                         secrets and switches (mode 600; names in section 3)
  secrets/live/kalshi-trade.pem  Kalshi trade key, RSA (dir 700, file 600); executor only
  data/                        bind-mounted into every container at /data
    research.db (+ -wal, -shm) SQLite store, WAL mode (~8 GB, grows ~1 GB/day)
    runner/live/               runner state, budget ledger, heartbeat.json
    derived/                   census reports, paper cursors, provenance rows
    raw/, normalized/          provider archives (rotated + gzipped hourly)
    ops/                       host.json, host_history.jsonl, rotation/disk-guard reports
  backups/                     deploy backups: research-pre-*.db.gz, runner-state-pre-*,
                               source-pre-* (newest 3 of each kept by scripts/deploy.sh)
  DEPLOYED_COMMIT              short commit of the running release
/etc/nginx/sites-enabled/sillysportsdash-api.conf   API reverse proxy (TLS, method rule)
/etc/nginx/conf.d/sillysportsdash-hardening.conf    rate limit, hidden version (harden_server.sh)
/etc/cron.d/sillysportsdash                          rotation, disk guard, host agent, mapping audit
/var/log/sillysportsdash-*.log                       logs of those cron jobs
```

## 3. Configuration

### Server `.env` (`/opt/sillysportsdash/.env`)

Every container reads `.env`, then `docker-compose.backend.yml` blanks what each one must not
have. Values are never printed; to see which names are set:
`sed 's/=.*/=<set>/' .env`.

| Variable | Used by | Purpose |
| --- | --- | --- |
| `OWLS_INSIGHT_API_KEY` | runner | Pinnacle odds via Owls Insight (300k requests/month plan) |
| `ODDS_API_KEY` | nobody (blanked everywhere) | optional paid control source; unused |
| `KALSHI_API_BASE`, `KALSHI_WS_URL` | runner, executor | Kalshi production endpoints |
| `DATA_DIR` | all | overridden to `/data` in compose |
| `API_ACCESS_TOKEN` | api | required header `X-Research-Token` on every API route but `/health`; without it the API answers 503 (compose sets `API_REQUIRE_TOKEN=1`: fail closed) |
| `KALSHI_TRADE_KEY_ID` | **executor only** | Key ID of the Kalshi trade key (RSA, scopes `read` + `write::trade`) |
| `LIVE_CONTROL_TOKEN` | **api only** | shared secret with Vercel; lets the website flip the arm switch (32+ chars) |
| `LIVE_EXECUTION_ENABLED` | **executor only** | server switch: exactly `1` allows sending orders once armed |
| `KALSHI_API_KEY_ID`, `KALSHI_PRIVATE_KEY_PATH` | nobody (blanked everywhere) | legacy research key; should be unset/revoked |
| `NOVIG_KEY_ID` | **executor only** | Novig **read-only** key (`management::read`, minted from the owner's management key, which never goes to the server); GET reads of Novig results for paper settlement. Key file `secrets/live/novig.pem` (`NOVIG_KEY_PATH` set by compose) |
| `PROPHETX_PAPER_PRICES` | executor (optional) | `0` turns the ProphetX paper price reader off; unset = on when `secrets/live/prophetx.json` exists |
| `PROPHETX_API_KEY` | nobody (blanked everywhere) | unused: the ProphetX key is the file `secrets/live/prophetx.json`, read only by the executor's paper price reader |

`KALSHI_TRADE_KEY_PATH` is set by compose to `/run/secrets/live/kalshi-trade.pem` (the
`secrets/live/` mount, read-only, executor only).

**After editing `.env`, recreate the affected containers** (a plain restart does not re-read it):

```bash
# [server]
TERM=xterm-256color nano .env
docker compose -f docker-compose.backend.yml up -d --force-recreate executor   # and/or api, runner
```

### Vercel (Project → Settings → Environment Variables, Production)

| Variable | Purpose |
| --- | --- |
| `SITE_PASSWORD` (+ optional `SITE_USERNAME`, default `owner`) | site-wide HTTP Basic login; also the password the Paper/Live switch asks for |
| `RESEARCH_API_TOKEN` | must equal the server's `API_ACCESS_TOKEN` |
| `LIVE_CONTROL_TOKEN` | must equal the server's `LIVE_CONTROL_TOKEN` |
| `RESEARCH_API_BASE_URL` | optional; defaults to `https://162-243-122-231.sslip.io` |

Environment changes take effect only after a redeploy: Deployments → latest Production →
**Redeploy**.

## 4. The three containers

| Service | Runs | Holds | Writes to the DB |
| --- | --- | --- | --- |
| `api` | FastAPI on `127.0.0.1:8000` (nginx in front) | `API_ACCESS_TOKEN`, `LIVE_CONTROL_TOKEN` | only the arm switch (`POST /api/v1/live/control`) |
| `runner` | `kalshi-research runner-start --supervise --interval 60`: scan, paper trades, paper settlement | Owls key only | every cycle |
| `executor` | `kalshi-research live-executor --interval 5`: mirrors paper signals to Kalshi when armed | Kalshi trade key, server switch | heartbeat every 5 s; orders |

All use `restart: unless-stopped`; Docker and nginx start at boot.

## 5. Everyday commands

```bash
# [server] state
docker compose -f docker-compose.backend.yml ps
cat DEPLOYED_COMMIT
docker compose -f docker-compose.backend.yml logs --tail 50 runner      # or api, executor
docker compose -f docker-compose.backend.yml logs -f executor           # follow (Ctrl+C)
df -h / ; cat /proc/loadavg ; free -h

# runner
docker compose -f docker-compose.backend.yml exec -T runner kalshi-research runner-status

# API (it requires the access token; this reads it from .env without printing it)
TOKEN=$(sed -n 's/^API_ACCESS_TOKEN=//p' .env)
curl -fsS http://127.0.0.1:8000/api/v1/health                          # open, no token
curl -fsS -H "x-research-token: $TOKEN" http://127.0.0.1:8000/api/v1/monitoring | head -c 600
curl -fsS -H "x-research-token: $TOKEN" http://127.0.0.1:8000/api/v1/live/status | python3 -m json.tool | head -60
unset TOKEN
```

### Real-money trading

```bash
# [server] switch state, executor heartbeat, today's P&L, open positions
docker compose -f docker-compose.backend.yml exec executor kalshi-research live-status

# KILL SWITCH: turn real money OFF now (always allowed, audited)
docker compose -f docker-compose.backend.yml exec executor kalshi-research live-disarm --reason "manual stop"
```

Turning real money **ON** is done only from the website (header **Paper | Live** → site
password → confirm). Turning it **OFF**: click **Paper** (no password), or the command above.

Stronger stops, in increasing order:

1. `live-disarm` (or Paper in the header): no new orders; open positions settle normally.
2. Remove `LIVE_EXECUTION_ENABLED=1` from `.env`, then
   `docker compose -f docker-compose.backend.yml up -d --force-recreate executor`: orders are
   impossible even if armed.
3. `docker compose -f docker-compose.backend.yml stop executor`: nothing runs (no settlement
   bookkeeping either, until restarted).
4. Revoke the key in Kalshi (Account → API keys): nothing can trade from anywhere.

Healthy `live-status` when ready: `"trade_key_loaded": true`, `"server_switch": true`,
`"last_error": null`, `"status": "disarmed"` (or `"armed"`), heartbeat age < 10 s.

## 6. Deploying

### Backend: full deploy (normal)

The database backup in `scripts/deploy.sh` is SQLite's online backup, which restarts from the
beginning whenever another connection writes. **The executor writes a heartbeat every 5 s, so
the backup never finishes while it runs** (2026-12-01: 52 minutes, 100% CPU, aborted). Since
2026-12-03 `deploy.sh` handles this itself: it turns real money off, waits for the runner to be
idle between cycles, and stops `executor runner` before the backup. No manual step on the server.

```bash
# [laptop] deploy origin/main: records the deploy, disarms real money, stops executor+runner,
#   backs up DB/state/source, rsyncs, rebuilds, starts all three, waits for two clean cycles
cd ~/projects/novig-fair-value-research && git fetch && scripts/deploy.sh
```

Re-arm from the website afterwards if real money was on. Expect the DB backup to take ~5–10 min
(9.4 GB → ~1.7 GB gzipped; free disk dips by the database's size until gzip finishes) and the
first closing-line report after an API restart to take ~10 min (the API answers 503 on that one
report meanwhile).

While it runs, `data/ops/deploy.json` says `"state": "running"` and the System page shows a
**Deploy** check ("Deploying <commit>"). Checks a deploy affects on purpose (containers, system
processes, CPU, runner, cycle time, stored observations, providers, Owls feed) read "Paused for
deploy" instead of warning, until 3 min after it ends, and the disk forecast skips samples taken
during deploys. If a step fails, `deploy.sh` starts the runner and executor again on the images
they had (real money stays off) and records the deploy as failed (the Deploy check warns for
24 h). A "running" marker older than 45 min means `deploy.sh` died without recording its end
(e.g. a dropped SSH session): check the containers and run `VERIFY_ONLY=1 scripts/deploy.sh`.
Each finished or failed deploy is appended to `data/ops/deploys.jsonl` (newest 100).

Options: `SERVICES="api executor" scripts/deploy.sh` (subset), `scripts/deploy.sh <commit>`
(specific commit or rollback), `VERIFY_ONLY=1 scripts/deploy.sh` (health checks only).

### Backend: code-only deploy (no database backup)

Updates the API and/or runner **without turning real money off** (owner request 2026-12-05):
nothing is disarmed or stopped, and there is no database backup.

```bash
# [laptop] runner only; SERVICES="api runner" for both, SERVICES=api for the API
cd ~/projects/novig-fair-value-research && git fetch && CODE_ONLY=1 SERVICES=runner scripts/deploy.sh
```

It backs up the current source (`backups/source-pre-*`), rsyncs the release, builds the new
images while the old containers keep running, restarts the API at once and the runner only
while it is idle between cycles, then runs the usual checks (API healthy, two clean cycles).
The executor keeps running untouched throughout. `data/ops/deploy.json` records
`"mode": "code-only"`.

It refuses, before touching the server:

- the executor: an executor change always goes through the full deploy, so real money is
  turned off and you re-arm;
- any release whose database definition (`src/nfr/persistence/models.py` or `db.py`) differs
  from the deployed commit: the schema is migrated when a service starts, so that needs the full
  deploy's backup;
- a deployed commit this checkout does not know (`git fetch` first).

If a step fails nothing is started or stopped; the deploy is recorded as failed and the
containers keep whatever image they had at that moment (check with `VERIFY_ONLY=1`).

### Website

Merging to `main` of `jlbrady/Sports-app-dash` deploys automatically on Vercel. Environment
variable changes need a manual Redeploy (section 3).

### Rollback

`scripts/deploy.sh <previous-commit>` ([laptop]; it stops executor+runner itself). Previous
versions are in `DEPLOYED_COMMIT` history, the backup names, and the git tags (`v1.0.0`, ...).

## 7. Backups and restore

`scripts/deploy.sh` keeps the newest 3 of each: `backups/research-pre-<commit>-<time>.db.gz`,
`runner-state-pre-*.tar.gz`, `source-pre-*.tar.gz`. Deleting anything else in `backups/` needs
the owner's OK. A manual consistent backup (stop the writers first, as in section 6):

```bash
# [server]
docker compose -f docker-compose.backend.yml stop executor runner
sqlite3 data/research.db ".backup backups/research-manual-$(date -u +%Y%m%dT%H%M%SZ).db"
nice -n 19 gzip -4 backups/research-manual-*.db
docker compose -f docker-compose.backend.yml up -d runner executor
```

Restore the database (only if a release damaged it; live and paper records are append-only, so
never restore over newer live records without a backup of the current file):

```bash
# [server]
docker compose -f docker-compose.backend.yml stop executor runner api
cp data/research.db backups/research-before-restore-$(date -u +%Y%m%dT%H%M%SZ).db
rm -f data/research.db-wal data/research.db-shm
gunzip -c backups/research-pre-<commit>-<time>.db.gz > data/research.db
docker compose -f docker-compose.backend.yml up -d api runner executor
```

## 8. Rotating credentials

**Kalshi trade key** (Kalshi now creates **Ed25519** keys by default; this release signs with
**RSA only**, so choose RSA when creating the key):

1. Kalshi → Account → API keys → create a key, type **RSA**, scopes **read** + **write::trade**
   only. Save the Key ID; download the private key (shown once).
2. Upload and lock down:
   ```bash
   # [laptop]
   scp -i <ssh-key> "$HOME/Downloads/<key file>" \
     <deploy-user>@<server-ip>:/opt/sillysportsdash/secrets/live/kalshi-trade.pem
   # [server]
   chmod 700 secrets/live && chmod 600 secrets/live/kalshi-trade.pem
   TERM=xterm-256color nano .env        # KALSHI_TRADE_KEY_ID=<new id>
   docker compose -f docker-compose.backend.yml up -d --force-recreate executor
   ```
3. After ~1 minute `live-status` shows `"trade_key_loaded": true` and `"last_error": null`
   (the executor makes a signed read every minute; a 401/403 means ID and file do not match;
   `trade key unreadable: TypeError` means the key is not RSA).
4. Revoke the old key in Kalshi; delete the local download.

**Live control token**: `openssl rand -hex 32` → set `LIVE_CONTROL_TOKEN` in the server `.env`
(then recreate `api`) and the same value on Vercel (then Redeploy).

**API access token**: same pattern with `API_ACCESS_TOKEN` (server, recreate `api`) and
`RESEARCH_API_TOKEN` (Vercel, Redeploy). The website shows "Offline" between the two steps.

**Site password**: change `SITE_PASSWORD` on Vercel, Redeploy.

## 8b. Paper-only venues (Novig) and the best-venue strategy

Off by default. To enable after deploying a release that contains them:

1. Novig key (optional; public reads cover pre-trade data): put the private key at
   `secrets/live/novig.pem` (`chmod 600`), add `NOVIG_KEY_ID=<id>` to `.env`, then
   `docker compose -f docker-compose.backend.yml up -d --force-recreate executor`.
2. Runner flags: edit the runner `command` in `docker-compose.backend.yml` to
   `runner-start --supervise --interval 60 --venues novig --worker "python -m
   research.board_census --polls 1 --owls-limit 6 --rest-limit 40 --max-minutes 5 --paper
   --venues novig --novig-limit 20 --best"`, then recreate the runner (Owls load unchanged).
3. Novig opens paper positions only after `config/venue_fees.yaml` marks its fee schedule
   verified and lists the leagues whose settlement rules are confirmed (both done 2026-12-02).
4. ProphetX (on since 2026-12-02): the worker has `--venues novig,prophetx` (not
   `runner-start`: the runner makes no ProphetX request). The executor writes
   `derived/prophetx_snapshot.json` from `secrets/live/prophetx.json`; without a fresh snapshot
   the census records `snapshot missing or stale` and opens nothing on ProphetX.

Load: up to 20 Novig public reads per cycle, 0.5 s apart (7,200 per 6 h budget line; events
and market listings only, no book reads); ProphetX: the executor's ~12 GETs every 30 s at
1.1 s spacing (none from the runner). Raw Novig captures rotate hourly, plus
`derived/venue_census_rows.jsonl` and `derived/prophetx_snapshot.json` (replaced in place).

## 9. nginx

The API site config allows only `GET`, `HEAD` and `OPTIONS`, except `POST` on
`/api/v1/live/control` (the arm switch, checked again by the API's tokens). Reference copy:
`deploy/nginx-sillysportsdash.conf`; the live file also carries the hardening lines added by
`scripts/harden_server.sh` (rate limit, `X-Robots-Tag`, `nosniff`), so **edit the live file in
place; do not overwrite it with the repo copy.** The pre-live backup is
`~/nginx-sillysportsdash-api.conf.pre-live.20261201T171625Z` (the admin user's home on the server).

```bash
# [server]
cp /etc/nginx/sites-enabled/sillysportsdash-api.conf ~/nginx-sillysportsdash-api.conf.$(date -u +%Y%m%dT%H%M%SZ)
TERM=xterm-256color nano /etc/nginx/sites-enabled/sillysportsdash-api.conf
nginx -t && systemctl reload nginx          # never reload if -t fails; restore the backup instead
# expected from outside: POST elsewhere -> 405; POST /api/v1/live/control without tokens -> 401
curl -s -o /dev/null -w "%{http_code}\n" -X POST https://162-243-122-231.sslip.io/api/v1/trades
```

## 10. Disk, CPU and cron jobs

| Job (`/etc/cron.d/sillysportsdash`) | When | Log |
| --- | --- | --- |
| `scripts/rotate_raw.sh`: rotate + gzip JSONL over 100 MB | hourly :17 | `/var/log/sillysportsdash-rotate.log` |
| `scripts/disk_guard.sh`: stop the runner below 3 GB free, resume above 6 GB | every 5 min | `/var/log/sillysportsdash-disk-guard.log` |
| `scripts/host_agent.py`: host snapshot for the System page | every minute | `/var/log/sillysportsdash-host-agent.log` |
| `research.mapping_audit`: independent mapping audit | daily 06:30 UTC | `/var/log/sillysportsdash-mapping-audit.log` |

Normal load: ~15% CPU steady; each API restart costs ~10 min of closing-line report rebuild.
The DB grows ~1 GB/day: retention or a bigger disk is an open owner decision. The System page
(`/system`) shows all of this with thresholds.

## 11. Troubleshooting

| Symptom | Check / fix |
| --- | --- |
| CPU pinned near 100% | `top -bn1 | head -15`. A `sqlite3 .backup` running during a deploy with the executor up never finishes: stop the deploy, `pkill -f "sqlite3 data/research.db .backup"`, delete its partial `backups/research-pre-*.db` (not `.db.gz`), then redeploy as in section 6. Also see rsyslogd/journald (disk full, 2026-11-19). |
| Owls allowance warning on the System page | The **6-hour window** (2,220 reads) is judged by pace: a high percentage near the reset is normal and stays green. Yellow means it is on course to run out more than 5 min before the reset (or just did, briefly); red means it ran out with more than 5 min to go and scanning is waiting. Check the monthly figure (`owls_monthly_remaining`) too: below 9,000 left in the month the runner throttles itself. |
| Website "Offline" / 401 from the API | `RESEARCH_API_TOKEN` (Vercel) must equal `API_ACCESS_TOKEN` (server); Redeploy after changing. |
| Live toggle says `LIVE_CONTROL_TOKEN is not set on the website` | Add it on Vercel and Redeploy. |
| Live toggle: `cannot turn on real money: ...` | The message names the closed gate: executor offline, `LIVE_EXECUTION_ENABLED` missing, or trade key not loaded. Fix, then `live-status`. |
| `trade key unreadable: TypeError` | The key is not RSA (Kalshi's default is Ed25519). Create an RSA key (section 8). |
| `trade key not configured` | `KALSHI_TRADE_KEY_ID` missing in `.env` or `secrets/live/kalshi-trade.pem` missing; recreate the executor after fixing. |
| Real money switched itself off | Website `/live` → Control log ("Automatic stop") and the order's error say why. Check the Kalshi account before re-arming. |
| `Error opening terminal: xterm-ghostty` | Section 1. |
| `chmod: cannot access 'secrets/live'` | You are not in `/opt/sillysportsdash`; `cd` there first. |
| Runner `waiting_budget` | The 6 h request window is exhausted; it resumes at `next_eligible_scan_at`. |
| 502s on the website for ~10 s | Expected while a deploy recreates the API. |
