# Paper demo contract v1.1

Status: agreed 2026-11-13 for the official SillySportsDash paper-trading demo.

This is an additive extension to the frozen v1 read contract. Existing fields and endpoint
semantics do not change. The backend remains the only owner of opportunity qualification,
trade sizing, execution assumptions, settlement and P&L.

## Safety boundary

- Every position is simulated and must expose `is_simulated: true`.
- There is no order, cancellation or withdrawal endpoint.
- An observed quote is not evidence of a fill. Automated demo entries use
  `execution_assumption = "assumed_taker_fill_at_observed_ask"`.
- Eligible entries require live data, a valid and fresh source, an executable ask with
  sufficient displayed liquidity, verified fee inputs, positive net EV, a future event and no
  prior entry for the same venue contract, selection and strategy version.
- Missing, stale, ambiguous or exceptional settlement remains unresolved. It is never mapped to
  win, loss, push or void without authoritative venue evidence.

## Strategy `ssd-paper-ev` (current version `2.5.0`)

Owner decision, 2026-11-14: enter whenever the trade is strictly profitable in expectation
after the real fee. There is no allowance stack.

- fixed simulated stake: `$10.00` per position; quantity `stake / observed_ask`;
- entry: observed Kalshi ask, labelled as an assumed taker fill;
- fee: Kalshi's per-order fee `ceil_to_cent(0.07 × M × Q × P × (1−P))` at that quantity `Q`,
  where `M` is the series multiplier (census scoring `v2-strict-ev`; rows scored under v1 used a
  1-contract fee and are refused);
- **expected profit per contract = robust fair probability − ask − fee; it must be strictly
  > 0**. The robust fair probability is the least favourable of the proportional, power and
  Shin de-vigs of Pinnacle's price (census scoring `v3-robust-devig`): two-way, or for a soccer
  result all three outcomes de-vigged together (see "Soccer three-way results" below). A trade
  qualifies only if it is profitable whichever standard method is right;
- the source reference must be valid, at most 120 seconds old and scored after receipt;
- the event must not have started, and the market must not be in-play;
- displayed size at the ask must cover the full quantity;
- at most one open position per event, counted across versions. The event is matched by stored
  event identity *or* by the Kalshi game ticker (the ticker part shared by its moneyline, spread
  and total series), so a provider start-time change cannot open a second position on the same
  game. When several lines on an event qualify in one scan, the highest expected profit is
  taken first;
- at most 50 open positions, not counting positions marked unresolved (their market never
  finalized); one position per `(venue_ticker, selection, strategy_version)`;
- each trade records `entry_line_source` (`main` or `alternate` Pinnacle line) and
  `entry_observation_id`.

The census still reports `allowance_adjusted_edge` (expected profit minus the 4¢ stack of
uncertainty, latency, adverse selection and model risk) as a diagnostic. The
`/evaluation/closing-line` report and settled results decide whether the small edges are
real.

Version history: `ssd-paper-ev-v1` `1.0.0` (2026-11-13) required net edge after fee *and*
allowances ≥ 0.5¢ with 20 open. `1.1.0` (2026-11-14) added the per-event cap. Neither opened a
live position. `ssd-paper-ev` `2.0.0` (2026-11-14) applied the strict-profit rule with
proportional de-vig only. It opened 27 positions in its first hour, nearly all 8–28¢ longshots
whose edge disappeared under power or Shin de-vig (the favourite–longshot bias of proportional
de-vig). Those trades keep version `2.0.0` and settle normally, which makes them a measured
control group. `2.1.0` (2026-11-14) adds the robust de-vig.

`2.2.0` (2026-11-14) subtracts an adverse-drift haircut of 0.5¢ (`PAPER_ADVERSE_DRIFT`) from
the fair probability: expected profit = robust fair − 0.5¢ − ask − fee, and must be above
zero. Evidence, from the closing-line report over the first 38 closed events: after a side is
flagged, Pinnacle's fair value moved against it by 0.49¢ ± 0.21¢ per contract (0.65¢ ±
0.26¢ excluding alternate lines); candidates with under 0.5¢ of net edge had a closing-line
value of +0.02¢ ± 0.16¢, i.e. none. The haircut is an estimate and should be re-measured as
more events close; it is a cost in the profit calculation, not an arbitrary threshold.

