# Multi-venue live trading (Kalshi + Novig + ProphetX): built, NOT live

Owner request (2026-12-02): "begin the work to implement live real money trading using all 3
prediction market platforms with the logic of selecting the market with the best +EV if
multiple platforms show positive ev signals. Do not go live to production with this yet."

**Status: code and tests only.** Nothing in `nfr.live.executor.serve` constructs the
multi-venue engine. Production still mirrors only the Kalshi strategy `ssd-paper-ev`, at $1,
behind the same gates as before. `LIVE_VENUES` is unset in production, which means Kalshi only.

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

## Before it can go live (blockers)

1. **Settlement of Novig and ProphetX live positions** is not built. Without it, positions
   never close, so the 50-position cap fills and the daily-loss limit never sees a realized
   loss. Planned approach:
   - Novig: signed market history read.
   - ProphetX: `winning_status` on the order, plus commission from `get_order`'s `fee`.
   - Both checked against the Kalshi equivalent.
2. **Wiring.** `serve` would need to construct `MultiVenueExecutor` (behind a new switch,
   e.g. `LIVE_MIRROR_STRATEGY=ssd-paper-ev-best`), run its `reconcile` each cycle, and report
   it in the heartbeat, `live-status` and the website.
3. **Resolving `unknown` Novig/ProphetX orders.** There is no automatic lookup yet. Novig has
   no lookup by `clientId`, and ProphetX history has no `external_id` filter. Today an unknown
   order stays blocking until the owner checks the venue account.
4. **Credentials (owner actions only, never the assistant):**
   - Novig: the installed key is a **management** key, which cannot place orders. A Novig
     **trading** key bound to a funded subaccount is needed, mounted for the executor only,
     with compose credential blanking extended for it.
   - ProphetX: the existing executor-only key.
   - Funding is the owner's: the code never moves money ("strictly prohibit adding funds").
5. **Unverified against the live venues.** The order formats come from the public docs (read
   2026-12-02), not from a real order. Points to confirm on the first small order of each
   venue:
   - Novig: the IOC answer timing, the fee as charged, and how fills appear in positions.
   - ProphetX:
     - the ladder: the American price must be on it;
     - `quantity` as stake;
     - fill-or-kill partials: the docs disagree on whether they are kept;
     - commission rounding;
     - the token-lifetime conflict (10 vs 20 min);
     - the minimum stake: undocumented; $1 per the owner's earlier account review.
6. **Owner go-live:** set `LIVE_VENUES` on the server and arm from the website, as today.
