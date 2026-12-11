# Final review — 2026-12-01

Prepared for the owner's manual inspection before any real-money trial. Everything below was
verified on production on 2026-12-01 unless marked as an owner action.

## 1. State of the system

The real values of `<server-ip>`, `<deploy-user>` and `<ssh-key>` are kept privately by the owner (`docs/SERVER_OPERATIONS.local.md`, gitignored), not in this public repository.

| Part | What it is | Where |
| --- | --- | --- |
| Runner | Every 60 s: Owls Insight (Pinnacle) odds for up to 6 leagues + public Kalshi market pages → scored contract sides → SQLite → paper entries and settlement | droplet `<server-ip>`, container `runner` |
| Research API | Read-only FastAPI over the store (GET only at nginx) | container `api`, `https://162-243-122-231.sslip.io/api/v1` |
| Host monitor | Cron, every minute: CPU/processes, memory, disk, services, containers, log rate, TLS, backups, jobs | `scripts/host_agent.py` → `data/ops/` |
| Jobs | Hourly log rotation; 5-min disk guard; daily 06:30 UTC mapping audit | `deploy/cron-sillysportsdash` |
| Website | Next.js on Vercel: Board (sports), Research (Opportunities, Paper trades, Results, History, Observations), System | `sillysportsdash.com` |

Paper strategy `ssd-paper-ev` **2.5.0**: buy a side when the least favourable de-vigged
Pinnacle fair value (proportional, power, Shin) minus the Kalshi ask minus the real fee is
above zero; $10 simulated stake; one position per game; 50 open max. Leagues: NFL, NCAAF, NBA,
NCAAB, NHL, MLB (moneyline, half-point spreads, totals, main and alternate lines), ATP/WTA match
winner, EPL/UCL result (three-way), spreads and totals.

**Execution mode: paper.** No component can place a Kalshi order (section 3).

## 2. Evidence about an edge (read before sizing anything)

| Measure | Value |
| --- | --- |
| Taker paper trades | 127 (122 settled: 59 W – 63 L), +$245.32 realized (+20.1%) |
| All paper trades incl. retired maker | 147 (142 settled), +$281.29 |
| Closing-line value, all trades (robust fair) | **−0.54¢ ± 0.29¢** per contract, 72 closed events |
| Closing-line value, clean entries | **−0.74¢ ± 0.32¢** per contract, 64 closed events (≈ −2.3 SE) |
| Same, proportional (most generous) fair | +0.01¢ — about zero |
| Mean fair-value move after entry | −0.86¢ (Pinnacle moved against the entries) |

The realized profit is within the noise of 122 trades at ~50¢ prices. Closing-line value, the
better test, says the entries did **not** beat the closing price and on the conservative
basis lost about 0.7¢ per contract. There is no evidence of a positive edge yet; a real-money
trial should be framed as a test of execution with a small, capped bankroll, not as expected
profit.

## 3. Real money and spending: what cannot happen

See `docs/SAFETY.md` for detail. Verified on production after deploy `7fc9c20`:

- **No order path.** No code sends a write request to Kalshi; `tests/test_safety.py` fails CI if
  one appears, if a websocket command other than subscribe appears, or if an order route is
  used for anything but reads.
- **Signing refuses writes.** `nfr.kalshi.Signer` raises `LiveTradingDisabled` for any method but
  GET (verified in the running API container: POST refused).
- **No trading credentials in the app.** API container: no Kalshi key ID, key path, Odds API or
  Owls key. Runner: Owls read key only. `secrets/` is not mounted in either (verified with
  `docker inspect`, presence only).
- **Visible on the dashboard.** System → Trading safety: execution mode, credentials reachable
  per container, API access, daily mapping audit.
- **Provider spend.** Owls: ≤ 2,160 reads per 6 h window (≈259k/month of the 300k plan) and a
  throttle to one read per cycle below 9,000 left. The Odds API is unused and its key withheld.
  DigitalOcean: fixed-price droplet; no DO API token exists locally or on the server.
- **AI assistants.** `CLAUDE.md` hard rules in both repos. A Claude Code hook
  (`~/.claude/hooks/guard_spend.py`, user settings) denies venue write requests, printing or
  copying `.env`/`*.pem`/`secrets/`, and `doctl`; it asks before any edit to the safety guard
  files. Verified live (a matching command was blocked).

## 4. Mapping accuracy (high priority)

`research/mapping_audit.py` re-derives each Kalshi contract's proposition from its own rule
text (independently of the matcher) and checks event, date, team/line/direction, YES/NO side,
the ask used, and that Pinnacle's fair value sits near Kalshi's price.

