# Changelog

Versions are git tags on `main` (`vX.Y.Z`) and GitHub Releases. The website
([`jlbrady/Sports-app-dash`](https://github.com/jlbrady/Sports-app-dash)) is released with the
same version number when the two ship together.

## Unreleased

### Security (2026-12-11)

- **The research API fails closed in production.** `docker-compose.backend.yml` sets
  `API_REQUIRE_TOKEN=1`; an API started without `API_ACCESS_TOKEN` now answers 503 on everything
  but `/health` instead of serving data to anyone. Local runs without the flag are unchanged.
  New tests walk every route without and with a wrong token, and check there is no WebSocket
  route (the token middleware would not see one).
- **Server access details removed from the docs**: the server IP, root login and SSH key file
  name are now `<server-ip>`, `<deploy-user>` and `<ssh-key>`; the owner keeps the real values
  in a gitignored `docs/SERVER_OPERATIONS.local.md`. Hardening checklist:
  `docs/SERVER_HARDENING.md`. Older versions remain in git history.

### Added (research explorer, owner request 2026-12-10)

- **`GET /api/v1/research/explorer`** (read-only, `nfr.services.research_explorer`): every scored
  bet of every strategy as compact rows (strategy, own or backfill, game, league, market type,
  book, price, lead, net CLV on the robust and the proportional de-vig, settled paper P&L), so the
  website can re-cut every research report by any combination of leagues, market types, books and
  price bands, aggregated exactly as the reports are (mean of per-game means). Own bets come from
  the trade closing-line report (valid entries, every book; `trade_report(with_research_items=True)`),
  backfill from `derived/research_replay_trades.jsonl` with flagged and implausible bets left out
  and counted. Cached 10 minutes, built only on request (~29 s, 3,475 bets, 370 KB on 2026-12-10).

### Added (research backfill and closing-line audit, owner request 2026-12-08)

- **Every best-venue strategy replayed over the saved scans** (`research/replay_research_strategies.py`,
  daily at 09:40 UTC, read-only): each scan from 2026-12-01 08:00 UTC run through the production rules
  (`assess_candidate`, each strategy's gate, the ranking, one position per event, the 50 cap),
  closes scored as `clv-trades-v3`. Check: the replayed `ssd-paper-ev-best` chose the identical
  bet on 183 of its 230 real games, at the same scan (median 0 min);
  closes of identical bets agree to 0.14c on average. Pinnacle closing ladders for games before
  2026-12-05 are rebuilt from the saved Owls reads (`research/replay_closing_ladders.py`).
  Served as `research_replay` in the trade closing-line report.
- **Closing-line data screens** (`nfr.services.closing_line`): a close more than 15c from the
  entry fair is censored as `implausible_close_move` (none so far; largest 11c, real moves), and
  an unscorable spread/total close now says which way the line moved
  (`unscored_line_moved`): 21 of 25 moved against the trade, so leaving them out flatters the
  figure; the replay reports it with those closes at their bound
  (`mean_net_clv_by_event_with_bounds`).

### Added (research, owner request 2026-12-08: "build option 1 as a research strategy")

- `ssd-paper-within6h` (paper only): commits to no game until 6 h before the start, then takes
  the game's most lucrative bet each scan (best-venue ranking across markets and books), one
  per game. Tests first-come entry: the median best-venue bet is placed 16 h out, and
  closing-line value improved the nearer the start. Eleven research strategies.

### Added (research, owner request 2026-12-08)

- Two more paper-only research strategies (`nfr.paper_research`, ten in all), each the
  best-venue candidates passing one extra test; real-money rules unchanged:
  `ssd-paper-no-longshot` (price 30c or more; under 30c lost -1.58c per contract to the close,
  -10% of stake, 18 games) and `ssd-paper-pct` (expected profit at least 1% of the price paid,
  instead of real money's flat 0.5c per contract). Both also appear in the re-cut of past bets.

### Fixed (data integrity and memory kills, owner request 2026-12-08)

- **Wrong-game matches.** NCAAB "N Dakota St at Washington St" was priced against the NBA's
  KXNBASPREAD-26DEC06WASNYK (one `ssd-paper-ev` trade, 2026-12-06: 6c ask vs 50c fair, the
  "+43c" closing-line outlier). The matcher now never pairs a game with another league's Kalshi
  series (`nfr.sports.series_league`) and matches rule names as whole names ("N" is not
  "New York"). Every other stored market and trade was checked: no other cross-league match.
- **Invalid bets count nowhere.** Every trade, performance, closing-line and best-venue view now
  shows valid trades only (`entry_audit` null); flagged trades stay in the database with their
  flag and appear only as the closing-line report's `flagged_summary` / `by_entry_audit` rows.
  New hourly `scripts/flag_trade_integrity.py --apply` (`nfr.services.trade_integrity`) flags
  wrong-league matches, entries at/after the start, Pinnacle quotes over 120 s, edges over 15c
  and inconsistent settlements (writes only the flag; never deletes).
- **Edge-held-two-scans re-cut** asks whether the edge was still there on the next scan
  (45-180 s after entry); the old question (an edge 45-180 s before) refused nearly every past
  trade by construction, because the base strategies enter on an edge's first scan.
- **Memory kills.** The daily mapping audit, run inside the runner container, kept every listed
  Kalshi market from two hours of raw data and was killed for memory at ~800 MB (2026-12-08
  06:50 UTC), which Docker then reported as "runner: killed for memory". It now keeps only the
  markets it checks and stops itself at 600 MB with a recorded failure. The host agent (v2)
  records every kernel memory kill (time, process, size, container) in
  `ops/memory_kills.jsonl`; the System page's "Memory kills" check warns for 24 h after one and
  keeps a 30-day count, and no longer marks a running container broken for Docker's sticky flag.

### Added (research re-cut, owner request 2026-12-07)

- The trade closing-line report re-cuts past valid entries by each research check
  (`by_research_filter`, with `baseline` = every trade all eight checks could be run on; each
  item's `research_filters` says kept, refused or unknown), running the same checks the research
  strategies run live, at each trade's entry instant. A re-cut, not a replay: a strategy might
  have taken another book where the chosen one failed. Same data that suggested the checks, so a
  lead, not proof.
- The research strategies' own trades are reported in `by_research_strategy`.

### Fixed

- Research strategies' trades were counted in the default (Kalshi) and All-books trade,
  performance and closing-line views after the 825d065 deploy; they are now hidden from every
  view unless asked for by `strategy_id` (`RESEARCH_STRATEGY_IDS` in `nfr.venues.filters`).

### Added (research, owner request 2026-12-07)

- Eight paper-only research strategies (`nfr.paper_research`), each the best-venue candidates
  passing one extra test, with its own positions and caps, settling with best-venue:
  `ssd-paper-lead` (Pinnacle moved >= 0.5¢ toward the side in 3-15 min, the book did not),
  `-steam` (the same, >= 2¢), `-persist` (edge already there 45-180 s earlier), `-fresh`
  (Pinnacle quote <= 15 s old), `-late` (start within 60 min), `-early` (start 6 h or more
  away), `-mid` (price 30-70¢), `-major` (NFL, NBA, NHL, MLB, EPL, UCL). Candidates are assessed
  once per scan and shared; each strategy runs in its own transaction after best-venue, and a
  scan with no qualifying candidate touches no table. The numbers behind each decision are
  stored on the trade (`venue_ref["gate"]`). Real money can never copy them
  (`live_mirror_strategy`, tested for every id). `process_best` takes a `BestVariant`.

### Changed (start window, owner rule 2026-12-07: "Do not allow bets more than 3 days in the future")

- Real-money minimum edge (owner, 2026-12-07): expected profit after fees at the live price
  and size must be at least 0.5¢ per contract (`LIVE_MIN_EV_PER_CONTRACT`; was any amount
  above zero). Paper-trade closing-line value was −0.4¢ to −0.6¢ per contract over ~240 closed
  games. The paper strategies are unchanged, so the closing-line report by entry edge keeps
  collecting evidence for the final level.
- Paper strategies `ssd-paper-ev` 2.6.0, `ssd-paper-ev-best` 1.2.0 and `ssd-paper-maker` 1.1.0
  enter only events starting within 3 days (`PAPER_MAX_TIME_TO_START`, in the shared
  `reference_eligibility`). Earlier entries keep their versions and settle unchanged.
- Real money: `nfr.live.limits.LIVE_MAX_TIME_TO_START` (3 days), checked by both the
  best-venue engine and the Kalshi executor before anything is sent.

### Changed (real-money routing, owner request 2026-12-07)

- `live-best-0.4.0`: a book short of funds passes the bet to the next qualifying book, as a
  moved price already did (same bet, positive EV after fees, never a worse price; the limits
  are unchanged). Kalshi and ProphetX: the balance read before each order. Novig: its trading
  subaccount as last read for the Live page (under 5 min old) less stakes sent since, so a
  short Novig is passed over without sending; an old or missing read sends as before and a
  refusal still pauses Novig for 30 min. An unreadable balance is still a skip.

### Changed (Owls window, owner request 2026-12-07)

- Runner Owls ceiling 2,160 → 2,220 reads per 6 h window. Each cycle reserves 6, and 2,160 was
  exactly 6 x 360 one-minute cycles: every window ran dry in its last minute and the runner
  paused all scanning until it renewed (seen 2026-12-07 06:51:10, reset 06:51:48 UTC). 2,220
  leaves ten cycles of slack; at most ~275k a month of the 300k plan, with the monthly guard
  (one read per cycle below 9,000 left) unchanged. The ledger migrates in place.
- The System page's allowance check is judged by pace, not percentage: green while on pace to
  last the window (98% near the reset is normal), yellow when on course to run out more than
  5 min early or after a brief run-out at the end, red when it ran out with more than 5 min to
  go. Without window timing the old 90% / 100% thresholds apply.

### Added (closing value for every paper trade, owner request, 2026-12-05)

- `close-v2` / `line-conversion-v2`: a whole-number Pinnacle main line (215, -4, ...), which the
  pricer cannot use because it can push, is kept in the closing ladder as a conversion anchor
  only (`push`; never a quote, never an exact close). Its de-vigged price is read as "wins,
  given no push". Validated separately (`push_max_points`, same folds and bands; the
  half-point models are unchanged). 19 of the 23 trades since Dec 2 with no closing ladder
  closed on a whole-number main line; the other 4 are EPL three-way moneylines, still
  unsupported. `backfill_trade_closes.py --rescore-none` re-scores stored `none` closes;
  stored `exact` / `converted` closes are never changed.

- The runner keeps Pinnacle's latest ladder (moneyline, spread, total) of every game in the
  hour before it starts (`reference_ladders`) from the reads it already makes, and scores each
  started paper trade once (`trade_closes`, `nfr.trade_close`): `exact` when the closing ladder
  quotes the trade's line, `converted` when it does not (`nfr.line_conversion`), else `none`
  with the reason. A third of finished spread/total trades had no close because their line had
  moved onto an untimestamped Pinnacle alternate the pricer rightly ignores; the venue market
  no longer needs to be read near the start either.
- Points → probability conversion (`config/line_conversion.json`, `line-conversion-v1`): a
  weighted discrete normal per league and market type (sigma scales with the game total;
  key-number weights such as NFL 3 and 7; no ties on spreads), fitted on ~650k saved Pinnacle
  ladder lines (`research/extract_ladders.py`, `research/fit_line_conversion.py`) and
  validated 5-fold by game with the production code; each league converts only within the
  distance it validated at.
- Observations record Pinnacle's main line (`allowances.main_line`), so each trade's line move
  from entry to close is measured. `/evaluation/closing-line/trades` is `clv-trades-v3`:
  `close_source`, `line_move`, `entry_lead`, and `by_close_source` / `by_entry_lead` splits.
- `research/backfill_trade_closes.py` scores earlier trades by replaying saved Owls reads
  through the production normaliser (zero requests).

### Changed (live bet size $1 → $10, owner request, 2026-12-04)

- `nfr.live.limits.LIVE_STAKE` is now $10 of contract cost per order (fees on top) on every
  live venue, ending the $1 trial. Other limits are unchanged: $100/day realized loss, 50 open
  positions, one per game, venue balance must cover the order (Kalshi per exchange shard).

### Added (Novig trading subaccount balance, owner-requested safety change, 2026-12-03)

- Live page, Novig card: the trading subaccount's balance next to the main wallet. One
  read-only route is allow-listed, `GET /v3/account/subaccounts/{keyId}/balance`
  (`nfr.safety.NOVIG_SUBACCOUNT_BALANCE_PATH`), read once a minute by the executor's balance
  task with the management key, for `NOVIG_TRADE_KEY_ID`. Both Novig signers now refuse every
  other subaccount path and percent-encoded paths; `tests/test_safety.py` pins the route, the
  guard and its single caller. Nothing that creates, funds, transfers, labels or keys a
  subaccount can be signed. The trading path is unchanged (it still reads no Novig balance).

### Changed (deploys show as deploys, 2026-12-03)

- `scripts/deploy.sh` records each deploy in `data/ops/deploy.json` (+ `deploys.jsonl`), turns
  real money off and stops `executor runner` itself before the database backup, and on failure
  starts them again on their images and records the deploy as failed.
- System health: a new **Deploy** check; while a deploy runs (and 3 min after), the checks it
  affects on purpose read "Paused for deploy" instead of warn/critical; the disk forecast skips
  samples taken during deploys (a routine deploy's 9.4 GB plain backup read as "full in ~1 day").

### Fixed (code review 2026-12-03; engine live-best-0.3.0)
- Real money only takes an alternative venue for the **same bet** (side, market type and
  line); side alone let a spread or another total line stand in for the paper trade.
- ProphetX alternatives record their quote age, so ProphetX can win as an alternative.
- Live page: orders still being confirmed (`acknowledged`) count as open positions.
- ProphetX login failures before sending are refusals (nothing sent), and a read crash while
  confirming never breaks the cycle; ProphetX logins are serialised (one shared session).
- Novig 401 on an order is a key refusal, not an unclear order; an unclear order whose lookup
  keeps failing says so.
- Novig's location check (451) and insufficient balance pause Novig without counting toward
  the 3-errors stop; the status reports `pause_kind` and `location_failed_at`.
- Novig/ProphetX bookkeeping runs even without the Kalshi key; the Kalshi-only executor and
  the venue clients honour `LIVE_VENUES`; the API reads `LIVE_VENUES` from the heartbeat.
- A re-grade counts its change toward the day it happened (settlement day unchanged).
- ProphetX balance checked before sending; build failures are skips, not order errors.
- Novig `remaining` and ProphetX `open_quantity` (open orders) are required, never assumed 0.

### Added
- Book switches: one real-money switch per book (Kalshi, Novig, ProphetX) on the Live page,
  through the existing control route (`{"book", "on"}`); real money goes to the best +EV book
  among those switched on, allowed in `LIVE_VENUES` and with a key. Default: Kalshi only.

### Added (built, not live)
- Multi-venue live `live-best-0.2.0`: unclear Novig/ProphetX orders are found by our own id
  (Novig order list/fills, ProphetX order history) or concluded unplaced after 120/300 s;
  Novig fills recorded at the charged cost and fee (a fee above the model disarms); a Novig
  location refusal (451) pauses Novig for 30 min; settled positions are re-read for 7 days and
  re-grades recorded as corrections. Live status adds `multi_venue` and per-book totals.
- Multi-venue real-money trading for Kalshi + Novig + ProphetX (`nfr.live.multi_venue`,
  `nfr.live.novig_trader`, `nfr.live.prophetx_trader`): mirrors `ssd-paper-ev-best`, sends each
  signal to the enabled venue with the best expected profit at the live $1 size, falls back
  when the price moved, one risk book across venues. IOC / fill-or-kill only, one write per
  venue, `LIVE_VENUES` defaults to Kalshi. Novig/ProphetX positions settle from each venue's
  own record into the shared daily loss limit. Wired into the executor behind
  `LIVE_MIRROR_STRATEGY=ssd-paper-ev-best` (unset: Kalshi-only mirror, unchanged); remaining
  go-live items in docs/LIVE_MULTI_VENUE.md.

### Changed
- NCAAB now flows: the Pinnacle feed was requested as league `NCAAB`, which Owls answers
  with an empty feed on every poll (Pinnacle files college basketball as `NCAA`), so no NCAAB
  game had ever been stored. Pinnacle's abbreviated school names map to Kalshi's through a
  reviewed table (8 entries) plus the "St" -> "St." rule (`nfr.sports.alias`).
  Novig and ProphetX get their own NCAAB names (`nfr.venues.team_names.NCAAB_*`, Pinnacle
  "X St" -> "X State"): all 6 pregame games of 2026-12-02 match on all three venues.
- Live executor `live-mirror-1.1.0`: re-reads the order book just before each order and skips
  (never chases) when the paper price is gone; wakes within 0.25 s of a new paper trade instead
  of polling every 5 s. Runner decides paper candidates before the bulk store. Scoring-to-order
  latency ~6.4 s → ~1 s (docs/LIVE_TRADING.md "Latency").
- Opportunity "best EV" skips observations with an invalid (placeholder 0.5) reference fair.
- Best-venue paper strategy `ssd-paper-ev-best` 1.1.0: $10 stake (was $1 in 1.0.0) to match the
  Kalshi paper size; census venue rows price fees at the $10 position. Open 1.0.0 positions
  keep their $1 size.

### Added
- ProphetX paper prices on (owner approval): executor-side reader (login + three GET read
  endpoints, 1.1 s apart) writes a market-data snapshot the census reads; funds-route tripwire
  for every venue ("strictly prohibit adding funds").
- Reviewed college team-name table for Novig and ProphetX (`nfr.venues.team_names`).
- Novig prices from the market listing's best bids: no per-market book reads.
- Paper-only venues Novig and ProphetX and the $1 best-venue paper strategy
  `ssd-paper-ev-best` 1.0.0, all off by default (`--venues novig --novig-limit 20 --best`).
  Default API responses are unchanged (new data behind `venue` / `strategy_id`);
  `GET /api/v1/paper/best/summary`; venue mapping audit; Novig settlement in the executor (GET).
  See `docs/VENUE_VERIFICATION_NOVIG_PROPHETX.md`.
- Venue settlement rules read from the CFTC filings: Novig NFL, NBA, NHL, NCAAF, NCAAB, MLB,
  ATP, WTA, EPL, UCL; ProphetX NFL, NBA, NHL, NCAAF, NCAAB (NFL moneyline refused: a tie voids
  it). ProphetX rows from an executor-written price snapshot and settlement from the equivalent
  Kalshi contract with the 2% commission (rounded to the cent); the snapshot reader awaits the
  owner's approval. Novig positions also settle from the equivalent Kalshi contract (Novig's
  public catalog drops settled markets); the executor reads Novig's own record only with the
  Novig key (5 reads per cycle, network reads capped at 15 s); its record goes first, the
  Kalshi equivalent is used 2 h after Kalshi finalizes.

### Fixed
- Novig: reads spaced 0.5 s apart and stopped for the cycle at the first HTTP 429 (production
  burst of ~20 reads in 0.4 s was rate limited after ~8).
- Live: orders are judged by the balance on the market's exchange shard; an unfunded shard is
  skipped with a reason instead of sent and rejected (`insufficient_shard_balance`, #53).

## v1.0.0: Live Trading Release - (Kalshi Supported) (2026-12-01)

The first clean live release: real-money trading on Kalshi alongside the paper strategy, gated
by the owner. Paper trading is unchanged and keeps running at all times.

### Added

- **Real-money executor** (`nfr.live`, new `executor` container): mirrors fresh `ssd-paper-ev`
  paper trades into Kalshi orders through Create Order V2 (`POST /portfolio/events/orders`).
  Each order is an immediate-or-cancel limit at the paper strategy's observed ask: it fills at
  that price or better, or not at all. Buying NO is sent as selling YES at `1 - price` (#50).
- **Hard limits** (`nfr.live.limits`): **$1 per order (trial size, #51; first decided at $10)**,
  $100 per UTC day of net realized loss (this order's full cost counted before sending),
  50 open positions, one per game, venue balance must cover the order, one order in flight
  until its fills and the venue position's side are confirmed.
- **Fees at the live size**: expected profit is re-priced with Kalshi's fee at the live
  contract count (each order's debit rounds up to the cent); signals that turn non-positive are
  skipped with the reason recorded (#51).
- **Automatic disarm** on an unconfirmed submission, a refused key (401/403), three failed
  submissions in a row, an overfill, a fill above the cost cap, a venue position on the wrong
  side or flat, or fills unconfirmed after 120 s.
- **Arm switch** (default OFF) with an audit log (`live_state`, `live_control_events`), the
  `live-executor`, `live-status` and `live-disarm` CLI commands, and the API endpoints
  `GET /api/v1/live/status`, `GET /api/v1/live/orders`, `POST /api/v1/live/control`. The last
  is the API's only write route, protected by `LIVE_CONTROL_TOKEN` and the research token.
- **System page**: real-money state and the executor in "Trading safety"; the trade key is
  allowed only in the executor container.
- **Documentation**: `docs/LIVE_TRADING.md` (design, gates, activation),
  `docs/SERVER_OPERATIONS.md` (SSH, layout, `.env`, deploys, backups, key rotation, nginx,
  troubleshooting), this changelog.

### Changed

- `nfr.safety`: execution mode `paper` → `gated-live`. The signer signs `GET` plus exactly one
  write route (create order). No cancel, amend, transfer, withdrawal, key or subaccount route
  can be signed; `tests/test_safety.py` pins one write call site and one route.
- Credentials: only the executor receives the new trade key (`KALSHI_TRADE_KEY_ID` +
  `secrets/live/`). The legacy `KALSHI_API_KEY_ID` is blanked in every container.
- nginx allows `POST` only on `/api/v1/live/control`.
- `scripts/deploy.sh` deploys `api runner executor` by default.
- Paper settlement and the executor share one selection→contract mapping
  (`nfr.paper_demo.contract_side_for`).

### Operations notes for this release

- Kalshi now creates **Ed25519** API keys by default; this release signs with **RSA** only.
  Create the trade key as RSA (`docs/SERVER_OPERATIONS.md` §8).
- Stop the `executor` and `runner` before `scripts/deploy.sh`: the database backup restarts on
  every write and cannot finish while the executor writes its 5 s heartbeat
  (`docs/SERVER_OPERATIONS.md` §6).
- The order format follows Kalshi's documentation as read on 2026-12-01 and was not exercised
  against Kalshi before release; the first live order is the confirmation.

### Evidence

At release the taker strategy's clean closing-line value was −0.74¢ ± 0.32¢ per contract over
64 events: no demonstrated edge. Judge live results by closing-line value and sample size.

### Tests

821 backend tests (271 added in this release: unit, Kalshi client contract via mock transport,
executor integration on SQLite, API, end-to-end through the real paper path, side-mapping
regression, the safety tripwire), mutation-checked.

## Before v1.0.0 (unversioned, 2026-09-17 → 2026-12-01)

Paper-trading research system, PRs #1–#49. Highlights: closing-line value reports (#2, #9,
#21), strict EV strategy `ssd-paper-ev` 2.x with robust de-vig and per-event caps (#3, #5, #7,
#17, #20), CI and `scripts/deploy.sh` (#6), the retired maker experiment (#23, #29, #30), the
lag study (#32), the bug-hunt fixes (#35), API latency work (#24, #25, #37, #38), disk and
system-health monitoring (#39, #40, #44, #45), EPL/UCL soccer (#41, #42), and the final review
with paper-only guards (#43–#49). See `docs/FINAL_REVIEW_2026-12-01.md` and the git history.