`2.3.0` (2026-11-14, owner decision) sets the haircut back to zero. The 0.5¢ estimate came
mostly from candidates priced before the withdrawn-line fix (`32e91c7`); on post-fix data
(6 events) the fair value moved +0.09¢ toward the entry, which is noise. The haircut returns
only if `/api/v1/evaluation/closing-line?entered_after=2026-11-15T00:22:00Z` shows a
significant adverse move.

`2.4.0` (2026-11-16) is an integrity release from the 2026-11-16 bug hunt; the profit rule is
unchanged. A Pinnacle market that pairs with more than one Kalshi event in the start window is
dropped (an MLB doubleheader could price game 1's in-play contract from game 2's odds); the
per-event cap also matches the Kalshi game ticker; unresolved positions no longer hold the
50-position cap.

`2.5.0` (2026-12-01, owner request) adds EPL and UCL match results and Asian-handicap spreads
(goal totals were already supported) with main and alternate lines; the profit rule, stake and
caps are unchanged. Report soccer results separately by league and version: the sample starts
empty.

### Soccer three-way results (`nfr.three_way`, since 2.5.0)

Pinnacle prices a soccer result as one market of three outcomes (home, draw, away); Kalshi lists
the match as three binary contracts in one event (`KXEPLGAME-26DEC13ARSBOU-ARS`, `-BOU`, `-TIE`).
Both settle on the result after 90 minutes plus stoppage time, excluding extra time and
penalties (Kalshi rules read 2026-12-01; Pinnacle's 1X2 is regulation time).

- The three outcomes are de-vigged jointly under each method (proportional, and the n-outcome
  power and Shin forms), so each method's three probabilities sum to 1.
- Each contract has two sides. `HOME`, `AWAY`, `DRAW` buy YES on that outcome's contract at
  `p(outcome)`. `NOT_HOME`, `NOT_AWAY`, `NOT_DRAW` buy NO on it: NO on "Arsenal wins" pays if the
  match is drawn **or** the other team wins, so its fair value is `1 − p(outcome)`. Unlike a
  two-way market, NO is never "the other team".
- The robust fair value of a side is the least favourable method *for that side*, so for a NO
  side it is `min over methods of (1 − p_method(outcome))`. The rule is then the same as every
  other league: robust fair − ask − fee > 0, with the fee at the real quantity.
- A Kalshi event is matched only when it holds exactly three contracts: one whose rule subject
  is the home team, one the away team, and "Tie is the result", each rule naming this match
  (exact names or the `ALIASES` table; no fuzzy matching). A Pinnacle 1X2 missing its draw quote
  is rejected, never priced as two-way. Kalshi records soccer occurrence as kickoff + 3 h (27 of
  27 November matches), inside the existing ±6 h start window.
- The one-position-per-event cap spans all three contracts of a match (they share the Kalshi
  game ticker), so at most one side of a match is held.
- Each contract is its own stored market (the identity key adds the outcome for three-way
  contracts only, so no existing market identity changes).
- Totals ("Over 2.5 goals scored") and spreads ("Brighton wins by more than 1.5 goals", the
  half-point Asian handicap) use the same two-way path as every other sport, main and alternate
  lines, half-point lines only (quarter and whole-goal lines can push or split). Kalshi lists
  soccer spreads from 1.5 goals; ±0.5 is the result contract. Replay of the 2026-11-17/18
  boards against Kalshi's real listings priced 114 EPL and 118 UCL contracts per poll; every
  Pinnacle line Kalshi lists was matched.
- Owls publishes soccer alternate lines without per-line `last_seen` (0 of ~87k). Such a
  ladder is accepted only whole, as a contiguous quarter-goal window within ±1 goal of the
  *current* main line with monotonic half-point prices (`nfr.providers._unsighted_ladder`): a
  withdrawn line left behind by a moving main line (the 2026-11-15 defect) cannot sit inside
  that window. About 91% of soccer ladders passed on 2026-11-17/18; the rest are dropped.
- Known limit: Owls refreshes soccer events less often (median ~240 s on 2026-11-18, like NHL),
  so many soccer polls fail the 120-second reference rule and are not tradeable. The rule is
  unchanged.

No qualifying opportunity is a valid outcome. The system must not manufacture a trade to fill
the page.

The same strategy applies to every source-backed profile in this order:
`NHL, NBA, NCAAB, NFL, MLB, NCAAF, EPL, UCL, ATP, WTA`. Hockey and basketball are sampled first;
one failed or empty league cannot remove the request allocation for later leagues. A default
cycle is capped at 10 Owls requests, 22 Kalshi market-list requests and 10 settlement reads,
within the existing runner window.

Supported paper lifecycles are full-game two-way moneyline, half-point spread and half-point
total markets, and (since 2.5.0) the soccer three-way result. NHL includes overtime/shootout,
NBA/NCAAB/NCAAF/NFL include overtime, MLB includes extra innings, soccer results and totals are
regulation-only, and tennis is match winner. Integer/quarter lines, both-teams-to-score and
first-half markets (no Pinnacle reference / not tracked in other sports), player props,
futures and live markets are excluded. A missing
or unsupported lifecycle rejects the entry rather than creating an unresolved position.

## Strategy `ssd-paper-maker` (version `1.0.0`, 2026-11-15; **retired** the same day)

### Retired: stale-reference defect

Retired on 2026-11-15 before its evidence bar, because the run could not answer its question
honestly. `MAKER_ACTIVE = False` in `src/nfr/paper_maker.py`: no placement, no fill checks;
resting orders were cancelled with `close_reason = "strategy retired: stale-reference defect
(maker-sim-v1)"`; the 20 filled paper trades are kept unchanged and settle as recorded.

- **The defect.** "Ineligible rows neither confirm nor cancel" meant that a line which left
  the feed (Pinnacle withdrew the alternate line, or it stopped being scanned) kept its bid
  resting with no price behind it. 10 of the 20 live fills (counted at retirement) came on
  such bids, 15 minutes to 15 hours after the last fresh confirmation, with no valid
  confirmation in between; 8 of those 10 lines were never observed again. A real resting order there is exactly what informed sellers pick off.
- **It hid itself.** Those lines had no close, so their trades were `censored` and left out of
  the primary measure (7 of the 20). The offline simulation's +1.04¢ lead had the same
  survivorship: its stale fills were the censored ones.
- **Corrected simulation** (`maker-sim-v1`, `fresh_reference` policy: cancel 120 s after the
  last valid confirmation, re-quote at the next one, score every started fill against the
  Pinnacle close or else the Kalshi mid in the 30 minutes before the start). All data to
  2026-11-15T22:50Z, margin 0.5¢:

  | Policy | Started fills | Every fill, net CLV by event | Kalshi-mid check |
  | --- | --- | --- | --- |
  | v0 frozen (1.0.0) | 38 (18 on references older than 180 s) | +0.27¢ ± 0.39¢ (23 events) | −0.65¢ ± 0.35¢ |
  | v1 fresh reference | 41 (none stale) | **−0.06¢ ± 0.41¢ (19 events)** | −0.76¢ ± 0.44¢ |

  Every margin (0, 0.5, 1, 2¢) is at or below zero under v1, and a 300 s staleness limit
  (sensitivity) is no better. With honest cancels the maker edge is about zero, so there is
  no 1.1.0: the idea is dropped rather than tuned further. This is no evidence of an edge,
  not proof of none: the interval is roughly −0.9¢ to +0.8¢. The Kalshi-mid check is not
  calibrated (it runs about 1¢ below the Pinnacle close on fills that have both), so it is
  a cross-check, not a second measure. The pre-registered run was stopped early; reviving
  the idea means a new version with a fresh count, not flipping the flag back.

### Original 1.0.0 rules (kept for the record)


A second, independent paper strategy: simulated **resting bids** instead of taker fills. It
is a prospective, out-of-sample test of the lead found offline by
`research/maker_simulation.py` (`maker-sim-v0`): filled bids at a 0.5¢ margin showed net
closing-line value of +1.04¢ ± 0.35¢ per contract over 13 events, with four margins tried.
The rules are frozen to that simulation (`src/nfr/paper_maker.py`). Orders are never sent to
Kalshi, and the strategy makes no provider request: it reads the census rows and `/markets`
pages the runner already fetches.

- **Eligibility**: the taker's market and reference checks (scoring `v3-robust-devig`, live,
  reviewed settlement lifecycle, half-point line, pregame, valid fresh reference ≤ 120 s).
