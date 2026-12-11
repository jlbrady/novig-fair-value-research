# Safety: execution, credentials and spending (final review 2026-12-01; live gates added)

> **Update 2026-12-01 (owner's conversion change):** real-money execution now exists, gated
> behind a build allow-list (one signable order route), an executor-only trade key, a server
> switch, an owner arm switch (default OFF, site password) and hard limits. See
> [`LIVE_TRADING.md`](LIVE_TRADING.md). Rows marked *(updated)* below describe that design.

## What cannot happen in this build

| Risk | Guard | Where |
| --- | --- | --- |
| An unapproved Kalshi order *(updated)* | Exactly one write call site (`nfr.live.venue`, create order, immediate-or-cancel); `tests/test_safety.py` fails the build on any other | `tests/test_safety.py` |
| New code signing another write *(updated)* | `nfr.kalshi.Signer` signs `GET` plus only `POST /portfolio/events/orders`; no cancel, amend, transfer or key route | `src/nfr/safety.py` |
| The wrong process holding a trade key *(updated)* | API and runner get no venue key; only the `executor` gets the new trade key (its own mount); the old full-access key is blanked everywhere | `docker-compose.backend.yml` |
| Silent regression of the above | System page "Trading safety": execution mode, credentials reachable by each container (presence only, never values), API access | `/api/v1/system/health` |
| Owls overage | Runner budget ≤ 2,220 Owls reads per 6 h window (≤275k in a 31-day month of the 300k plan; 2,160 until 2026-12-07); below 9,000 left in the month the runner drops to one read per cycle | `research/board_census.py`, `nfr.budget` |
| The Odds API (paid credits) | Not used by the runner; key blanked in containers | `docker-compose.backend.yml` |
| Disk/CPU incidents growing the bill | Rotation, disk guard, host monitor; the droplet is a fixed-price plan and nothing here can resize it (no DigitalOcean API token exists on this machine or the server) | `docs/OPERATIONS_RUNBOOK.md` §14 |
| An AI assistant "helping" with money | `CLAUDE.md` hard rules in both repos; a Claude Code hook blocks order endpoints, key files and billing commands (`~/.claude/hooks/guard_spend.py`) | see below |

Paper trades are rows in SQLite. `nfr.paper_demo` imports no venue client and makes no
network call to open a position; settlement only *reads* `/markets/{ticker}`.

## Paper-only venues: Novig and ProphetX (2026-12-01)

Novig and ProphetX are **paper only**. `EXECUTION_MODE` and the signer allow-list are unchanged
(only Kalshi's one create-order route can be signed). Added guards:

* `tests/test_safety.py` fails the build if any code references a Novig order, key, account,
  echo, NBX `emm/*` or RFQ route, any ProphetX `/mm/` order, cancel, close-position, auth or
  WebSocket-registration route, or sends a WebSocket `place` / `cancel` / `cancel_all` verb or
  subscribes to ProphetX's private order channel.
* `nfr.venues.novig.NovigSigner` calls `nfr.safety.assert_read_only` before signing (GET only,
  no query string); tested like the Kalshi signer.
* Credentials: Novig pre-trade data is public (no key). The owner chose (2026-12-01) to give a
  Novig key to the **executor only**, the Kalshi pattern (`NOVIG_KEY_ID` in `.env`, the key in
  `secrets/live/novig.pem`), used solely for signed GET reads of finalized results. The API
  and runner blank `NOVIG_KEY_ID`, `NOVIG_KEY_PATH` and `PROPHETX_API_KEY`; ProphetX has no key
  anywhere. `credential_exposure`, the host agent and the System "Trading safety" check report
  them (allowed only in the executor).
* The best-venue strategy is never mirrored by the live executor (test-pinned).
* One Novig subaccount read (owner request 2026-12-03): `GET
  /v3/account/subaccounts/{NOVIG_TRADE_KEY_ID}/balance` for the Live page, the only subaccount
  route either Novig signer accepts (`nfr.safety.assert_novig_read`; GET only, a UUID key ID,
  no encoded paths). No subaccount create, label, key, fund or transfer route can be signed.

## Credentials on the server

- `/opt/sillysportsdash/.env`: Owls key (used by the runner), Odds API key (unused), Kalshi key
  ID (unused). `secrets/kalshi-private-key.pem`: the Kalshi RSA key (unused).
- The Kalshi key is a **production** key for `external-api.kalshi.com`, and Kalshi API keys
  can trade. Nothing deployed needs it. **Recommended: revoke it in Kalshi (Account → API
  keys) and delete the two server files.** When the real-money trial starts, issue a new key
  as described in the checklist below.
- `.env` should be mode 600 (`scripts/harden_server.sh`).

## Website and API exposure

Since v1.0.0 the API requires `X-Research-Token` (`API_ACCESS_TOKEN`) on every route but
`/health`, and has one write route, the token-protected arm switch `POST /api/v1/live/control`
(nginx allows POST on that path only). Since 2026-12-11 it fails closed in production: the
compose file sets `API_REQUIRE_TOKEN=1`, so an API started without `API_ACCESS_TOKEN` answers
503 on everything but `/health` instead of serving data (`tests/test_safety.py` walks every
route). The API has no WebSocket route (the token middleware would not see one). The paragraph
below is the pre-release description.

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

## Before converting to real money (owner checklist, completed 2026-12-01)

Superseded by the activation checklist in [`LIVE_TRADING.md`](LIVE_TRADING.md), which v1.0.0
followed; kept as the record of the conditions the conversion had to meet. Item 3 is
`nfr.live` (PR #50); the trade key is RSA, `read` + `write::trade` only, in `secrets/live/`
and the executor container only.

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
