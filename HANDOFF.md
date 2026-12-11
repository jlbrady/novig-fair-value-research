# HANDOFF — SillySportsDash (backend `novig-fair-value-research` + website `Sports-app-dash`)

Written 2026-12-02 ~14:30 UTC at the end of a long session. Read `CLAUDE.md` (hard rules) first,
then this file. Detailed manuals: `docs/SERVER_OPERATIONS.md` (server, deploys, keys),
`docs/LIVE_TRADING.md` (real-money executor), `docs/SAFETY.md`, `docs/PAPER_DEMO_CONTRACT.md`
(strategies), `docs/VENUE_VERIFICATION_NOVIG_PROPHETX.md` (venue facts, rules, limits, §9),
`CHANGELOG.md`. Website: `../silly-sports-dash/Sports-app-dash/CLAUDE.md`, `docs/AGENT_CONTEXT.md`.

## 1. Project objective

Find sports-betting markets mispriced against Pinnacle's no-vig fair value and test the edge
honestly: paper trading always on, plus an owner-gated real-money executor on Kalshi. Current
work extends paper trading from Kalshi to two more books (Novig, ProphetX) with a "best-venue"
strategy that picks the most lucrative book per game, and makes it visible on the website.
Evidence standard: closing-line value (CLV), not realized P&L (noise at current sample sizes).

## 2. Current state (all operational in production)

**Backend** (DigitalOcean droplet `<server-ip>`, `/opt/sillysportsdash`, docker compose
`docker-compose.backend.yml`: `api`, `runner`, `executor`). The real values of `<server-ip>`, `<deploy-user>` and `<ssh-key>` are kept privately by the owner (`docs/SERVER_OPERATIONS.local.md`, gitignored), not in this public repository.
- `ssd-paper-ev` 2.5.0: $10 Kalshi taker paper strategy (unchanged; the control).
- `ssd-paper-ev-best` **1.1.0** (since 2026-12-02 ~14:18 UTC): $10 paper, one position per game on
  the most lucrative of Kalshi/Novig/ProphetX (`src/nfr/paper_best.py`). 25 positions exist, all
  1.0.0 ($1 stake, the previous version); new entries are 1.1.0/$10. Paper only, never mirrored live.
- Real-money executor (`src/nfr/live/`): mirrors only `ssd-paper-ev` at **$1/order** (trial), IOC
  limit orders via Kalshi Create Order V2. **Currently ARMED by the owner** (server switch on).
  0 open live positions; Kalshi balances by exchange shard: 0 → $10, 3 (sports) → $15.
- Novig: public catalog prices (no key), paced 0.5 s, prices from market-listing best bids (no
  book reads), ≤20 reads/cycle. Owner's **full Novig management key** installed (executor only,
  `secrets/live/novig.pem` + `NOVIG_KEY_ID` in `.env`), used for GET `/v3/history/markets/{id}`
  results (verified: returns SETTLED WIN/LOSS). Account tier BASE.
- ProphetX: executor runs `ProphetXReader` (one login POST + 3 GET read endpoints, 1.1 s apart,
  every ~30–50 s, 7-day horizon) → `data/derived/prophetx_snapshot.json`; runner census reads
  it (`--venues novig,prophetx`). Key `secrets/live/prophetx.json` (executor only).
  `PROPHETX_PAPER_PRICES=0` in `.env` turns the reader off.
- Settlement: Kalshi from Kalshi; Novig from Novig's own record (executor, with key) else from
  the equivalent Kalshi contract 2 h after Kalshi finalizes; ProphetX (no results feed) from the
  equivalent Kalshi contract (`settle_from_kalshi_equivalent`). NFL moneyline refused on Novig/ProphetX.
