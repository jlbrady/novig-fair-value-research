# Multi-venue live trading (Kalshi + Novig + ProphetX): built, NOT live

Owner request (2026-12-02): "begin the work to implement live real money trading using all 3
prediction market platforms with the logic of selecting the market with the best +EV if
multiple platforms show positive ev signals. Do not go live to production with this yet."

**Status: built and wired, switched off.** The executor runs the multi-venue engine only when
the owner's server `.env` sets `LIVE_MIRROR_STRATEGY=ssd-paper-ev-best`. Without that setting,
it mirrors only the Kalshi strategy `ssd-paper-ev` at $1, exactly as before. Even with it set,
`LIVE_VENUES` unset means Kalshi only, and nothing trades until the existing server switch
and the website arm switch are both on.

## Switches (all on the server, owner only)

| Setting | Off (default) | On |
|---|---|---|
| `LIVE_EXECUTION_ENABLED` | no real orders at all | `1` |
| website arm switch | disarmed | owner arms with the site password |
| `LIVE_MIRROR_STRATEGY` | mirror `ssd-paper-ev` (Kalshi) | `ssd-paper-ev-best` |
| `LIVE_VENUES` | `kalshi` only | e.g. `kalshi,novig,prophetx` |
| Novig trading key | Novig has no client | `NOVIG_TRADE_KEY_ID` in `.env`, file at `secrets/live/novig-trade.pem` |

The api and runner containers get all of these blanked (`docker-compose.backend.yml`,
`tests/test_safety.py`).

## What it does

It mirrors the best-venue paper strategy `ssd-paper-ev-best` (`nfr.paper_best`), which already
compares Kalshi, Novig and ProphetX for each signal. `nfr.live.multi_venue` handles each new
paper trade:

1. **Options.** It takes the paper trade's venue plus the other venues' qualified candidates
   for the **same outcome** (`entry_alternatives`, which now record the outcome id, American
   price and Kalshi equivalent each venue needs).
2. **Best +EV at the live size.** It re-prices every option at $1 (`limits.LIVE_STAKE`), using
   that venue's fee at that size:
   - Kalshi: whole contracts, with the fee rounded up to the cent per order.
   - Novig: whole $1 contracts, fee 0.03·P(1−P)·N rounded up to $0.00001.
   - ProphetX: a $1 stake. The fee is 2% of net winnings, rounded to the cent and charged
     only on a win.

   It drops options on venues not enabled for real money and options whose live EV is not
   positive. It ranks the rest by **expected profit per position**, then displayed liquidity,
   then Kalshi > Novig > ProphetX.
3. **Pre-send check, never chase.** It re-reads the best option's book (Kalshi, Novig). If the
   price is gone, it tries the next-best option. If every option is gone, it sends nothing.
   ProphetX is not re-read: its endpoints allow 1 req/s, and its fill-or-kill limit at the
   paper price cannot fill worse. Its paper quote must be at most 30 s old.
4. **One risk book across venues.** The existing limits, unchanged:
   - $1 per order and 50 open positions.
   - **One position per game.** Every option carries its Kalshi game key, so a Kalshi
     position blocks a Novig or ProphetX one on the same game.
   - $100 realized daily loss.
   - One order in flight on any venue.

   Kalshi also keeps its balance and exchange-shard check.
5. **One order, no resting.**

   | Venue | Order | Time in force | Answer |
   |---|---|---|---|
   | Kalshi | `KalshiTrader.create_order` (existing) | IOC | fill in the response |
   | Novig | `NovigTrader.create_order`, `POST /v3/orders` | `IOC` | `201 {orderId}`; read the order until `remaining` is final |
   | ProphetX | `ProphetXTrader.create_order`, `POST /partner/v4/mm/submit_order` | `fillOrKill` | `inactive`; read the order until `open_quantity` is 0, `canceled` or `invalid` |

   Nothing can rest, so no cancel route exists or is needed.
6. **Errors.** A venue refusal (an explicit code) is recorded as `rejected`. Anything ambiguous
   (timeout, 5xx, an answer without an order id) is recorded as `unknown` and **disarms**. It
   is never resent: on Novig a replayed POST places a second order, and `clientId` is not an
   idempotency key. Key/scope refusals disarm. An accepted order whose outcome can't be read
   stays `acknowledged`, blocks all trading, and disarms after 120 s.

