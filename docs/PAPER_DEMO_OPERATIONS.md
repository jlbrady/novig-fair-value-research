# Paper demo operations

> **Current procedure:** the root [README](../README.md) is the canonical guide to production
> operations, the CI/deploy pipeline (`scripts/deploy.sh`), backup and rollback. This document
> keeps supporting detail; where the two differ, the README wins.

This runbook starts the live, persistent paper strategy. It does not submit venue orders.
The product and API terms are frozen in [PAPER_DEMO_CONTRACT.md](PAPER_DEMO_CONTRACT.md).

## Preconditions

- `.env` contains the existing Owls provider access and Kalshi public/read configuration.
- `DATABASE_URL` points at a durable volume-backed database. The default SQLite path is
  `data/research.db`; it must not be a container's disposable filesystem.
- The API service uses the same `DATABASE_URL`.
- Provider quota is still governed by the runner's persistent budget.

```bash
cp .env.example .env  # first run only
.venv/bin/python scripts/init_db.py
```

`init_db.py` applies the additive paper-trade provenance migration safely and is idempotent.

## Sport rotation

The default paper cycle considers these provider-backed profiles in priority order:

```text
NHL, NBA, NCAAB, NFL, MLB, NCAAF, EPL, UCL, ATP, WTA
```

Hockey and both professional and college basketball lead the allocation. Each minute checks
for work and scans six league boards; leagues with a known event inside six hours go first,
then the rest rotate from a durable cursor. This keeps a 31-day raw upper bound at 267,840
Owls requests, below the purchased 300,000/month allowance. A cycle reserves at most 40
Kalshi REST attempts, including at least three settlement reads, and paces discovery at about
one request/second, below the provider's 12 requests/second aggregate ceiling. Empty offseason
boards count as zero coverage, not as an outage.

The modelled provider markets are two-way full-game `h2h`, `spreads` and `totals` where the
profile exposes them. Half-point lines only are admitted, so normal push/split payouts are out
of scope. Soccer is restricted to half-point regulation totals; soccer three-way winners and
unsupported player props/futures remain excluded.

NHL preserves overtime and shootout semantics; NBA, NCAAB, NCAAF and NFL include overtime; MLB
includes extra innings; soccer totals are regulation-only; tennis is match-winner. Automated
settlement labels pending, resolved or unresolved per position and only records a win/loss
from a finalized public Kalshi `yes`/`no` result. Exceptional scalar, void, abandoned or
ambiguous settlement stays unresolved and is never converted into P&L.

## One bounded cycle

Run one scan first. This spends provider quota, persists observations/opportunities, applies
`ssd-paper-ev` (2.3.0), and polls started open positions for authoritative settlement:

```bash
.venv/bin/python -m research.board_census \
  --polls 1 \
  --owls-limit 10 \
  --rest-limit 8 \
  --paper
```

Inspect the result:

```bash
curl -s 'http://127.0.0.1:8000/api/v1/trades?environment=live&limit=20'
curl -s 'http://127.0.0.1:8000/api/v1/performance/summary?environment=live'
curl -s 'http://127.0.0.1:8000/api/v1/monitoring'
```

`data/derived/board_census.json` includes `coverage_by_league` with events, observations, fresh
eligible markets, positive net-EV candidates, paper entries/duplicates, rejection reasons,
venue series and gaps for every requested league.

## Persistent runner

For restart-persistent local operation, the repo provides
`docker-compose.paper-demo.yml`. It runs the read API and supervised runner as separate
containers, plus the SillySportsDash website, with `restart: unless-stopped`. The API and runner
share the host's existing `data/` directory.

```bash
docker compose -f docker-compose.paper-demo.yml up -d --build
```

Check health:

```bash
curl -s http://127.0.0.1:8000/api/v1/health
curl -s http://127.0.0.1:8000/api/v1/monitoring
docker compose -f docker-compose.paper-demo.yml ps
```

Open `http://127.0.0.1:3000/research` for the persistent live demo.

Stop only the runner without restarting it:

```bash
docker compose -f docker-compose.paper-demo.yml stop runner
```

Stop the complete demo while retaining the durable `./data` directory:

```bash
docker compose -f docker-compose.paper-demo.yml down
```

The containers restart automatically after process failure or host reboot unless explicitly
stopped. `./data` is the durable store and artifact location. The scheduler checks every 60
seconds; each cycle reserves six Owls and up to 40 Kalshi REST attempts, with at least three
kept for settlement. Deferred leagues and series rotate into later cycles. A deliberate limit
change migrates the existing budget ledger without resetting its current spend. For a public
deployment, bind the API behind a private reverse proxy or managed container platform and set
the frontend's server-only `RESEARCH_API_BASE_URL` to that host.

The runner remains an ordinary restartable application. A terminal launched for an agent session
is not itself a deployment.

## Settlement behavior

- Only a Kalshi market record with `status=finalized`, `result=yes|no` and `settlement_ts`
  produces a win or loss.
- Active markets remain `settlement_status=pending`.
- A closed/finalized market without complete yes/no result evidence is marked `unresolved`
  after 48 hours; no P&L is invented.
- Transient settlement read failures leave the position pending for a later bounded retry.

## Restart and duplicate checks

Repeated scans are idempotent. Automated trade identity is
`venue_ticker + canonical selection + strategy version`; the database has a partial unique
index on that stable key as well as the service-level lookup. Process restarts therefore cannot
open the same strategy position twice.

## Troubleshooting

| Symptom | Meaning |
| --- | --- |
| `opened=0`, `rejected>0` | No row cleared the explicit paper gates; this is a valid quiet outcome. |
| `duplicates>0`, `opened=0` | Retry/poll saw an existing paper key; the position did not duplicate. |
| Runner `budget_exhausted` | Provider attempts for the current window are spent. Wait for the next window or lower cadence. |
| Position `unresolved` | Venue result evidence is not complete enough to calculate P&L. |
| Kalshi read HTTP error | The market is still pending; the runner retains the position and retries later. |
