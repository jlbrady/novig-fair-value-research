# Remote deployment

> **v1.0.0:** the server now runs three services (`api`, `runner`, `executor`), and the API
> requires a token and accepts one write (the arm switch). The complete, current manual is
> [`SERVER_OPERATIONS.md`](SERVER_OPERATIONS.md); this page is kept for its original detail.

> **Current procedure:** the root [README](../README.md) is the canonical guide to production
> operations, the CI/deploy pipeline (`scripts/deploy.sh`), backup and rollback. This document
> keeps supporting detail; where the two differ, the README wins.

Verified 2026-11-14.

## Public endpoints

- API: `https://162-243-122-231.sslip.io`
- API docs: `https://162-243-122-231.sslip.io/docs`
- Frontend: `https://sillysportsdash.com/research`

The server is `<deploy-user>@<server-ip>`; use the operator-held key
`<ssh-key>`. The real values of `<server-ip>`, `<deploy-user>` and `<ssh-key>` are kept privately by the owner (`docs/SERVER_OPERATIONS.local.md`, gitignored), not in this public repository. The hostname is a free `sslip.io` DNS name resolving to the
server IP. Let's Encrypt TLS is installed and renews through `certbot.timer`.

## Runtime

Deployment root: `/opt/sillysportsdash`

Compose file: `/opt/sillysportsdash/docker-compose.backend.yml`

Services:

- `api`: FastAPI on `127.0.0.1:8000`, proxied by Nginx (read-only but for the arm switch)
- `runner`: minute-check supervised paper runner, rotating six Owls league reads and reserving
  up to 40 Kalshi REST attempts (including at least three settlement reads) per cycle
- `executor`: real-money executor (v1.0.0); the only container with the Kalshi trade key

All containers use `restart: unless-stopped`. Nginx and Docker are enabled at boot.

```bash
ssh -i <ssh-key> <deploy-user>@<server-ip>
cd /opt/sillysportsdash
docker compose -f docker-compose.backend.yml ps
docker compose -f docker-compose.backend.yml exec -T runner kalshi-research runner-status
curl -fsS http://127.0.0.1:8000/api/v1/health
```

Stop the remote runner:

```bash
docker compose -f docker-compose.backend.yml stop runner
```

Restart:

```bash
docker compose -f docker-compose.backend.yml up -d api runner executor
```

## Persistent data

The durable database and all runtime state are bind-mounted from
`/opt/sillysportsdash/data` into `/data`:

- `research.db`
- `derived/board_census.json`
- `runner/live/{state,budget,heartbeat}.json`
- raw and normalized research history

Container recreation preserved the database checksum, row counts, three completed runner cycles,
and the budget ledger.

The purchased Owls allowance is 300,000 REST requests/month with a 400/minute burst. Six
rotating league reads each minute remain below its monthly average; Kalshi public reads stay
below 12 requests/second aggregate. No paid overage or upgrade is enabled.

Create a consistent backup (stop `executor` and `runner` first, or the online backup
restarts on every write and never finishes; see `SERVER_OPERATIONS.md` §7):

```bash
sqlite3 /opt/sillysportsdash/data/research.db \
  ".backup '/opt/sillysportsdash/backups/research-$(date -u +%Y%m%dT%H%M%SZ).db'"
sha256sum /opt/sillysportsdash/backups/research-*.db
```

## Frontend configuration

Vercel deploys `main` from `github.com/jlbrady/Sports-app-dash`. Because no Vercel CLI token is
available in the integration environment, production uses the server-only fallback URL in
`lib/research/service.ts` when `VERCEL` is present. `RESEARCH_API_BASE_URL` still overrides it if
configured in the Vercel project.

Do not expose an API credential in this URL. The API is read-only but for
`POST /api/v1/live/control`, and Nginx rejects methods other than GET, HEAD and OPTIONS on every
other path. Vercel also needs `RESEARCH_API_TOKEN`, `LIVE_CONTROL_TOKEN` and `SITE_PASSWORD`
(`SERVER_OPERATIONS.md` §3).