- **One order per (ticker, contract side) for the strategy's life.** The bid is the highest
  cent strictly below the observed ask with `robust fair − bid − maker fee > 0.5¢`. The maker
  fee is `ceil_to_cent(0.0175 × multiplier × Q × P × (1−P))` for Q = $10 / bid (all our series
  are `quadratic_with_maker_fees`, checked 2026-11-14).
- **Cancel** at the first later eligible row where the expected profit at the order's price
  is no longer above 0.5¢. Ineligible rows neither confirm nor cancel. **Expire** at the start.
- **Fill (conservative)**: the next `/markets` snapshot of the ticker shows new volume and a
  last trade on the side strictly below the bid, or the side's ask strictly below the bid.
  A print at the bid is not a fill. A fill opens a paper trade at the bid with the maker fee
  (`execution_assumption = simulated_maker_fill_print_through_bid`), which then settles like
  any paper trade. No per-event cap (as in the simulation; evaluation clusters by event); a
  safety cap of 200 open positions.
- **Recorded, not used by the rule**: volume change against our quantity, ask size at the
  fill, and the longest gap between confirmations (`GET /api/v1/paper/maker/orders`).

### Pre-registered evaluation (written before the first live fill)

- **Primary measure**: net closing-line value per contract of `ssd-paper-maker` trades with a
  valid reference, from `/api/v1/evaluation/closing-line/trades` (`by_strategy`), averaged by
  event, with its standard error.