| Scope | Result |
| --- | --- |
| Live window (646 contract sides, NFL/NCAAF/NBA/NHL; all three market types) | 0 problems |
| Every stored market that became an opportunity or trade (2,059 markets, 1,913 contracts, all 146 traded) | 0 problems |
| Pinnacle YES fair vs Kalshi YES mid (502 valid sides) | median 0.55¢, max 3.7¢ (an inverted mapping would be tens of cents) |
| Settled trades paid the right side (142) | 142 consistent |
| Soccer (Owls feed down today) | replay of 2026-11-17/18 boards against real Kalshi listings: EPL 114, UCL 118 contracts matched per poll, every Kalshi line found |

The audit now runs daily and shows on the System page; a mismatch turns it critical.

## 5. Security review

| Item | Finding | Status |
| --- | --- | --- |
| Secrets in git | None in either repo's full history; both repos private | ✅ |
| Secrets in the website | No `NEXT_PUBLIC_*`; API base URL and token server-only | ✅ |
| Kalshi production key on server (`.env` key ID, `secrets/*.pem`) | Unused by anything deployed, but can trade | ✅ removed from containers. **Owner: revoke in Kalshi, delete the two files** |
| `.env` permissions | 664 (world-readable on the host) | **Owner: run `scripts/harden_server.sh`** |
| SSH | Key-only; root login allowed with key; 95 failed bot logins | **Owner: hardening script** (prohibit-password, MaxAuthTries 3, fail2ban) |
| Firewall | ufw inactive (only 22/80/443 listen; API on localhost) | **Owner: hardening script** enables 22/80/443 only |
| nginx | GET/HEAD/OPTIONS only; no rate limit; version shown | **Owner: hardening script** (10 r/s per IP, burst 60; server_tokens off; noindex) |
| Research API | Public, read-only, no credentials exposed | Token gate built; **owner: set `API_ACCESS_TOKEN` + Vercel `RESEARCH_API_TOKEN`** |
| Website login | Single owner: no account system needed. Basic-auth gate built (`proxy.ts`) | **Owner: set `SITE_PASSWORD` on Vercel before real money** |
| Scraping | Site: `robots.txt` disallow + noindex header; API: rate limit (script) and token | ✅ / owner |
| Headers | HSTS, frame DENY, nosniff, referrer and permissions policy; no `x-powered-by` | ✅ |

The server changes were prepared as `scripts/harden_server.sh` because the session's
permission policy blocked applying firewall/SSH changes directly. Read it, then run it on the
server as root; every step backs up and validates first.

## 6. UI cleanup

Removed: Board marketing copy, duplicate feed watchlist, static "Data priority rules" and
"Operator notes"; Results' retired maker-order tiles; Observations' constant Decision columns;
the System page's duplicate runner/budget/prospective-ledger panel; the unused static
prototype. Fixed: Board provider health no longer calls an off-season feed a problem;
moneyline observations show team names; an intermittent React hydration error.

## 7. Known open items

- **Owls soccer and tennis feeds** have returned no data since 2026-12-01 01:00 UTC (provider
  side; all Pinnacle-family endpoints). EPL/UCL/ATP/WTA produce nothing until they return.
- **Board NBA feed** returns 403 Forbidden (also from Vercel); NBA cards fall back to ESPN.
- **Soccer refresh** median ~240 s vs the 120 s reference rule: many soccer polls are not
  tradeable. Rule unchanged (pre-registered lag study).
- **Disk**: ~1.4 GB/day net, ~30 GB free → about three weeks. Needs an owner decision: retention
  of old observations for settled games, or a larger disk.
- **Report rebuild**: the closing-line report rebuilds for ~10 min after each API restart; pages
  show "building" meanwhile (no longer stall).

## 8. Owner checklist before a real-money trial

1. Revoke the current Kalshi API key. No subaccount (owner decision): the dedicated account
   holds only the trial bankroll; the new key gets `read` + `write::trade` only, created when
   the execution change is ready (docs/SAFETY.md).
2. Run `scripts/harden_server.sh`; set `API_ACCESS_TOKEN`/`RESEARCH_API_TOKEN` and
   `SITE_PASSWORD` (docs/SAFETY.md).
3. Build execution as its own reviewed change: deliberately change `nfr.safety`
   (`EXECUTION_MODE`, `ALLOWED_SIGNED_METHODS`) and `tests/test_safety.py`; hard per-order and
   per-day loss caps; a kill switch that defaults to off; maker/taker order type explicit.
4. Size from section 2: current evidence is no edge.
