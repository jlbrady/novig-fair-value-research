# Safety: paper-only execution, credentials and spending (final review 2026-12-01)

## What cannot happen in this build

| Risk | Guard | Where |
| --- | --- | --- |
| A real Kalshi order (place/amend/cancel) | No code sends any write request; `tests/test_safety.py` fails the build if one appears | `tests/test_safety.py` |
| New code signing an order anyway | `nfr.kalshi.Signer` refuses to sign any method but `GET` (`LiveTradingDisabled`) | `src/nfr/safety.py` |
| The deployed app using the Kalshi account key | Containers get no Kalshi key ID, no key path, no Odds API key; `secrets/` is not mounted. Production reads only *public* Kalshi market data | `docker-compose.backend.yml` |
| Silent regression of the above | System page "Trading safety": execution mode, credentials reachable by each container (presence only, never values), API access | `/api/v1/system/health` |
| Owls overage | Runner budget ≤ 2,160 Owls reads per 6 h window (≈259k/month of the 300k plan); below 9,000 left in the month the runner drops to one read per cycle | `research/board_census.py`, `nfr.budget` |
| The Odds API (paid credits) | Not used by the runner; key blanked in containers | `docker-compose.backend.yml` |
| Disk/CPU incidents growing the bill | Rotation, disk guard, host monitor; the droplet is a fixed-price plan and nothing here can resize it (no DigitalOcean API token exists on this machine or the server) | `docs/OPERATIONS_RUNBOOK.md` §14 |
| An AI assistant "helping" with money | `CLAUDE.md` hard rules in both repos; a Claude Code hook blocks order endpoints, key files and billing commands (`~/.claude/hooks/guard_spend.py`) | see below |

Paper trades are rows in SQLite. `nfr.paper_demo` imports no venue client and makes no
network call to open a position; settlement only *reads* `/markets/{ticker}`.

## Credentials on the server

- `/opt/sillysportsdash/.env`: Owls key (used by the runner), Odds API key (unused), Kalshi key
  ID (unused). `secrets/kalshi-private-key.pem`: the Kalshi RSA key (unused).
- The Kalshi key is a **production** key for `external-api.kalshi.com`, and Kalshi API keys
  can trade. Nothing deployed needs it. **Recommended: revoke it in Kalshi (Account → API
  keys) and delete the two server files.** When the real-money trial starts, issue a new key
  as described in the checklist below.
- `.env` should be mode 600 (`scripts/harden_server.sh`).

## Website and API exposure

The research API (`https://162-243-122-231.sslip.io/api/v1/...`) is public and read-only (GET,
HEAD and OPTIONS only at nginx; no endpoint writes). It exposes paper-trading research, not
credentials. To make it readable only by the website:

1. Generate a token: `openssl rand -hex 32`.
2. Server: append `API_ACCESS_TOKEN=<token>` to `/opt/sillysportsdash/.env`, then
   `cd /opt/sillysportsdash && docker compose -f docker-compose.backend.yml up -d api`.
3. Vercel → Project → Settings → Environment Variables: `RESEARCH_API_TOKEN=<token>`
   (Production), then redeploy.

`/api/v1/health` stays open (it reveals counts and freshness only). Order matters only in
that the site shows "Offline" between steps 2 and 3.

The website itself has no accounts. For one owner, an owner-only gate is enough: set
`SITE_USERNAME` and `SITE_PASSWORD` on Vercel and the site asks for them (HTTP Basic auth over
HTTPS; `proxy.ts`). **Do this before real money**: the pages will then show real positions.

## Before converting to real money (owner checklist)

1. Revoke the current Kalshi key. No subaccount (owner decision, 2026-12-01): the Kalshi
   account is dedicated to this bot and holds only the trial bankroll, so its balance is the
   loss ceiling. Create the new key only when the execution change is ready, with scopes
   `read` + `write::trade` and nothing else (no `write::transfer`, no key or subaccount
   management; Kalshi defaults to full access if scopes are omitted). Confirm with
   `GET /api_keys`, store it on the server only (root-only file), and turn off any automatic
   deposits on the account.
2. Enable the website gate and the API token (above). Run `scripts/harden_server.sh`.
3. Write the execution component as a separate, reviewed change: it must change
   `nfr.safety.EXECUTION_MODE`, `ALLOWED_SIGNED_METHODS` and `tests/test_safety.py` on purpose,
   carry hard per-order and per-day loss limits, and start with a kill switch that defaults to
   off.
4. Decide sizing from evidence: paper closing-line value has so far been about zero or
   negative for the taker strategy (see `docs/IMPROVEMENT_BACKLOG.md`).