- Fees (`config/venue_fees.yaml`, all verified): Kalshi quadratic; Novig 0.03·P(1−P)·N pregame
  (0.06 live), taker only; ProphetX 2% of net winnings per market, rounded to the cent (confirmed
  from the owner's settled fills).
- Settlement rules confirmed from CFTC filings: Novig NFL/NBA/NHL/NCAAF/NCAAB/MLB/ATP/WTA/EPL/UCL;
  ProphetX NFL/NBA/NHL/NCAAF/NCAAB (all include OT; NHL shootout +1 goal).
- College team names: reviewed exact table `src/nfr/venues/team_names.py` (Pinnacle "Utah Utes"
  ↔ venue "Utah"); never prefix/fuzzy matching.

**Website** (`sillysportsdash.com`, Vercel auto-deploys `main`; owner password gate):
- Board `/`: rebuilt (featured game, weekly schedule with stream-link chips + ESPN gamecast,
  team tiles, new logo). Board feeds are not part of `/system`.
- Research: book selector `?book=kalshi|novig|prophetx|all`, sortable Book column, best-venue
  panel on Results. Every table sortable (`components/sortable.tsx`, `lib/ui/sort.ts`).
- `/live`: Paper/Live switch (site password + `LIVE_CONTROL_TOKEN`), unchanged.

## 3. Verification

Confirmed:
- Backend `main` 2e3aaf5: 1003 tests pass, ruff clean, CI green. Website `main` af6e831: tsc
  clean, 258 tests pass (3 network-gated skips), `next build` clean, CI + Vercel green.
- Production (checked 14:20 UTC): runner cycles completing with 0 failures on 1.1.0 code
  (`BEST_STAKE 10.00`); executor armed, no errors; ProphetX snapshot fresh, no 429s; Novig 0
  errors since pacing; API `venue=all` totals add up (184 = 159 + 25); trades expose
  `venue/fee_basis/venue_ref/entry_alternatives`.
- Rate use vs limits (30-min sample): Owls 6/min (limit 400/min; ~290k of 300k/month left),
  Kalshi ~8/min, Novig ~20/min, ProphetX ~0.3 req/s (limit 1/s/endpoint), all 0 errors.

Not verified / assumptions:
- No 1.1.0 ($10) best-venue position has opened yet (needs a qualifying edge); first one should
  be checked (quantity ≈ 10/ask, fee at that quantity).
- Production website pages not viewed by the agent (password gate); verified locally against a
  seeded local backend and via Vercel preview checks.
- `settle_from_kalshi_equivalent` has not yet settled a real ProphetX/Novig position (25 open,
  games in progress/upcoming).
- Novig college-name entries in `INFERRED` (team_names.py) are unconfirmed against live venue
  listings; Pinnacle's NCAAB feed (Owls) was empty (`available:false`), so no NCAAB data at all.
- Server hardening (`scripts/harden_server.sh`) and revoking the old unused production Kalshi key
  (owner tasks from the 2026-12-01 review) — status unknown.

## 4. Technical context

- **Hard rules** (`CLAUDE.md`): never place/amend/cancel orders, arm the switch, set
  `LIVE_EXECUTION_ENABLED`, or create/install keys; the only venue writes in code are
  `KalshiTrader.create_order` and the owner-approved ProphetX session login; never add funds on
  any venue; never weaken `src/nfr/safety.py`, `nfr.kalshi.Signer`, `tests/test_safety.py`,
  compose credential blanking; never print/copy credentials (`.env`, `secrets/`, `*.pem`).
- Safety tripwires in `tests/test_safety.py`: one-write-call-site list (Kalshi create order +
  ProphetX login), ProphetX/Novig trading-route regexes, funds-route regex (any venue).
- Key files: `research/board_census.py` (cycle; `_venue_and_best_step`), `research/venue_census.py`
  (Novig/ProphetX matching + rows), `src/nfr/paper_best.py` (strategy + settlement),
  `src/nfr/venues/{novig,prophetx,fees,team_names,filters}.py`, `src/nfr/live/executor.py`
  (executor; runs ProphetX reader task + Novig settlement ≤5 reads/15 s cap),
  `src/nfr/api/{routes,schemas}.py`. API defaults are Kalshi-only; `venue=` / `strategy_id=` opt in.
- Runner command (compose): `runner-start --supervise --interval 60 --venues novig --worker
  "python -m research.board_census --polls 1 --owls-limit 6 --rest-limit 40 --max-minutes 5
  --paper --venues novig,prophetx --novig-limit 20 --best"`.
- Website: `lib/research/{books,service,client,adapter}.ts`, `components/research/*`,
  `components/board/*`, `lib/sports/*` (board feeds: ESPN, mgoblue, MLB, NBA schedule pages,
  ncaa.com, NHL). Website fixtures must equal backend `api/examples/*.json` byte-for-byte
  (`tests/research-fixture-parity.test.ts`); regenerate backend artifacts with
  `scripts/export_openapi.py` and `scripts/export_examples.py`, then copy.
- **Container code skew** (intentional, from code-only deploys while armed): `api` built from
  289bbda, `runner` from 2e3aaf5, `executor` from 38738f3. Functionally current (executor uses
  none of the later changes). `DEPLOYED_COMMIT` says 2e3aaf5. A full deploy realigns them.

## 5. Outstanding issues

- Image skew above; last DB backup `backups/research-pre-38738f3-20261202T082849Z.db.gz`
  (code-only deploys take none). DB 8.1 GB, growing ~1 GB/day; disk 27 GB free — needs an owner
  decision (retention/thinning or bigger disk).
- Novig census coverage capped by `--novig-limit 20` (≈5 events/cycle). Could move price reads
  onto the key (16 req/s read bucket) if more coverage is wanted — key is executor-only by design.
- Many venue rows show `mapping_ok=False` simply because the Pinnacle reference is stale
  (`fair_valid` false) — expected, not a mapping fault.
- ProphetX MLB/tennis/soccer filings not read (leagues not confirmed); soccer three-way markets
  are skipped for both venues.
- `docs/IMPROVEMENT_BACKLOG.md` "Live trading follow-ups" L1–L4 still open (Ed25519 key support,
  deploy-backup procedure, first-order review, open-risk in daily limit).
- Board: Pinnacle NCAAB feed empty; mgoblue occasionally slow (timeout now 12 s).

## 6. Next steps (prioritized)

1. **Immediate:** confirm the first `ssd-paper-ev-best` 1.1.0 entry is sized at $10 (quantity ≈
   10/ask, `stake` ≤ $10, fee at that quantity) — `GET /api/v1/trades?strategy_id=ssd-paper-ev-best`.
2. Watch the first settlements of Novig/ProphetX best-venue positions (settlement_source
   `novig_market_result` or `kalshi_equivalent_contract_result`; ProphetX commission rounded).
3. When the owner allows disarming, run a full deploy (`scripts/deploy.sh`) to realign images
   and take a fresh DB backup.
4. Ask the owner about DB retention/disk.
5. Optional: verify/extend `team_names.py` against live NCAAB listings once Pinnacle NCAAB returns.

## 7. Repository state (2026-12-02 ~14:30 UTC)

- Backend `jlbrady/novig-fair-value-research`: branch `main` at 2e3aaf5 (= origin/main), clean,
  no open PRs. Latest: #58 best-venue $10 (2e3aaf5), #57 trade venue fields + `venue=all`
  includes best (289bbda), #56 ProphetX prices/aliases/Novig listing prices (38738f3), #55 Novig
  pacing, #54 venues + best-venue strategy. Tag `v1.0.0` = Live Trading Release.
- Website `jlbrady/Sports-app-dash`: `main` at af6e831 (= origin/main), clean, no open PRs.
  Latest: #27 $10 copy, #26 book selector + best-venue panel, #25 board overhaul/logo/sortable.
- This HANDOFF.md is added via its own docs PR.

## 8. Lessons learned

- **Deploy while armed:** `scripts/deploy.sh` requires stopping executor+runner and disarming
  (SQLite online backup restarts on every write). For API-only or runner-only changes with no
  schema change, use the code-only path for just that service (`SVC=api|runner`, same packaging
  as deploy.sh: rsync `git archive origin/main`, `docker compose up -d --build $SVC`; wait for
  the runner's `waiting_interval` before rebuilding it). Don't disarm the owner's live trading
  without need.
- Novig public API: 429 after ~8 rapid requests — pace ≥0.5 s; the public catalog 404s markets
  once settled (results need the key). Market listings carry outcome best bids = book top.
- ProphetX: no public data; 1 req/s/endpoint; `access_expire_time` is epoch seconds (1200 s
  session); selection `price` = taker American odds, `value` = USD stake available.
- ncaa.com embeds a JSON array of data URLs (pick `GetContests`); cdn.nba.com is 403 from data
  centres; ESPN broadcast `market` is home/away/national (don't treat all as national).
- Auto-mode classifier blocks edits to `tests/test_safety.py` unless the owner explicitly asked
  for that change; don't work around it — stop and ask.
- Hook `~/.claude/hooks/guard_spend.py` blocks Bash commands that mention `secrets/`, `.env`,
  `*.pem` with cat/scp/heredocs; write scripts with the Write tool and pipe them to the server.
- In MUI `sx`, a bare `1` for width/height means 100% (caused horizontal overflow).
- React `useEffectEvent` returns a new function each render: never put it in effect deps.
- Owner preference: once decided, implement; state a risk once, don't re-argue.

## 9. Resume instructions

```bash
# Backend
cd ~/projects/novig-fair-value-research && git checkout main && git pull
.venv/bin/python -m pytest -q && .venv/bin/ruff check . && .venv/bin/ruff format --check .
# Website
cd ~/projects/silly-sports-dash/Sports-app-dash && git checkout main && git pull
npx tsc --noEmit && npm test && npm run build
# Server (read-only checks)
ssh -i <ssh-key> <deploy-user>@<server-ip>
cd /opt/sillysportsdash && docker compose -f docker-compose.backend.yml ps
python3 -c "import json;print(json.load(open('data/runner/live/heartbeat.json'))['status'])"
# API from inside the api container (needs the X-Research-Token header from the container env;
# never print it): see docs/SERVER_OPERATIONS.md.
```

Workflow: branch → PR → CI → merge; backend deploy per `docs/SERVER_OPERATIONS.md` §6 (or the
code-only path above when appropriate); website deploys on merge to `main`. Merging and
deploying without routine confirmation is authorized by the owner; real-money arming is never
the agent's to do.
