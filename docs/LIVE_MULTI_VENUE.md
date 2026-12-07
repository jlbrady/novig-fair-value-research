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

### Book switches (website, owner request 2026-12-03)

The Live page has one switch per book: Kalshi, Novig, ProphetX. Real money goes only to books
that are **switched on there, allowed on the server (`LIVE_VENUES`) and have a working key**;
among those, each signal goes to the one with the best expected profit at the live size.
Switching a book on asks for the site password (like turning real money on); switching one off
never does. The switches are stored apart from the main switch (`live_state` key `books`), so
turning real money on or off never changes them, and every change is in the control log
(`book_on` / `book_off`). Before anyone touches them: Kalshi only. With the server on the
Kalshi-only strategy (`LIVE_MIRROR_STRATEGY` unset), only the Kalshi switch matters. A book
switched off while an order is being prepared gets nothing.

## What it does

It mirrors the best-venue paper strategy `ssd-paper-ev-best` (`nfr.paper_best`), which already
compares Kalshi, Novig and ProphetX for each signal. `nfr.live.multi_venue` handles each new
paper trade:

1. **Options.** It takes the paper trade's venue plus the other venues' qualified candidates
   for the **same bet** (`entry_alternatives`, which record the outcome id, American price,
   Kalshi equivalent and quote age each venue needs). Same bet means the same side, the same
   market type and the same line: an Under 219.5 never stands in for an Under 221.5, and a
   spread never stands in for a moneyline (review fix 2026-12-03; before it, side alone was
   compared).
2. **Best +EV at the live size.** It re-prices every option at the live size, $10 (`limits.LIVE_STAKE`), using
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
   - $10 per order (`LIVE_STAKE`) and 50 open positions.
   - **One position per game.** Every option carries its Kalshi game key, so a Kalshi
     position blocks a Novig or ProphetX one on the same game.
   - $100 realized daily loss.
   - Expected profit at least 0.5¢ per contract after fees at the live price and size
     (`LIVE_MIN_EV_PER_CONTRACT`, owner 2026-12-07; was any amount above zero).
   - No event starting more than 3 days ahead (`LIVE_MAX_TIME_TO_START`, owner rule
     2026-12-07; the paper strategies apply the same window).
   - One order in flight on any venue.

   Kalshi also keeps its balance and exchange-shard check; ProphetX's balance is read before
   sending. **A book short of funds passes the bet to the next qualifying one** (owner request
   2026-12-07), exactly like a moved price: same bet, positive EV after fees, never a worse
   price. Novig's trading key reads no balance, so Novig is judged by its trading subaccount as
   last read for the Live page (once a minute, below; trusted while under 5 min old) less the
   stakes sent to Novig since. Without a recent read the order is sent as before, and a Novig
   refusal for insufficient balance pauses Novig for 30 min (shown on the Live page; not an
   order error); that one bet is not re-sent elsewhere, because each paper trade gets one
   real order. A balance that cannot be read is a skip, never a fallback. If every qualifying
   book is short or moved, nothing is sent and the skip lists each book's reason.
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
   - **Unclear orders are looked up automatically.** Every order carries an id we choose
     (Novig `clientId`, ProphetX `external_id`). The engine lists the account's orders
     (Novig `GET /v3/orders?outcome=&status=` for each final status, then its fills; ProphetX
     `get_order_history` since the send) and matches that id. Found: the order is confirmed
     like any other (fill, fee, position). Not found within 120 s (Novig) / 300 s (ProphetX,
     whose reporting copy can lag tens of seconds): nothing was placed, `no_fill`. Real money
     stays off until the owner turns it back on.
   - **Novig location check.** Novig refuses orders (HTTP 451) when the key holder's phone
     hasn't geolocated within 3 days. The engine then pauses Novig for 30 min; Kalshi and
     ProphetX keep trading. It is never counted toward the 3-errors automatic stop. The Live
     page shows a banner saying the location check is the cause and what to do (open the
     Novig app on the phone, no VPN), plus when it last failed.
   - **Key refused.** A Novig 401 on the order is a key refusal (nothing placed): `rejected`
     and disarm, never `unknown`. A ProphetX login failure before the send is a refusal
     (nothing sent). An unclear order whose lookup keeps failing stays `unknown` and blocking,
     and says so on the order.
   - **A build failure** (an order that cannot be formed) is a skip: nothing sent, not an
     order error.
