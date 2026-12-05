# Real-money trading (gated live execution)

Added 2026-12-01 at the owner's request, as the owner's reviewed conversion change. Paper
trading is unchanged and keeps running at all times; real money is a mirror of it that the
owner switches on and off from the website.

**Release v1.0.0, "Live Trading Release - (Kalshi Supported)"** (2026-12-01, `CHANGELOG.md`).
State at release: every server-side gate is open (executor online, server switch on, RSA trade
key loaded and accepted by Kalshi, control token set, site password gate on); the arm switch
is **OFF** until the owner turns it on from the website. Server procedures (SSH, `.env`,
deploys, key rotation, nginx, backups): [`SERVER_OPERATIONS.md`](SERVER_OPERATIONS.md).

## Decisions (owner, 2026-12-01)

| Setting | Value | Where |
| --- | --- | --- |
| Bet size | **$10** of contract cost per order (owner, 2026-12-04; a $1 trial ran 2026-12-01 → 12-04). Fees on top; paper is also $10 | `nfr.live.limits.LIVE_STAKE` |
| Daily loss limit | $100 of net realized loss per UTC day | `LIVE_MAX_DAILY_LOSS` |
| Open positions | 50 | `LIVE_MAX_OPEN_POSITIONS` |
| Real-money switch | OFF by default; the owner turns it on (site password) | `nfr.live.control` |

**Fees at the live size.** Kalshi rounds each order's debit up to the cent. During the $1 trial
this made a live order pay more fee per contract than the paper strategy's $10 (one contract
at 50¢: 2¢ instead of 1.75¢); at $10 live and paper sizes match again. The executor re-prices each signal's expected profit with the fee at the live size
(rate implied from the paper trade's own fee, which only overstates it) and skips signals that
are no longer positive. Expect the live record to take fewer trades than paper.

Also enforced: one position per game (as paper); **one order in flight** (after an order
fills, nothing else is sent until its fills and the venue position are confirmed, and fills
not confirmed within 120 s disarm); venue balance must cover the order; signals older than
30 s (or scans older than 120 s) are never executed late.

**What the daily limit means.** Before each order the executor adds this order's whole cost
(it could lose all of it) to the loss already realized today; if that passes $100 the order is
not sent. A winning day nets against losing trades the same day. Positions already open keep
running after the cap is hit and can settle as further losses; the most those can lose together
is the open-position cap times the stake (50 × $1 plus fees at the trial size). The trial bankroll in the
dedicated Kalshi account is the absolute ceiling.

## How it works

```
runner (every 60 s)          executor (every 5 s)                    Kalshi
paper strategy  ── writes ─▶ demo_trades ─▶ gates + limits ─▶ POST /portfolio/events/orders
(unchanged)                                  │                (IOC limit, one per signal)
                                             └─▶ live_orders ◀── fills / positions / results
website ── password ──▶ /api/live/control ─▶ API POST /api/v1/live/control ─▶ live_state
```

* The paper strategy (`ssd-paper-ev`) remains the only decision-maker. The executor mirrors a
  paper trade within 30 s of it being written, and only trades written after the switch was
  turned on (arming never replays old signals).
* Each order is an **immediate-or-cancel limit at the paper strategy's observed ask**: it fills
  at that price or better, or not at all. Nothing ever rests on the book, so there is nothing
  to cancel. Kalshi's V2 order model prices the YES leg: buying NO is sent as selling YES at
  `1 - price`.
* A `live_orders` row is committed before an order is sent, keyed by the paper trade, so a
  crash or retry can never send the same signal twice. Every skipped signal is recorded with
  its reason, so live and paper can be compared line by line.
* Fills are reconciled from `GET /portfolio/fills` (exact cost and fees) and the position's
  sign from `GET /portfolio/positions`; settlement reads the market result, like paper.

Multi-venue trading (Kalshi + Novig + ProphetX, best +EV venue) is built but not live: see
`docs/LIVE_MULTI_VENUE.md`.

## Gates (all must be open for an order)

1. **Build**: `nfr.kalshi.Signer` signs `GET` plus exactly `POST /trade-api/v2/portfolio/events/orders`.
   No cancel, amend, transfer, withdrawal, key or subaccount route can be signed.
   `tests/test_safety.py` fails the build if a second write call site or route appears.
2. **Credentials**: only the `executor` container gets the trade key (`KALSHI_TRADE_KEY_ID` +
   `secrets/live/kalshi-trade.pem`). API and runner get none. The old full-access key
   (`KALSHI_API_KEY_ID`) is blanked in every container and is never read by the executor.
3. **Server switch**: `LIVE_EXECUTION_ENABLED=1` in the server `.env` (never in the repo).
4. **Arm switch**: OFF by default. Turning it ON needs the site password on the website, the
   website↔API control token, and an executor that reports the server switch on and the key
   loaded. Turning it OFF needs nothing but a click (or `kalshi-research live-disarm` on the
   server).
5. **Limits** above, checked against the database immediately before each order.
6. **Book check** (live-mirror-1.1.0, 2026-12-02): the executor re-reads the market's public
   order book (one GET, in parallel with the shard read) and sends only if the contract is still
   offered at or below the paper price. Otherwise the signal is recorded as `skipped` with
   "price moved: best NO ask is 0.51 now, above the paper price 0.49; not chased" (or "could
   not re-read the order book", fail closed). The order stays an IOC limit at the paper price.

### Latency (2026-12-02)

The first order to reach Kalshi's book (SACPHX-222, 16:06Z) missed: its lone 0.51 YES bid was
pulled in the ~6.4 s between scoring and sending (≈4 s runner store before the paper step,
≈2.4 s executor poll). Now: the runner stores and decides the few paper candidates
(`fair_valid` and expected profit > 0) before the bulk store
(`research.board_census._fast_paper_step`), then touches `data/runner/live/new_paper_signal`;
the executor checks that flag every 0.25 s (`nfr.live.wakeup`) instead of sleeping 5 s.
2026-12-05: the six Owls reads run concurrently, Kalshi series listings run in parallel, paced
against Kalshi's read bucket (600 tokens, 200/s refill; a listing costs ~60 tokens, learned from
`x-ratelimit-cost` / raised after a 429; `data/derived/kalshi_listing_cost.json`): a burst of ~10,
then one every ~0.3 s (they were 16 pages 1.1 s apart, ~18 s), and the runner pre-starts
the next worker so its imports are done before the cycle (`runner-start --prewarm-worker`).
`board_census.json` `phase_seconds` records when each step of each poll finished. Still
upstream: Pinnacle data arrives 15–25 s old, and Kalshi says REST market data can lag the
exchange by several seconds (its websocket feed would need a signer allow-list change).

### Automatic disarm

The executor turns real money OFF itself, and waits for the owner, when:

* an order was sent but not confirmed (timeout, 5xx, 409): recorded as `unknown`, never resent;
* Kalshi refuses the key (401/403);
* three order submissions fail in a row;
* a fill exceeds the requested count, or costs more than the order's cap;
* the venue position points the wrong way (or is flat) after a fill;
* a fill's details are not confirmed by the fills endpoint within 120 s.

Every arm, disarm and automatic disarm is in `live_control_events` and on the website.

## Owner activation checklist

Completed for v1.0.0 on 2026-12-01 (steps 1–6); step 7 is the owner's switch. Repeat the
relevant steps after a server rebuild or a key rotation. Nothing here may be done by an AI
assistant except deploying and the nginx edit with the owner's go-ahead (the key and the money
are yours). Exact commands: [`SERVER_OPERATIONS.md`](SERVER_OPERATIONS.md).

