# Venue verification: Novig and ProphetX (paper only), and Kalshi at $1

Step 0 of the cross-venue paper task. Read on **2026-12-01** from the official docs (URLs per
fact), plus a handful of **unauthenticated public GETs** to Novig's catalog (no credentials, no
account) to confirm shapes. Nothing here was sent with a key, and no venue order route was
called. "Not documented" means the official pages read did not say.

**Bottom line**

| | Novig | ProphetX | Kalshi at $1 |
| --- | --- | --- | --- |
| Pre-trade data without a key | **Yes** (public catalog: events, markets, books) | **No** (every market-data call needs an affiliate key, issued by request) | Yes (unchanged) |
| Finalized results without a key | **No** (settled events leave the public catalog; `/v3/history/*` is signed). Unverified: whether `/v3/public/catalog/markets/{id}` still answers for a settled market | **No results endpoint at all** in the market-data API; results appear only on the trader's own orders | Yes (unchanged) |
| Fee schedule | Official, but **changed today**: pregame taker `0.03 × P × (1−P) × N` from 2026-12-01 (was 0 before; the "0" summary is out of date). Rounding conflicts in the docs | **Rates not published** ("no endpoint to query your current rate"); "2% of net winnings" is not on any official page | Per fill, rounded up to $0.000001, then balance alignment ($0.01 non-direct / $0.0001 direct) |
| Settlement rules (OT, soccer, tennis, voids) | **Not documented** (Ludlow Rulebook not found); voids settle at **FMV** or PUSH per market | **Not documented** (help center 403); announced (delayed) change: ties $0.50/contract, voids at FMV | Existing reviewed policy (`nfr.sports`) |
| Leagues | 39 incl. NFL, NBA, NHL, MLB, NCAAF, NCAAB, EPL, Champions League, ATP, WTA | Documented: NFL, NBA, NHL, MLB (no soccer/NCAA listed) | unchanged |
| Can open paper trades under the task's rules today | **No**: settlement rules unconfirmed, fee rounding unconfirmed, results need a key | **No**: needs a key, fees, results source, house rules | Yes, with whole contracts (see §3) |

So, under the task's own gates, the new $1 best-venue strategy could today open **Kalshi
positions only**. Novig can record observations from public data; ProphetX can be built only
against fixtures. Owner decisions are listed in §6.

---

## 1. Novig (docs.novig.com, API v3)

The archived 2026-09 notes (`docs/archive/novig/API_VERIFICATION.md`) describe the old **NBX v2**
API (now under docs.novig.com/deprecated) and the old fee schedule; both are out of date.

### Authentication
- Signed requests: headers `Novig-Key-Id`, `Novig-Timestamp` (Unix ms, ±30 s),
  `Novig-Signature` (base64); scheme `NOVIG-V3`; canonical string of six LF-joined lines
  `NOVIG-V3 / ms / METHOD / path / canonical query / sha256(body)`; key algorithms **Ed25519**
  or **P-256** (DER). <https://docs.novig.com/api/signing.md>
- Key types: `management` (account writes, cannot place orders), `management::read`
  (read-only), `trading` (places/cancels on one subaccount), `trading::read` (read-only on one
  subaccount; WebSocket trade verbs return `SCOPE_INSUFFICIENT`). "Any key reads the catalog
  and market history." <https://docs.novig.com/api/api-keys.md>
- OAuth client credentials (`POST /nbx/v1/auth/emm-token`) survive only to bootstrap a
  management key ("v2 credentials"). <https://docs.novig.com/api/api-keys.md>