- **Evidence bar**: 30 closed events with at least one maker fill.
- **At 30 events**: the lead is **confirmed** if the mean is above zero by at least two
  standard errors; **rejected** if the mean is at or below zero; otherwise inconclusive, and
  the run continues unchanged to 60 events, where the same test applies.
- **Rules stay frozen until then.** Any change (margin, fill rule, caps) is a new version, and
  its count starts from zero.
- **Secondary, descriptive only**: fill rate of decided orders, fair-value move after the
  fill (adverse selection), realized P&L (not evidence before ~100 settled trades), and the
  frozen rule re-run offline with `research/maker_simulation.py --placed-after <deploy time>`.

## Strategy `ssd-paper-ev-best` (version `1.1.0`, 2026-12-02; paper only)

A $10 best-venue paper strategy across **Kalshi, Novig and ProphetX**, priced against the
same Pinnacle robust fair value as `ssd-paper-ev`, which keeps running unchanged ($10, Kalshi
only) as the control. 1.1.0 (owner, 2026-12-02) raised the stake from 1.0.0's $1 to $10 to match
the Kalshi paper size; positions opened under 1.0.0 keep their $1 size and version. Code: `nfr.paper_best`; venues: `nfr.venues`, `research.venue_census`;
evidence: `docs/VENUE_VERIFICATION_NOVIG_PROPHETX.md`. Never mirrored to real money: the live
executor mirrors only `ssd-paper-ev`.

**Entry rules.** Exactly 2.5.0's qualification (`market_eligibility` and
`reference_eligibility`, unchanged: scoring `v3-robust-devig`, pregame, valid reference
<= 120 s old and scored after receipt, supported lifecycle, half-point lines), plus:

* **$10.00 stake** (1.0.0: $1). Kalshi: whole contracts, `Q = floor(10 / ask)` (fractional
  trading is a per-market feature Kalshi does not flag), so the recorded stake is `Q x ask` <=
  $10. Novig and ProphetX: `Q = 10 / ask` rounded down to 0.01 contract. No venue trades more
  than $10.
* **Fee at the real `Q`** (`nfr.venues.fees`, `config/venue_fees.yaml`): Kalshi's quadratic fee
  with the series multiplier, debit rounded up to the cent (1.75c per contract at `Q` = 20 and
  0.50); Novig `c x P x (1 - P) x N` rounded up
  to $0.00001 (0.03 pregame since 2026-12-01); ProphetX expected commission
  `r x q x (1 - P)` at the robust `q`, actual commission `r x max(0, payout - stake)` at
  settlement (rate unpublished; `fee_basis` records which basis priced the entry).