## Safety changes (owner-requested, scoped)

- `nfr.safety`:
  - `VENUE_ORDER_WRITES` holds exactly the two order-create routes above.
  - `assert_venue_write` refuses every other method or path, including cancel, batch, key,
    subaccount and close-position routes.
  - `live_venues()` reads `LIVE_VENUES` (comma-separated). Unset means `{"kalshi"}`, and
    unknown names are ignored.
- `tests/test_safety.py`:
  - The write-call-site list adds exactly the two new lines.
  - The Novig/ProphetX route tripwire allows only the two path constants in `nfr/safety.py`.
  - New tests pin each new client to one write inside `create_order`, with IOC / fill-or-kill
    only.
  - All other guards are unchanged: no funds routes, no websocket order verbs, the Kalshi
    signer's single write, and the ProphetX reader's login + three reads.
- `limits.check_stake_order`: ProphetX takes a USD stake, not whole contracts, so it gets the
  same caps as `check_order` (stake ≤ $1, positions, per game, daily loss, balance). No
  existing limit changed.
- The Kalshi executor now reconciles and settles only Kalshi rows. `live_orders.venue` NULL
  means Kalshi; the column was added by an additive migration.
- The ProphetX trader reuses the paper reader's session (`ProphetXReader.bearer`), so the
  account still has one login call site.

## Settlement

Open Novig/ProphetX positions settle from the venue's own record. This runs every 60 s, and
only after the scheduled start:

- **Novig:** `GET /v3/history/markets/{id}`, signed with the trading key; any key may read it.
  - `WIN` pays $1 per contract, `LOSS` pays $0.
  - `PUSH` refunds the fill cost: the docs say it "refunds every fill at its cost".
  - A decimal grade is fair-market value: that price × $1.
  - `TBD` or an unsettled market is pending.
  - Anything else is flagged, never guessed.
- **ProphetX:** `get_order`'s `winning_status`, once `status` is `settled`, `closed` or
  `manually_settled`.
  - `profit`/`manually_won` returns the stake plus winnings. Commission is the order's own
    `fee`, or 2% of net winnings rounded to the cent when the order reports none.
  - `loss`/`manually_lost` returns nothing.
  - `push`/`draw`/`no_result` returns the stake.
  - A `void` order is refunded.

Realized P&L (`payout − fill cost − fees`) is counted toward the shared $100 daily loss limit.
If a venue still hasn't settled a position 48 h after the start, it is flagged once and stays
**open**, still counted against the limits: real money may still be at stake.

A Novig fill counts only once the subaccount's position shows it, just as Kalshi fills are
checked. If the position doesn't show it, the engine disarms.

## Before it can go live

1. **Owner credentials:** a Novig **trading** key on a funded subaccount. The installed key is
   a management key and cannot place orders. ProphetX uses the existing executor-only key.
   Funding is the owner's: the code never moves money.
2. **Resolving `unknown` orders** is manual. Novig has no lookup by `clientId`, and ProphetX
   history has no `external_id` filter. An unknown order disarms and blocks trading until
   the owner checks the venue account and resolves the row.
3. **Website:** the heartbeat already reports `mirror_strategy` and `multi_venue` (enabled
   venues, missing clients, counters, last error). The live-trading page doesn't show them
   yet, and orders don't show their venue there.
4. **Unverified against the live venues.** The order formats and settlement fields come from
   the public docs (read 2026-12-02), not from a real order. On the first small order of each
   venue, confirm:
   - **Novig:** the IOC answer timing, the fee as charged, the position quantity unit, and
     the history grade.
   - **ProphetX:**
     - the American price is on the ladder;
     - `quantity` is the stake;
     - fill-or-kill partials: the docs disagree on whether they are kept;
     - `fee` and commission at settlement: the docs disagree between per fill and per market
       at settlement;
     - `winning_status` finality: re-settlements are possible;
     - token lifetime: 10 vs 20 min.
5. **Re-settlement:** both venues can re-grade a settled market (Novig remediation, ProphetX
   corrections). The engine settles once and doesn't re-read settled positions.
6. **Owner go-live:** in `.env` set `LIVE_MIRROR_STRATEGY=ssd-paper-ev-best` and `LIVE_VENUES`,
   install the Novig trading key, deploy, then arm from the website.