7. **Fees as charged.** A Novig fill is recorded from Novig's own fill records (cost and fee
   actually charged). A fee more than $0.01 above the model (`config/venue_fees.yaml`)
   disarms. ProphetX charges 2% of net winnings per market at settlement (docs,
   "Reconciliation, Settlement, and Edge Cases", and the owner's fills); the order's `fee`
   is used when ProphetX reports it.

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
- **One subaccount read (owner request 2026-12-03).** `nfr.safety.NOVIG_SUBACCOUNT_BALANCE_PATH`
  is the only Novig subaccount route the build can sign: a `GET` of one subaccount's balance,
  addressed by `NOVIG_TRADE_KEY_ID` (a lowercase UUID). The executor's balance task reads it
  once a minute with the management key (Novig: "any" key may read it) for the Live page's
  Novig card. Both Novig signers refuse any other subaccount path (list, open, label, keys,
  fund, transfer) and any percent-encoded path (`assert_novig_read`); `tests/test_safety.py`
  pins the route, the guard and its one caller, `NovigClient.subaccount_balance`.
- `limits.check_stake_order`: ProphetX takes a USD stake, not whole contracts, so it gets the
  same caps as `check_order` (stake ≤ `LIVE_STAKE`, positions, per game, daily loss, balance). No
  existing limit changed.
- The Kalshi executor now reconciles and settles only Kalshi rows. `live_orders.venue` NULL
  means Kalshi; the column was added by an additive migration.
- The ProphetX trader reuses the paper reader's session (`ProphetXReader.bearer`), so the
  account still has one login call site.

## Settlement

Open Novig/ProphetX positions settle from the venue's own record. This runs every executor
cycle, and only after the scheduled start. Each ProphetX position is asked about at most every
5 minutes (`PROPHETX_SETTLE_EVERY`, owner request 2026-12-05): asked every 5 s cycle, these reads
used most of the key's one request a second and pushed the price reads into 429s.

ProphetX limits the key to one request a second across all endpoints. The price reader and the
trader share one pacer (`nfr.venues.prophetx.KeyPacer`); an order, its balance check and its
confirmation reads go ahead of queued routine reads. After a 429 the price snapshot is retried
in 2, 4, 8 ... s (at most 30 s), instead of always 30 s, which let the snapshot exceed the 30 s
live gate and took ProphetX out of best-venue selection.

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

**Re-grades.** A venue can change a result after settling (a stat correction, a void): Novig
marks the position `resettled`; ProphetX resettles through the same pipeline and rewrites the
order's `winning_status`/`profit` in place. Settled Novig/ProphetX positions are re-read every
6 h for 7 days. A changed result is recorded as a correction (old and new result, payout and
P&L in `venue_response.corrections`, a note on the order, a "Re-graded" mark on the Live page).
The position keeps its settlement day; the correction's change (new P&L minus old) counts
toward the daily loss limit on the day of the re-grade, so a +$0.80 win re-graded to a −$1.00
loss counts −$1.80 that day. Kalshi settlement is unchanged.

## Before it can go live

Built and tested (no real order sent): best-venue selection, the three order clients,
confirmation, unclear-order lookup, fees as charged, settlement, re-grades, the Live page
(website PR #31: per-book status, Book column, re-grade marks).

**ProphetX doc questions, now answered** by ProphetX's "Direct Link: Reconciliation,
Settlement, and Edge Cases" (updated 2026-11-17): a partly filled fill-or-kill order *keeps*
its fills (`quantity` is rewritten to the filled stake, `open_quantity` 0, status `open`),
which is what the engine reads; commission is 2% of net proceeds **per market at
settlement**, rounded half-up to the cent, as the owner's fills showed.

Owner steps (the code never creates keys and never moves money):

1. **Novig trading key.** Run `~/novig_trading_key_setup.py` on your own computer with the
   management key: it opens a subaccount, writes the new trading key file locally and prints
   `NOVIG_TRADE_KEY_ID`. Fund the subaccount yourself.
2. **Server.** Copy the key to `secrets/live/novig-trade.pem` (same owner and mode as the
   Kalshi trade key); in `.env` set `NOVIG_TRADE_KEY_ID`, `LIVE_MIRROR_STRATEGY=ssd-paper-ev-best`
   and `LIVE_VENUES=kalshi,novig,prophetx`; recreate the executor. The Live page's Books section
   then shows each book as "Real money" (or why not).
3. **Arm** from the website. Open the Novig app on your phone at least every 3 days.
4. **Watch the first order on each book** (Live page and the venue's app): Novig's fee as
   charged and position size; ProphetX's price on the ladder and the stake. The engine checks
   these itself and disarms on a mismatch.