- **Unsigned public reads** (OpenAPI tag "Public": "The catalog reads without a signature,
  cached at the edge"): `GET /v3/public/catalog/events`, `/events/{id}`, `/catalog/markets`,
  `/markets/{id}`, `/markets/{id}/book`, `/markets/{id}/trades`, `/v3/public/types/{leagues,
  sports, markets, markets/live, event-statuses}`. Edge-throttled per IP (number not
  rendered); an edge block returns 403 HTML.
  <https://docs.novig.com/api-reference/spec-files/openapi-v3.json> (paths partially read),
  <https://docs.novig.com/api/errors.md>
- **Probed 2026-12-01 (no credentials):** `GET https://api.novig.com/v3/public/types/leagues` →
  200; `/v3/public/catalog/events?league=NBA` → 200; `/v3/public/catalog/markets?event=…` → 200;
  `/v3/public/catalog/markets/{id}/book?depth=3` → 200. Events with `status=FINAL` or `SETTLED`
  → `{"items":[]}`: settled events are not in the public catalog.

### Paths (production `https://api.novig.com`; paper/play-money `https://api.paper.novig.com`)
Events `GET /v3/(public/)catalog/events` (league, startsAfter, startsBefore, status, limit,
after); markets `GET /v3/(public/)catalog/markets?event={id}` (marketType, …); book
`GET /v3/(public/)catalog/markets/{id}/book?depth=1..20`; results `GET /v3/history/markets`,
`/v3/history/markets/{id}`, `/v3/history/events[/{id}]` (**signed only**). Pagination
`{"items":[…],"next":…}`, `limit` 1–5000. <https://docs.novig.com/api/catalog>

### Semantics
- Market types: `MONEY` (Home, Away), `SPREAD` (Home, Away), `TOTAL` (Over, Under),
  `TEAM_TOTAL`, `MONEYLINE_3_WAY_WIN` / `MONEYLINE_3_WAY_DRAW` (Yes/No binaries; "`No` isn't the
  other team"). <https://docs.novig.com/api/concepts/universe-model.md>
- **There is no outcome index**: "The `outcomes` array has no fixed order … Match each outcome
  by its `outcomeId`." The task's "MONEY 0 = home / 1 = away" does not hold. Outcomes carry a
  display `name` (team abbreviation, e.g. `POR`; `SEA +7.5`; `Over 39.5`) and a `subjectId`;
  the event `description` is `"Away @ Home"` (probed). Home/away must come from the event and
  participant IDs, never from array position.
- Lines: `strike` is a decimal string; "a spread's line is the home side's handicap" (probed:
  `SEA +7.5`, strike `7.5`, SEA home). Moneylines show `strike: "0"`. Spreads and totals come as
  full alternate ladders (probed NFL game: 26 spread and 25 total markets, all half-point).
- Events also carry `ids.sr` (Sportradar match ID) and `ids.oo` (probed).
- Market `voids`: `PUSH` (refund) or **`FMV`** (settle each outcome at a fair price); probed
  NBA moneyline: `"voids": "FMV"`. <https://docs.novig.com/api/catalog>

### Prices, quantities, ticks
- Price: decimal probability string, e.g. `"0.665"`. **Grid**: 0.001–0.050 step 0.001;
  0.055–0.945 step 0.005; 0.950–0.999 step 0.001. <https://docs.novig.com/api/concepts/money.md>
- **Quantity**: the docs conflict on naming (schema: "qty = number of contracts, a winning
  contract pays 1¢"; fees page: "qty is in minimal units, N = qty / 100 $1 contracts"), but
  both say **one qty unit = $0.01 of payout**, so `$1-payout contracts = qty / 100`. Probed
  books show qty like 25,000 (= 250 contracts, $250 payout). Minimum order size: not documented
  as a number (errors `ORDER_TOO_SMALL`, `QTY_OUT_OF_RANGE`). Fractional $1 contracts are
  therefore available down to $0.01 of payout.
- **Books are bids only**: "To buy an outcome, you cross the best bid on the other outcome, so
  the ask on an outcome is `1 − bid` on the other." Book shape
  `{"marketId", "seq", "orders": {"<outcomeId>": [{"orderId","price","qty"}…]}}`, best first
  (probed). <https://docs.novig.com/api-reference/catalog/get-the-order-book.md>

### Lifecycle
Event `status`: `OPEN_PREGAME`, `CLOSED_PREGAME`, `OPEN_INGAME`, `DELAYED`, `SETTLED`, `FINAL`,
`CANCELED`. Pregame = `OPEN_PREGAME`. Market `OPEN → CLOSED → SETTLED`; outcome `status`
`TBD | WIN | LOSS | PUSH | "<price>"` (FMV). <https://docs.novig.com/api/concepts/event-lifecycle.md>

### Fees
- Formula: `fee = c × P × (1 − P) × N` per fill, taker only (maker 0 pregame).
  <https://docs.novig.com/fees>, <https://docs.novig.com/api/concepts/fees.md>
- Coefficients: single-game market **pregame 0.03**, live 0.06; futures 0.06 (major US leagues)
  or 0.03; UFC futures 0. Read per market at runtime: `fee.preGame.coefficient` (probed `"0.03"`).
- **Discrepancy with the task's summary ("pregame taker 0")**: the changelog says "December 1,
  2026 … The December 1 fee schedule is now in effect"; the archived 2026-09 notes said "straight
  pregame fills uncharged". The pregame fee appears to have started **today**. The probed market
  also still shows a deprecated field `"charged": "WHEN_LIVE"`, which contradicts it.
- **Rounding conflict**: fees page "5 decimal places, half-up, no rounding up"; money.md and
  concepts/fees.md "rounds up". Unresolved.
- Parlays/RFQ: separate formula, out of scope.

### Settlement rules by league
Confirmed 2026-12-02 from the exchange's CFTC contract certifications (§9). Voids are FMV or
PUSH per market and are recorded as `unresolved`, never guessed.

### Trading surface (for the tripwire)
`POST /v3/orders`, `POST /v3/orders/batch`, `DELETE /v3/orders/{id}`, `DELETE /v3/orders/batch`,
`DELETE /v3/orders`; `POST|DELETE /v3/keys…`; `POST|PATCH /v3/account/subaccounts…` (incl.
`/transfer`); `POST /v3/echo`; WebSocket `GET /v3/ws` verbs `place`, `cancel`, `cancel_all`;
legacy `/nbx/v2/emm/orders/place|batch`, `DELETE emm/orders/*`, `emm/kill`,
`emm/strike-requests`; `POST /nbx/v1/auth/emm-token`; RFQ under `/rfq/…`.
<https://docs.novig.com/api/execution/orders>, <https://docs.novig.com/deprecated/api-reference/rest-api.md>

### Rate limits
Token buckets (`read` 1/request, `history` 4 + 1/100 rows); per-tier numbers did not render;
`GET /v3/limits` reports them for a key. Public routes: per-IP edge limit (number not shown).
<https://docs.novig.com/api/throttling.md>

## 2. ProphetX (docs.prophetx.co)

- **Market data needs a key.** "Send it as the `Authorization` header on every request. No
  `Bearer` prefix." Affiliate (market-data) keys: "Contact ProphetX's support team at
  hello@prophetexchange.com to be issued an affiliate API key." The Market Data API "is
  read-only" (four GET endpoints); whether the key itself is technically barred from trading is
  not documented. Trading keys are self-service for any KYC-approved account (access + secret →
  `POST /auth/login` → bearer token, 10 min). <https://docs.prophetx.co/docs/market-data-integration.md>,
  <https://docs.prophetx.co/docs/requesting-api-access.md>, <https://docs.prophetx.co/docs/getting-api-keys.md>
- Market data: base `https://cash.api.prophetx.co/partner`; `GET /affiliate/get_tournaments`,
  `/affiliate/get_sport_events`, `/{v}/affiliate/get_markets?event_id=`,
  `/{v}/affiliate/get_multiple_markets?event_ids=` (≤ 65). No separate order-book endpoint;
  depth is in each market's `selections`.
- Identifiers: `event_id` (int), market `id`, `outcome_id`, tradeable `strike_id` (string),
  `strike` (line; null on moneyline), `competitors[].side` home/away.
- **Price/size**: `price` is American odds. **Buy-only per outcome**: "Every outcome is its own
  independent, buy-only instrument … never a sell against the other." No back/lay. Size `value`
  = "the USD you can **stake** at `price` right now" (makers' liability converted to your side);
  doc example: `price −132, value 1387.08` → "stake up to $1,387.08 to win $1,050.82". So
  contracts = `S × D`, `D = 1/P`, matching the task's formula. Fees not included.
- Minimum stake: not documented (only `order_invalid_profit`: profit < 1 cent). Price ladder
  `GET /v4/mm/get_price_ladder` returns integers; units and increments not documented.
- Lifecycle: event `status` `not_started`, `live`, `suspended`, `ended`, `closed`,
  `cancelled`, `delayed`, `interrupted`, `postponed`, `abandoned`; get_sport_events returns
  only `live`/`not_started`. <https://docs.prophetx.co/docs/meaning-of-enums.md>
- **Results**: no settlement/results endpoint in the market-data API; results exist only as
  `winning_status` (`profit`, `loss`, `push`, `draw`, `no_result`, `tbd`, `manually_*`) on the
  trader's own orders (trading key). Announced but **delayed** settlement change: non-pushable
  markets (moneyline/spread/total) settle ties at $0.50 per contract and voids at FMV.
  <https://docs.prophetx.co/changelog/delayed-settlement-change-for-tievoid-markets-previously-announced-for-november-30-2026.md>
- **Fees**: two models (`commission`, `maker_taker`), set per account by ProphetX; **no rate is
  published** and "no endpoint to query your current rate". Charged per fill. The "2% of net
  winnings" figure is not on any official page read (help center returned 403). Close-position
  fees differ by model. <https://docs.prophetx.co/docs/fees.md>, <https://docs.prophetx.co/docs/positions.md>
- House rules (OT, soccer, tennis, voids): not documented in readable pages.
- Leagues documented: NFL (31), NBA (132), NHL (234), MLB (109) (+ KBO, preseason).
- Rate limit: 50 requests/s (error text); market-data limits not stated.
- Trading surface (tripwire): `POST /v4/mm/submit_order`, `submit_multiple_orders`,
  `cancel_order`, `cancel_multiple_orders`, `cancel_all_orders`, `cancel_orders_by_event`,
  `cancel_orders_by_market`, `quote_close_position`, `quote_close_multiple_positions`,
  `close_position`; `POST /auth/login`, `/auth/refresh`; WebSocket registration
  `POST /partner/v4/mm/websocket` (and `/pusher`); private channel event `orders`.

## 3. Kalshi at $1 (docs.kalshi.com)

- **Fractional contracts**: "Markets with fractional trading enabled accept fractional order
  sizes … minimum granularity is 0.01 contracts." Which markets are enabled is **not
  documented**, and the market object has no flag for it.
  <https://docs.kalshi.com/getting_started/fixed_point_migration.md>
- **Fee rounding**: per fill, "rounded up to the nearest $0.000001"; balances then align to
  $0.0001 (direct members) or **$0.01 (non-direct members)**; a fee accumulator per order may
  rebate the residue. <https://docs.kalshi.com/getting_started/fee_rounding.md>. The repo's
  `fee_per_contract` aligns to the cent (`balance_precision 0.01`), the conservative
  non-direct case, which reproduces the task's example ($0.04 for Q = 2 at 0.50).
- Proposed: **whole contracts** for Kalshi in the $1 strategy, `Q = floor(1 / ask)`, recording
  the actual stake (< $1), matching the live executor's $1 orders. Fractional Kalshi sizing would
  be a guess about an undocumented per-market flag.

## 4. Settlement rules compared with `nfr.sports.SETTLEMENT_POLICIES`

The repo's policy per league (Pinnacle-matched, Kalshi-reviewed): NFL/NBA/NCAAF/NCAAB
`INCLUDING_OVERTIME`, NHL `INCLUDING_OVERTIME_SHOOTOUT`, MLB `INCLUDING_EXTRA_INNINGS`, EPL/UCL
`REGULATION_ONLY`, tennis MONEY only; normal results yes/no; voids and exceptions
`unresolved`.

| Venue | OT / extra innings / shootout | Soccer regulation | Tennis retirement | Voids / postponements | Verdict |
| --- | --- | --- | --- | --- | --- |
| Novig | not documented | not documented | not documented | FMV or PUSH per market; `CANCELED` terminal | **excluded** until confirmed |
| ProphetX | not documented | not offered (documented) | not documented | tie $0.50 / void FMV (announced, delayed) | **excluded** until confirmed |

Per the task ("a venue/league whose rules aren't confirmed identical to Pinnacle's is excluded,
not guessed"), no Novig or ProphetX league is eligible to open paper trades yet.

## 5. Kalshi-specific code (what must be generalized without changing 2.5.0)

| Where | Kalshi assumption |
| --- | --- |
| `research/board_census.py` | Kalshi series/listing reads, `executable_ask` (YES ask / NO ask from the opposite bid), `dislocation_rows` (row keys `kalshi_ticker`, `kalshi_event_ticker`, `series_ticker`), census fee at `EVALUATION_STAKE` $10, multipliers per series, Kalshi request budget `kalshi_rest`, settlement reserve |
| `src/nfr/sports.py` | `proposals()` matches Pinnacle quotes to Kalshi markets (rule subjects, `occurrence_datetime` window), `ALIASES`, `SETTLEMENT_POLICIES` (Kalshi-reviewed) |
| `src/nfr/paper_demo.py` | `paper_key` (ticker+side+strategy+version), `venue_game_key` (Kalshi ticker stems), `_trade_ticker` via `MarketRow.venue_ticker`, settlement reads `client.market(ticker)` and Kalshi `result`/`settlement_ts`/scalar fields, `contract_side_for` |
| `src/nfr/services/record.py`, `pipeline.py` | persist rows with `kalshi_ticker` → `MarketRow.venue_ticker`, `venue="kalshi"` default |
| `src/nfr/live/executor.py` | mirrors only `strategy_id == "ssd-paper-ev"`: the new strategy is **never** mirrored to real money (will be pinned by a test) |
| `research/mapping_audit.py` | re-derives propositions from Kalshi `rules_primary` text and Kalshi raw `/markets` pages; PRICE check vs Kalshi YES mid |
| `src/nfr/fees.py`, `kalshi.fee_per_contract` | Kalshi quadratic fee and series/event multipliers |
| `nfr.services.closing_line` | per-trade CLV is venue-agnostic (Pinnacle entry vs close), but joins via Kalshi markets |

## 6. Owner decisions (2026-12-01) and what was built

* Novig key: the Kalshi pattern, a dedicated Novig key held **only by the executor**, used for
  GET reads of finalized results (`NovigSigner` refuses anything but GET).
* ProphetX: fixtures only (conversions and sizing tested); not wired into the runner.
* Kalshi at $1: whole contracts.
* `EXECUTION_MODE` stays `gated-live`; only tripwires were added.
* Discrepancies with the task brief: Novig's pregame taker fee is 0.03 since 2026-12-01 (not 0);
  ProphetX's 2% commission is not on any official page (kept as an unverified config value);
  in the brief's best-venue example ProphetX also has the best EV *per contract* (4.45c vs
  4.0c), so per-contract ranking would pick the same venue there; position-profit ranking
  differs where per-contract EVs tie (Kalshi $0.0800 vs Novig $0.0768 at 4.0c each), which is
  what the tests pin. Novig's Q is rounded down to 0.01 contract (1.92 at 0.52, $0.0768, vs the
  brief's unrounded $0.0769).

## 7. Original proposed plan

**Decisions needed from the owner first** (details in the chat summary):

1. Novig **results**: (a) read-only key (`trading::read` or `management::read`, which cannot
   place orders), (b) a dedicated unfunded Novig account's read key, (c) first try the public
   `GET /v3/public/catalog/markets/{id}` on a settled market (no key; unverified), or (d)
   observations only, no Novig settlement.
2. Novig **settlement rules and fees**: obtain the Ludlow Rulebook sports rules and confirm the
   0.03 pregame coefficient and rounding; until then Novig records observations only.
3. **ProphetX**: request an affiliate market-data key (read-only API, but no results endpoint
   and no published fees), or **defer ProphetX** (build the adapter against fixtures only).
4. **Kalshi $1 sizing**: whole contracts (recommended) or fractional.
5. **Execution mode**: the task says `EXECUTION_MODE == "paper"`; since v1.0.0 it is
   `"gated-live"` (Kalshi executor). Proposed reading: do not change it or the signer
   allow-list, only add tripwires; and the executor must never mirror the new strategy.

**Modules** (only after approval):

- `src/nfr/venues/{base,novig,prophetx}.py`: GET-only clients (Novig public routes, no signer
  unless decision 1a/1b; ProphetX affiliate key only if decision 3), raw capture to
  `data/raw/{novig,prophetx}_rest.jsonl` (added to `rotate_raw.sh`), normalizers to the census
  row shape (`ask`, `ask_size_contracts`, raw bid/ask, `venue`, `venue_ticker` = market/outcome
  IDs, `venue_event_id`). Any signer calls `nfr.safety.assert_read_only` first.
- `src/nfr/venues/matching.py`: exact matching (aliases, start window, market type, side,
  exact half-point line; doubleheader drop), Novig home/away from event description +
  participants, never array position.
- `research/board_census.py`: unchanged Kalshi path; a separate, gated `venue_rows()` step
  after Kalshi scoring reuses the cycle's Pinnacle quotes and `nfr.fair_value.estimate`
  (no extra Owls reads); per-venue request caps in `nfr.runner` limits (proposed Novig ≤ 30
  public reads/cycle, matched events only).
- `src/nfr/venue_fees.py` + `config/venue_fees.yaml`: per-venue schedule with `fee_verified`,
  `fee_reviewed_on`, source URL, version; unverified refuses entries.
- `src/nfr/paper_best.py`: `ssd-paper-ev-best` 1.1.0 ($10 since 2026-12-02, 1.0.0 was $1; whole Kalshi contracts, best venue
  by `Q × EV`, ties by liquidity then Kalshi > Novig > ProphetX, one per event across venues by
  `event_id` or any venue game key, 50 open, alternatives stored in a JSON column), reusing
  `assess_row` checks with a stake parameter defaulting to 2.5.0's $10 so 2.5.0 is untouched.
- Schema (additive): `demo_trades.venue`, `demo_trades.entry_alternatives` (JSON),
  `demo_trades.fee_basis`; `paper_key` unchanged for 2.5.0, venue-aware for the new strategy.
- Settlement: per-venue finalized result readers (Kalshi existing; Novig per decision 1;
  ProphetX per decision 3); ProphetX commission per confirmed schedule.
- API: `venue` and `strategy_id` query filters; defaults unchanged; regenerate OpenAPI/examples.
- `research/mapping_audit.py`: venue extension + midpoint sanity check.
- Tests: everything in the task's Step 8, with the venue-specific numbers taken from the
  verified schedules (e.g. the Novig EV example uses the official 0.03 pregame fee, not 0).
- Docs: PAPER_DEMO_CONTRACT, SAFETY (tripwires only; the owner checklist untouched),
  ARCHITECTURE, README, DECISION_LOG.

**Load estimates** (to confirm against fixtures): Novig public reads ≈ 1 events page per
league per cycle + markets for matched events only (≈ 5–20 calls/cycle, ≤ 1,200/hour); raw
capture of matched books only ≈ 5–15 KB per book → roughly 20–60 MB/hour before gzip
(~1–3 MB/hour after rotation). ProphetX: none until a key exists. Owls: unchanged (asserted by
test).

## 8. ProphetX feasibility check with a trading key (2026-12-02)

Owner's self-serve Trading API key, stored at `secrets/live/prophetx.json` (executor-only
mount). Checks were one login (`POST /partner/auth/login`, a session, not an order) and GET reads,
run from inside the executor container at <= 1 request/second. No order route was called.

**Measured**
- Rate limit: the key answers `429 ... please send only 1 requests/second`. Docs: the default
  tier for self-serve keys is "1 request/second on almost every endpoint", batch order endpoints
  disabled; the next tier is 10 RPS on order/history endpoints, granted after "at least 500 placed
  orders spread across 24+ hours" in the sandbox and a review (marketmaking@prophetexchange.com).
- Data cost: 13 GETs read the full pregame slates of NFL (14 events, 2,514 markets), NBA (4),
  NHL (3), College Football (19) and Premier League (19) via `get_multiple_markets` (<= 50 events
  per call). A paper cycle needs ~2 reads per league, ~10-12 s at 1 RPS: feasible. WebSocket
  event channels (`v2.market_selections`, cap ~400 channels per socket) would remove polling.
- Depth at the best price (USD stake available): median $397 NFL, $83 NBA, $185 NHL, $252 CFB,
  $201 EPL; a $1 position is negligible. Minimum order $1 (docs).
- Price ladder: 555 integer American prices, every 1 between -101..-130 and +100..+130, up to
  +/-25000.
- Active tournaments: 45 (NFL, NBA, NHL, College Football, College Basketball, Premier League and
  22 other soccer leagues, tennis, UFC...). MLB/UCL/ATP/WTA not active today.
- Fee-adjusted prices: **absent** from the trading API (`adjusted_price` null); the affiliate
  market-data API that carries them returned 401 to the trading key.
- Account history: 0 trades, 0 COMMISSION/FEE wallet transactions.

**Documented (docs.prophetx.co)**
- Fees: `commission` or `maker_taker`, per account, no rate endpoint. The reconciliation page
  gives the **default**: commission "charged at settlement as a percentage (default 2%) of net
  proceeds per market", "no fee at all if the market nets to zero or a loss", "platform
  defaults; a specific account can differ". This matches the config's
  `commission_on_net_winnings` 0.02 if the account is on the default.
- Results: **no public result feed**. Winners appear only on one's own orders
  (`winning_status`); market and sport-event payloads carry no winner; ended events are unlisted.
- House rules (overtime, soccer regulation, tennis retirements): not documented. Announced but
  delayed: ties at $0.50 and voids at fair value on non-pushable markets.
- Terms of Use v1.0 (2026-06-10) 3.5: programmatic trading "via the ProphetX API ... is
  available to all Users"; 2.5.8 bars users to "scrape, build databases or otherwise create
  permanent copies of any content derived from the Service", which bears on storing ProphetX
  prices in the research store.

## 9. Settlement rules, API limits and paper status (2026-12-02)

### Settlement rules, from the venues' CFTC filings

| League | Novig (Ludlow Exchange) | ProphetX | Kalshi / `nfr.sports` |
| --- | --- | --- | --- |
| NFL | full game incl. OT; tie $0.50 each | incl. OT; tie voids the moneyline | INCLUDING_OVERTIME |
| NBA | full game incl. OT | incl. OT | INCLUDING_OVERTIME |
| NHL | incl. OT; shootout +1 goal to the winner (all contracts) | regulation, OT and shootout; +1 goal to the shootout winner | INCLUDING_OVERTIME |
| NCAAF | full game incl. OT | incl. OT | INCLUDING_OVERTIME |
| NCAAB | full game incl. OT (NCAAM-*-3.0) | incl. OT (NCAA D-I Men's Basketball) | INCLUDING_OVERTIME |
| MLB | full game incl. extra innings | filing not read | INCLUDING_EXTRA_INNINGS |
| ATP/WTA | retirement after the start: the advancing player wins | filing not read | MONEY only |
| EPL/UCL | 90 min + stoppage; extra time and penalties excluded | 90 min + stoppage (soccer filing) | REGULATION_ONLY |

Sources: Novig `https://ludlow-filings.s3.us-east-1.amazonaws.com/<LEAGUE>-{winner,spread,total}-anchor-*.pdf`;
ProphetX `https://www.prophetx.co/lobby/t-c/filings`: NFL Mainline (Jul 14 2026), NBA Mainline
(Jul 9), NHL Mainlines (Jun 12; moneyline/team-total amendment effective Nov 30), NCAA Football
Moneyline/Spread/Total (Aug 13), NCAA D-I Men's Basketball Moneyline/Spread/Total (Oct 16),
Soccer Mainlines (Jun 12). `config/venue_fees.yaml` lists the confirmed leagues per venue.
ProphetX NFL moneyline is refused (a tie voids it, and the Kalshi contract it settles from
cannot show a tie).

### API limits

- **Novig**: public catalog reads are served through CloudFront with `cache-control: public,
  max-age=15`; no rate-limit headers and no published number. Measured in production
  (2026-12-02): `429 RATE_LIMIT_EXCEEDED` after ~8 requests within ~0.2 s. Reads are now spaced
  0.5 s apart (`nfr.venues.novig.MIN_REQUEST_SPACING_SECONDS`) and the first 429 ends Novig
  reads for that cycle. We cap ourselves at 20 reads per cycle (7,200 per 6 h budget line), at
  most 4 events and 24 books per cycle: about 10 s per cycle.
- **ProphetX**: 1 request/second per key across endpoints (measured `429`; 2026-12-05: two endpoints
  each paced 1.1 s on its own both got 429s while sharing the key), batch disabled; next tier
  10 RPS after 500+ sandbox orders and a review. A full pregame snapshot of NFL, NBA, NHL, CFB
  and CBB is about 7-12 GETs (`get_sport_events` + `get_multiple_markets`, <= 50 events each),
  i.e. 8-14 s at 1.1 s spacing; refreshing every 30 s stays well inside the limit.

### Results sources (measured 2026-12-02)

- Novig: `GET /v3/public/catalog/markets/{id}` answered `404` for three NBA moneylines once
  their games went `FINAL`, and the event's market list came back empty; only the signed
  history route (Novig key, not installed) serves settled records. Positions therefore settle
  from the equivalent Kalshi contract (`nfr.paper_best.settle_from_kalshi_equivalent`).
- ProphetX: the owner's three $1 fills settled with `COMMISSION` wallet entries of $0.01 (one
  market held on both sides: +$1.60 and -$1.00, net $0.60) and $0.02 (net $0.97): 2% of net
  winnings per market, rounded to the cent, fee 0 at the fill.

### ProphetX paper trading (enabled 2026-12-02, owner: "Allow ProphetX prices")

The executor runs `nfr.venues.prophetx.ProphetXReader` beside its trading loop: one session
login and GETs of three read endpoints (tournaments, sport events, multiple markets), 1.1 s
apart, every 30 s, writing `derived/prophetx_snapshot.json` (market data only). The runner's
census reads it (`--venues novig,prophetx`), ignoring a snapshot older than 90 s. The login is
the only non-GET call besides Kalshi's create order, pinned in `tests/test_safety.py`; the
owner's rule "strictly prohibit adding funds" is a tripwire there too (no deposit, withdrawal,
transfer, funding, payment, wallet or cashier route string on any venue). `PROPHETX_PAPER_PRICES=0`
in `.env` turns the reader off.

### Team names (2026-12-02)

NFL, NBA and NHL names are identical on Pinnacle, Novig and ProphetX. College names are not:
Pinnacle adds mascots ("Utah Utes"), both venues list the school ("Utah", "Miami Florida",
"Connecticut"). `nfr.venues.team_names` is the reviewed exact table (verified against the
venues' listings, plus inferred entries that can only ever match their own school); prefix
matching was rejected because it pairs different schools (Louisiana-Monroe -> "Louisiana",
Virginia Tech -> "Virginia", New Mexico State -> "New Mexico"). On that day's slate 5/5
Pinnacle NCAAF games matched Novig. Owls' Pinnacle NCAAB feed was empty (`available: false`).

### Novig prices without book reads

Each market listing carries every outcome's best bid and its quantity, equal to the book's top
level (checked against `/book` 2026-12-02), so the census builds asks from the listing: an events
page per league plus three market-type pages per matched event, no per-market book reads.