1. **Review and merge** the backend and website pull requests; deploy (`scripts/deploy.sh`
   also builds the `executor`; it runs idle with no key). Stop `executor runner` before a
   deploy, or its database backup never finishes (`SERVER_OPERATIONS.md` §6).
2. **nginx**: allow POST only on `/api/v1/live/control` in the live site config, keeping the
   server's hardening lines (edit in place; do not overwrite with
   `deploy/nginx-sillysportsdash.conf`), `nginx -t && systemctl reload nginx`.
3. **Kalshi**: revoke the old full-access key. Create a new key of type **RSA** (Kalshi's
   default is Ed25519, which this release cannot sign with) with scopes `read` +
   `write::trade` only. Put the private key at
   `/opt/sillysportsdash/secrets/live/kalshi-trade.pem` (`chmod 600`, directory `700`) and add
   `KALSHI_TRADE_KEY_ID=<id>` to the server `.env`. Delete the old key's ID and PEM from the
   server. Turn off auto-deposits; fund only the trial bankroll (at $1 per order and 50 open,
   about $50 plus fees can be at risk at once).
4. **Control token**: `openssl rand -hex 32`; add `LIVE_CONTROL_TOKEN=<token>` to the server
   `.env` and the same value as `LIVE_CONTROL_TOKEN` on Vercel (Production).
5. **Website gate**: set `SITE_PASSWORD` (and optionally `SITE_USERNAME`) on Vercel. The arm
   switch refuses to turn on without it. Also set `API_ACCESS_TOKEN`/`RESEARCH_API_TOKEN`.
6. **Server switch**: add `LIVE_EXECUTION_ENABLED=1` to the server `.env`, then
   `docker compose -f docker-compose.backend.yml up -d --force-recreate executor api`
   (`.env` changes need a recreate, not a restart).
7. Open the website's **Live** page: every gate but "Real money switched on" should be green.
   Toggle **Live** in the header, enter the site password, confirm. Watch the first order on the
   Live page and in the Kalshi app.

To stop: click **Paper** in the header (no password), or on the server
`docker compose -f docker-compose.backend.yml exec executor kalshi-research live-disarm`. To
make sending impossible regardless of the switch, remove `LIVE_EXECUTION_ENABLED` and recreate
the executor, or revoke the key in Kalshi (`SERVER_OPERATIONS.md` §5).

## Paper-only Novig settlement in the executor (2026-12-01)

The executor also settles open **Novig paper positions** of `ssd-paper-ev-best` once a minute
with GET reads (signed with the executor-only Novig key when present, else public). It never
places a Novig order, and it never mirrors `ssd-paper-ev-best` to Kalshi.

## Known limitations (v1.0.0)

* **RSA keys only.** Kalshi supports Ed25519 (its default) and RSA; the signer implements RSA-PSS
  only. An Ed25519 key shows as `trade key unreadable: TypeError` in `live-status`.
* **Deploy backups need the writers stopped.** SQLite's online backup restarts on every write;
  the executor's 5 s heartbeat means `scripts/deploy.sh` must run with `executor` and `runner`
  stopped.
* **Daily loss limit counts realized P&L.** Positions already open can settle after the limit
  is reached (at most 50 × $1 plus fees at the trial size).
* **Order format first exercised live.** See below.

## Evidence caveat

At the final review (2026-12-01) the taker strategy's clean closing-line value was −0.74¢ ±
0.32¢ per contract over 64 events: no demonstrated edge. Real-money results will be noisy for a
long time; judge them by closing-line value and sample size, not by early P&L.

## Unverified against the live venue

The order format follows Kalshi's documentation as read on 2026-12-01 (Create Order V2). It
has not been exercised against Kalshi because no AI assistant may send a real order. The
executor sends one order, confirms its fills' cost and the resulting position's side before
sending another, and disarms on any mismatch, so a format misunderstanding costs at most one
order ($1 at the trial size). Watch the first order closely.