* **Robust fair - ask - fee per contract > 0**, displayed size >= `Q`, the venue's fee schedule
  `fee_verified`, the league in the venue's `settlement_confirmed_leagues`, and the venue
  midpoint within 10c of the fair (`mapping_ok`; a larger gap is a mapping error, not an edge).

**Best venue per event.** All qualifying candidates on an event (any venue, side, market type,
line) are ranked by the **expected profit of the $1 position**, `Q x EV per contract`; ties by
displayed liquidity, then Kalshi > Novig > ProphetX. Only the first opens. Every other
candidate on the event is stored in `entry_alternatives` with its ask, fee and expected profit.

**Caps (this strategy's own, all venues together).** One open position per event, matched by
the Pinnacle `event_id` **or** any venue game key held (Kalshi ticker stem, `NOVIG:<eventId>`),
so a provider start-time change cannot reopen a game through another venue; 50 open. A later,
better price on another venue never adds a position or switches venue. 2.5.0's caps and this
strategy's are independent; both may hold the same Kalshi contract.

**Settlement.** Kalshi positions settle in the runner from Kalshi's finalized result (the same
reader as 2.5.0, Kalshi markets only). Novig and ProphetX positions store the one Kalshi
contract on the same game, market type and exact half-point line (all three venues settle full
games including overtime) and settle in the runner from that contract's finalized yes/no
within 48 h of the start; scalar, late or missing results are `unresolved`. ProphetX publishes
no results, and Novig's public catalog drops a market once it settles (HTTP 404, checked
2026-12-02); with the Novig key installed the executor also reads Novig's own record (WIN/LOSS
settle, PUSH/fair-value voids are `unresolved`) and goes first: a Novig position uses the Kalshi
equivalent only 2 h after Kalshi finalized. The first finalized result wins. NFL
moneylines are refused on both venues (a tie pays $0.50 on Novig and voids on ProphetX).
ProphetX charges 2% of net winnings per market at settlement, rounded to the cent. ProphetX
entries also need both sides quoted and a price snapshot <= 90 s old.

**Enabling (owner).** Runner command flags: `--venues novig --novig-limit 20 --best` on the
census worker (`--venues novig,prophetx` to add ProphetX) and `--venues novig` on
`runner-start`. Novig fees are verified and its leagues confirmed (2026-12-02). ProphetX opens
nothing until the executor writes its price snapshot, which awaits the owner's approval
(`docs/VENUE_VERIFICATION_NOVIG_PROPHETX.md` §9).

**Evidence.** `GET /api/v1/paper/best/summary` (entries won per venue, margin over the next
best), `GET /api/v1/evaluation/closing-line/trades?strategy_id=ssd-paper-ev-best&venue=...`,
`GET /api/v1/trades?strategy_id=ssd-paper-ev-best`. Default endpoints exclude this strategy
and non-Kalshi rows (unchanged responses; `nfr.venues.filters`).

## Durable trade fields

`GET /api/v1/trades` and `GET /api/v1/trades/{demo_trade_id}` add these optional fields:

```text
entry_source: string | null
entry_observed_at: ISO-8601 UTC | null
entry_quote_age_seconds: number | null
entry_available_liquidity: number | null
entry_fees_total: number | null
execution_assumption: string | null
settlement_status: "pending" | "resolved" | "unresolved"
settlement_source: string | null
settlement_observed_at: ISO-8601 UTC | null
settlement_note: string | null
```

Legacy and explicitly seeded trades may leave these fields `null`, except
`settlement_status`, which defaults to `pending`. Frontends must label missing provenance
instead of inventing it.

`entry_observed_at` is the source quote timestamp. `opened_at` is when the simulated decision
was recorded. `payout`, `gross_pnl`, `net_pnl` and `return_fraction` retain their v1 meanings and
are populated only when `settlement_status = "resolved"`.

## Entry audit (`entry_audit`)

A post-hoc data-quality flag on a trade; null means no known problem. It never changes the
trade's entry fields, status or P&L, and `breakdown_by_entry_audit` in the performance
summary reports `clean` and flagged trades separately.

- `withdrawn_reference_line`: the entry was priced from a Pinnacle alternate line whose own
  `last_seen` lagged the market's by more than 60 s, i.e. a line Pinnacle had withdrawn.
  The census priced such lines until commit `32e91c7` (2026-11-14). Example: DAL@CLE,
  Cleveland -4.5 priced from a quote last seen 202 minutes before entry, a fair of 40% for
  a contract nearer 15%. `scripts/flag_withdrawn_entries.py` replays each spread/total
  entry against the raw Owls payload and sets the flag (`--apply`); a dry run prints every
  verdict. These trades still settle normally; they are not evidence about the strategy.

## Settlement

The only automated settlement source in this phase is the public Kalshi market record:

1. poll `/markets/{venue_ticker}` after the scheduled event start, earliest start first and
   rotated by a durable cursor (`data/derived/paper_settlement_cursor.json`), so every open
   position is read within `ceil(open / 10)` cycles;
2. require `status = "finalized"`, `settlement_ts`, and a `result` of `yes` (YES pays $1), `no`
   (YES pays $0) or `scalar` (YES pays `settlement_value`, which must lie in [0, 1]; for example
   a tennis retirement, about 1.1% of historical tennis events). The NO side receives $1 minus
   the YES payout;
3. derive the selected contract value from the stored `yes_side`, the selected canonical side
   and the venue result (a soccer `NOT_<outcome>` side is the NO side of that outcome's
   contract);
4. record `settlement_source = "kalshi_market_result"` and the settlement timestamp;
5. apply the entry fee and store realized P&L through the existing backend settlement service.

If the market is still active or closed, the trade remains `open` with
`settlement_status = "pending"`. If a closed event has no authoritative result for more than 48
hours, it remains `open` but is marked `settlement_status = "unresolved"` with a reason. A
scalar payout is recorded as `status = "closed"` at that price. Any other result, or a scalar
value outside [0, 1], is left unresolved and never guessed.

## Frontend presentation

The SillySportsDash research section must:

- show a persistent `Paper Trading / Demo` label;
- show live versus synthetic provenance per row and never merge them unlabelled;
- show quote freshness and source timestamps for opportunities;
- show runner status, heartbeat age, budget and last ingest time;
- show entry price, size, fee, execution assumption and settlement provenance for trades;
- keep estimated entry EV visibly separate from realized paper P&L;
- state that a positive estimate or a winning sample does not guarantee profitability.

## Additive multi-sport summary fields

`GET /api/v1/performance/summary` adds:

```text
breakdown_by_league: [{
  sport: string,
  league: string,
  total_trades: integer,
  open_trades: integer,
  closed_trades: integer,
  wins: integer,
  losses: integer,
  pushes: integer,
  voids: integer,
  total_staked: number,
  realized_net_pnl: number,
  realized_return_fraction: number
}]
```

The backend computes every row. The frontend may filter or sort these rows but must not rederive
their P&L. An empty list means no settled paper performance by league, not that the sport is
unsupported.

`GET /api/v1/monitoring` adds:

```text
paper_coverage: {
  generated_at: timestamp | null,
  leagues: [{
    sport: string,
    league: string,
    events: integer,
    observations: integer,
    fresh_eligible_markets: integer,
    positive_net_ev_candidates: integer,
    paper_entries: integer,
    rejection_reasons: [{reason: string, count: integer}],
    settlement_coverage: string,
    coverage_gap: string | null
  }],
  unsupported: [{sport: string, league: string | null, reason: string}]
}
```

Coverage is persisted after each bounded cycle and survives process restarts. It is operational
diagnostics, not performance. Missing coverage data is displayed as unavailable rather than as a
series of zeroes.

## Operational contract

- Polling and retries are bounded by the existing persistent runner budget.
- A repeated scan or worker retry is idempotent and cannot create a second entry.
- The durable database is the source of truth for opportunities and trades.
- The read API is side-effect free; only the runner's application services write.
- The deployed frontend obtains the API URL from the server-only
  `RESEARCH_API_BASE_URL`. Fixtures remain a labelled fallback, never presentation of live
  performance.
