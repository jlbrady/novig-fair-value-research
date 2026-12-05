# Research API contract (v1)

The interface a frontend consumes to display this project's research results. It is
**read-only by construction** for research data: no endpoint inserts, mutates, settles or
triggers research, and no endpoint touches a venue. Since v1.0.0 there is exactly one write
route, the real-money arm switch (`POST /api/v1/live/control`, see "Live trading" at the end),
and every route but `/health` requires `X-Research-Token` when `API_ACCESS_TOKEN` is set. Everything shown is computed by the backend; a client never
re-derives a probability, an edge or a P&L.

Source of truth for the semantics below: `docs/PERSISTENCE_AND_API_SPEC.md` (frozen
interface) and `docs/KALSHI_GUIDING_PROMPT_UPDATED_2.md` (quantitative rules).

| | |
| --- | --- |
| Base URL (local) | `http://127.0.0.1:8000` |
| Prefix | `/api/v1` |
| Version | `1.0.0` |
| Auth | none; the API is meant for loopback or a private network |
| CORS | `API_ALLOWED_ORIGINS` (comma-separated, default `http://localhost:3000`), never `*` |
| Machine-readable schema | `/openapi.json`, browsable at `/docs` |

## Units and exact definitions

```text
probability            normalised decimal in [0, 1]        0.034 means 3.4 percentage points
contract price         dollar price in (0, 1)              0.4400 is a $0.44 contract
probability_edge       fair_probability - market_implied_probability     (signed, per $1 payout)
expected_return        expected NET profit per $1-payout contract after the fee and rounding
                       (scoring v2-strict-ev; v1 rows also subtracted a 4c allowance stack)
market_implied_probability   equals market_price for a Kalshi binary contract
```

`expected_return` is an alias of the engine's net-edge figure (`net_edge` on the same
observation). Since scoring `v2-strict-ev` (2026-11-14) the fee is evaluated at the simulated
$10 quantity (`evaluated_quantity`), and the allowance stack is reported separately as
`allowances.allowance_adjusted_edge`. Rows with a null `evaluated_quantity` are v1 rows: their fee
is for one contract and their net edge includes the allowances. `allowances.line_source` is
`main` or `alternate` (the Pinnacle line used as the reference). Since scoring `v3-robust-devig`, `net_edge` uses
`allowances.robust_fair_probability`, the minimum of the proportional, power and Shin de-vigs
(each one is kept in `allowances.devig_probabilities`). `fair_probability` remains the
proportional value. It is **signed**: a negative value is a valid, common observation. Fees use the
venue's published model `ceil(M × 0.07 × C × P × (1−P))` (maker `0.0175`) resolved per series;
the observation carries the resolved `fee_per_contract` so a client never recomputes it.

Timestamps are timezone-aware UTC, rendered ISO-8601 with a `Z` suffix. Money and
probability-like values are JSON numbers with at most eight decimal places. Booleans are real
JSON booleans.

Enumerations:

```text
opportunity.status   active | expired | event_started | settled | invalidated
trade.status         open | won | lost | push | void | closed
market.market_type   MONEY | SPREAD | TOTAL
trade.selection      HOME | AWAY | OVER | UNDER | YES | NO
                     DRAW | NOT_HOME | NOT_AWAY | NOT_DRAW   (soccer result contracts;
                     see PAPER_DEMO_CONTRACT "Soccer three-way results")
data_environment     live | synthetic        (query: live | synthetic | all, default live)
```

`synthetic` rows are seed/demo data and are always separable; never present them as research
results. Every `demo_trade` carries `is_simulated: true`.

The additive paper-demo v1.1 trade fields (`entry_source`, `entry_observed_at`,
`entry_quote_age_seconds`, `entry_available_liquidity`, `entry_fees_total`,
`execution_assumption`, `settlement_status`, `settlement_source`, `settlement_observed_at` and
`settlement_note`) distinguish an observed quote from an assumed fill and a pending/unresolved
state from a venue-authoritative settlement. See
[PAPER_DEMO_CONTRACT.md](PAPER_DEMO_CONTRACT.md) for exact semantics.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/v1/health` | service and store status with row counts |
| GET | `/api/v1/opportunities` | paged opportunity list with filters |
| GET | `/api/v1/opportunities/{opportunity_id}` | one opportunity with its latest observation |
| GET | `/api/v1/opportunities/{opportunity_id}/observations` | paged observation history |
| GET | `/api/v1/observations` | all stored observations, including rejected and unattached census rows |
| GET | `/api/v1/markets/{market_id}` | market, its event, and its observation count |
| GET | `/api/v1/markets/{market_id}/observations` | market-scoped observation history, including census rows |
| GET | `/api/v1/trades` | paged demo-trade list with filters |
| GET | `/api/v1/trades/{demo_trade_id}` | one demo trade with event and market summaries |
| GET | `/api/v1/performance/summary` | counts and sums over settled demo trades |
| GET | `/api/v1/performance/series` | cumulative realized P&L per day or hour |
| GET | `/api/v1/monitoring` | runner health, persistent budget and prospective paper-record summary |
| GET | `/api/v1/system/health` | end-to-end health: server, storage, data pipeline, request budget and API, as judged checks |
| GET | `/api/v1/evaluation/closing-line` | closing-line value (`clv-v2`, robust fair) of fee-clearing candidates; evidence, not P&L |
| GET | `/api/v1/paper/maker/orders` | simulated resting orders of `ssd-paper-maker` (retired 2026-11-15): counts by status, fill rate excluding retirement cancels, `active`, `retirement_reason`, `retired_cancelled`, recent orders (`status`, `environment`, `limit`) |
| GET | `/api/v1/evaluation/closing-line/trades` | closing-line value (`clv-trades-v3`, robust fair) of the paper trades themselves, by version, entry audit, line source, close source and entry lead |

### Query parameters

`/opportunities`: `status` (repeatable), `sport`, `league`, `market_type`, `is_live`,
`min_expected_value`, `detected_after`, `detected_before`, `environment`, `limit` (default 50,
max 200), `offset`.

`/opportunities/{id}`: `observation_limit`, `observation_offset`.
`/opportunities/{id}/observations`: `limit`, `offset`.
`/observations`: `scope` (`all|attached|census`), `decision`, `research_decision`, `source`,
`selection`, `sport`, `league`, `observed_after`, `observed_before`, `environment`, `limit`,
`offset`.
`/markets/{id}`: `limit`, `offset`.
`/markets/{id}/observations`: `selection`, `limit`, `offset`.
`/trades`: `status` (repeatable), `sport`, `event_id`, `opened_after`, `opened_before`,
`strategy_id`, `environment`, `limit`, `offset`.
`/performance/summary`: `strategy_id`, `environment`.
`/performance/series`: `strategy_id`, `environment`, `since`, `bucket=day|hour`. Day buckets are America/New_York calendar days (`bucket_start` is Eastern midnight in UTC; `bucket_end` the next one, 23 or 25 h later on daylight-saving changes); hour buckets are UTC hours.
`/monitoring`: none; it is read-only and side-effect free.
`/evaluation/closing-line`: `environment`, `lookback_days` (1–90, default 30),
`close_window_minutes` (1–180, default 30), `limit` (default 100), `entered_after`
(ISO-8601 with offset; ignore entries observed earlier).
`/evaluation/closing-line/trades`: `environment`, `close_window_minutes` (1–180, default 30).

### Paper-trade closing-line value (`clv-trades-v3`)

Scores each paper trade at its own simulated fill (entry price and fee per contract at the
trade's quantity) against the close of its own line. Net CLV = close **robust** fair − entry
price − fee; `net_clv_proportional` is the same on the proportional de-vig (the
`clv-trades-v1` figure, which was biased toward "edge"). `clean_summary` excludes trades with
an `entry_audit` flag. Averages are clustered by event as in `clv-v1`; 30 events is the
evidence bar. Cached 60 s.

The close comes from, in order (`close_source`):

1. `pinnacle_exact`: Pinnacle's closing ladder (`nfr.trade_close`, stored per game by the
   runner in the hour before the start, last read within the close window) quotes the trade's
   own line.
2. `venue_observation` (`clv-trades-v2`): the last valid observation of the same market side
   strictly after the entry and before the start, within the close window.
3. `pinnacle_converted`: the line is off the closing ladder; its probability is converted from
   the nearest quoted line (`nfr.line_conversion`, `config/line_conversion.json`: fitted on
   Pinnacle's own ladders, validated out of sample, used only within each league's validated
   distance `max_points`). `conversion_points` is the distance converted.

Each item also carries `entry_lead_minutes` / `entry_lead` (`>2h`, `30m-2h`, `<30m`), the
stored close's `close_method` / `close_reason`, and `entry_main_line`, `close_main_line` and
`line_move` (Pinnacle's main line move from entry to close in points, positive toward the
trade's side). `by_close_source` and `by_entry_lead` split the summary.

### Closing-line value (`clv-v2`)

Measures whether apparent edges were real, using only stored observations. It makes no
provider request and shows no trade or realised profit. Every fair probability below is the
**robust** de-vig the strategy decides on (`fair_basis: "robust"`). `clv-v1` used the
proportional de-vig; each item's `net_clv_proportional` and each cohort's
`mean_net_clv_by_event_proportional` keep that figure as a secondary column.

- **Candidate / entry**: the first observation of a market side with a valid fresh reference
  whose robust fair minus the ask exceeds `fee_per_contract`. Allowances are *not* applied, because this
  measures whether they are needed.
- **Close**: the last valid observation of that side strictly after the entry and strictly
  before `scheduled_start`, used
  only once the event has started and only if it lies within `close_window_minutes` of the
  start. Otherwise the status is `awaiting_close` (not started) or `censored` (no near-start
  observation). Nothing at or after the start is read, so there is no look-ahead.
- `gross_clv = close_fair_probability − entry_ask`, and `net_clv = gross_clv − entry_fee_per_contract`.
  These are per-contract dollars on a $1 payout. `fair_move` is the reference's own move, and
  `venue_move` is the executable ask's move.
- `mean_net_clv_by_event` averages each event first and then averages the events, so
  correlated lines on one game count once. `sample_sufficient` becomes true at
  `min_events_for_evidence` (30) closed events. Below that, treat means as anecdotes.

Interpretation: a sustained positive event-clustered net CLV that exceeds its standard error
supports the reference-price method, and is the evidence needed before the allowance stack is
revisited under a new strategy version. A mean near zero or negative means the apparent edges
are noise or adverse selection, and the conservative stack is justified.

List responses always use the same envelope:

```json
{ "items": [], "total": 2, "limit": 50, "offset": 0 }
```

### Errors

| Status | When |
| --- | --- |
| 404 | unknown `opportunity_id`, `demo_trade_id` or `market_id` |
| 405 | any mutating verb (no write route exists) |
| 422 | bad filter value, unknown `environment`, `limit > 200`, `bucket` other than day/hour |

## Example responses

`GET /api/v1/opportunities?limit=1`

```json
{
  "items": [
    {
      "opportunity_id": "opp_cd3e4f77e9e98c6753171c0abebea50b",
      "status": "active",
      "selection": "HOME",
      "model_id": "kalshi-fair-value",
      "model_version": "kalshi-baseline-v2",
      "first_detected_at": "2026-09-18T12:00:00Z",
      "last_detected_at": "2026-09-18T12:00:00Z",
      "last_qualifying_at": "2026-09-18T12:00:00Z",
      "data_environment": "live",
      "event": {
        "event_id": "evt_cba0f55e3a74e8f625c51d0525f9590b",
        "sport": "baseball",
        "league": "MLB",
        "home_participant": "Home Nine",
        "away_participant": "Away Nine",
        "display_name": "Away Nine at Home Nine",
        "scheduled_start": "2026-10-01T23:05:00Z",
        "state": "scheduled",
        "result": null
      },
      "market": {
        "market_id": "mkt_66e19c685b94288ec1dd72ad14fe0065",
        "market_type": "MONEY",
        "period": "FULL_GAME",
        "strike": null,
        "is_live": false,
        "venue": "kalshi",
        "venue_ticker": "KXMLBGAME-26OCT012305HOM0AWY0-HOM",
        "yes_side": "HOME"
      },
      "latest_observation": {
        "observation_id": "obs_5ea9d220ffe063b3108c210213b6f9dc",
        "market_id": "mkt_66e19c685b94288ec1dd72ad14fe0065",
        "selection": "HOME",
        "observed_at": "2026-09-18T12:00:00Z",
        "ingested_at": "2026-09-18T02:50:36.971450Z",
        "source": "owls_insight",
        "market_price": 0.5,
        "market_implied_probability": 0.5,
        "fair_price": 0.56,
        "fair_probability": 0.56,
        "probability_edge": 0.06,
        "expected_return": -0.005,
        "raw_edge": 0.06,
        "net_edge": -0.005,
        "fee_per_contract": 0.02,
        "available_liquidity": 500.0,
        "decision": "DIAGNOSTIC_ONLY",
        "research_decision": "NO_RESEARCH_CANDIDATE",
        "quote_age_seconds": 12.5,
        "allowances": { "allowance": "0.045", "uncertainty": "0.02", "fair_valid": true },
        "data_environment": "live"
      },
      "observation_count": 1,
      "trade_count": 1,
      "best_probability_edge": 0.06,
      "best_expected_return": -0.005
    }
  ],
  "total": 2,
  "limit": 1,
  "offset": 0
}
```

This row is the honest normal case: a **positive raw edge of +0.06 that is a negative expected
return of −0.005** once the fee and allowances are applied, which is why its
`decision` is `DIAGNOSTIC_ONLY`. The API never promotes it: `status: active` describes the
logical condition, not profitability. A UI must show both numbers.

`GET /api/v1/trades?limit=1` (abridged)

```json
{
  "items": [
    {
      "demo_trade_id": "trd_92b0e3e349040f5ad743423c6be45839",
      "opportunity_id": "opp_cd3e4f77e9e98c6753171c0abebea50b",
      "selection": "HOME",
      "strategy_id": "doc-example",
      "strategy_version": "v1",
      "status": "won",
      "opened_at": "2026-09-18T02:50:36.996872Z",
      "closed_at": "2026-09-18T02:50:37.010170Z",
      "stake": 100.0,
      "quantity": 200.0,
      "entry_price": 0.5,
      "entry_expected_return": -0.005,
      "settlement_price": 1.0,
      "payout": 200.0,
      "gross_pnl": 100.0,
      "net_pnl": 96.0,
      "return_fraction": 0.96,
      "is_simulated": true,
      "data_environment": "live"
    }
  ],
  "total": 1,
  "limit": 1,
  "offset": 0
}
```

`GET /api/v1/performance/summary`

```json
{
  "environment": "live",
  "strategy_id": null,
  "total_trades": 1,
  "open_trades": 0,
  "closed_trades": 1,
  "wins": 1,
  "losses": 0,
  "pushes": 0,
  "voids": 0,
  "total_staked": 100.0,
  "total_payout": 200.0,
  "realized_gross_pnl": 100.0,
  "realized_net_pnl": 96.0,
  "realized_return_fraction": 0.96,
  "average_entry_probability_edge": 0.06,
  "average_entry_expected_return": -0.005,
  "first_opened_at": "2026-09-18T02:50:36.996872Z",
  "last_closed_at": "2026-09-18T02:50:37.010170Z"
}
```

`GET /api/v1/performance/series?bucket=day`

```json
[
  {
    "bucket_start": "2026-09-18T00:00:00Z",
    "trades_closed": 1,
    "realized_net_pnl": 96.0,
    "cumulative_realized_net_pnl": 96.0,
    "cumulative_return_fraction": 0.96
  }
]
```

These are **counts and sums, not evidence of skill**: with a handful of simulated trades no
significance claim is possible, and the backend never makes one.

## DTO to TypeScript mapping

| DTO | Suggested TypeScript | Notes |
| --- | --- | --- |
| `OpportunityDTO` | `interface Opportunity` | `status` is a string union; `event`/`market` nested |
| `ObservationDTO` | `interface Observation` | all probability/price fields `number`; nullable ones optional |
| `TradeDTO` | `interface DemoTrade` | always `is_simulated: true` |
| `EventSummary` | `interface EventSummary` | `scheduled_start: string` (ISO-8601 Z) |
| `MarketSummary` | `interface MarketSummary` | `strike: string \| null` preserves exact lines |
| `PerformanceSummaryDTO` | `interface PerformanceSummary` | money fields `number` |
| `PerformancePointDTO` | `interface PerformancePoint` | chart-ready cumulative series |
| `{items,total,limit,offset}` | `interface Page<T>` | same envelope for every list |

Fields the client should **not** recompute: `market_implied_probability`, any edge,
`expected_return`, `fee_per_contract`, `net_pnl`, `return_fraction` and every cumulative
series value. If a display needs a different unit, convert only at render time.

`strike` is a string so that `"−5.5"` and `"−5.25"` never collapse through floating point;
compare strikes as strings or via `Decimal`-equivalent parsing, never as floats.

## Minimal client example

```ts
type Page<T> = { items: T[]; total: number; limit: number; offset: number };

async function activeOpportunities(baseUrl = "http://127.0.0.1:8000"): Promise<Page<unknown>> {
  const response = await fetch(
    `${baseUrl}/api/v1/opportunities?status=active&limit=50&offset=0`,
  );
  if (!response.ok) throw new Error(`API ${response.status}`);
  return response.json();
}
```

## Reconciliation with SillySportsDash contract requests (2026-09-18)

The frontend's `docs/API_CONTRACT_REQUESTS.md` (R-1…R-8) was reviewed against this contract.
Classifications below; the backend keeps ownership of quantitative meaning.

| Request | Decision | Resolution |
| --- | --- | --- |
| R-1 embedded event + market summary | **ACCEPT** (already implemented) | Every opportunity row carries `event` and `market` objects; field names match the request. No `expand=` parameter is needed. |
| R-2 latest observation on rows | **ACCEPT** (already implemented) | `latest_observation` carries price, implied probability, fair probability, edge, expected return, observed_at, quote age, book state and liquidity. |
| R-3 peak/best edge over lifetime | **ACCEPT (representation replaced)** | Flat `best_probability_edge`, `best_expected_return` and the new `best_observed_at` (timestamp of the strongest observation). No nested `best_observed` object. |
| R-4 lifecycle reason | **ACCEPT** | New `status_reason` string, backend-authored, from a fixed mapping; the `status` enum stays authoritative. |
| R-5 health/freshness | **ACCEPT** | `schema_version`, `data_environment` (`live`/`synthetic`/`mixed`/`none`) and `last_ingest_at` per source, plus existing counts. |
| R-6 performance completeness | **ACCEPT for window and buckets; REPLACE for names** | Added `since`/`until` and per-point `bucket_end` + `incremental_net_pnl`. Names stay `realized_net_pnl`, `total_staked`, `realized_return_fraction` — the mapping is documented above; the frontend should not re-derive. |
| R-7 selection display semantics | **REPLACE** | `selection` remains the canonical token (`HOME`/`AWAY`/`OVER`/`UNDER`/`YES`/`NO`). Display is served by the new backend-computed `selection_label` (participant name, or `Over 48.5`). `period` tokens are backend enums (`FULL_GAME`, …), not the illustrative `"full"` in the request. |
| R-8 census rows out of opportunity history | **ACCEPT (guarantee)** | `/api/v1/opportunities/{id}/observations` returns only observations attached to that opportunity (census rows have a null `opportunity_id`); the census is exposed at `/api/v1/markets/{id}/observations`. Asserted in `tests/test_api.py::test_frontend_contract_requests_are_satisfied`. |

Nothing was deferred, and no request was allowed to change a quantitative definition. The
frontend multiplies probabilities by 100 for display; it never recomputes edge, EV or P&L.

## What this API does not yet provide
* No order, cancellation, settlement or research-trigger endpoint exists, by design (orders are
  sent by the executor process, never through the API).
* `settlement_basis` is present but normally `null`: settlement dispositions remain UNRESOLVED
  in the research record, and this API never fabricates one.

## Live trading (v1.0.0)

Design and gates: `docs/LIVE_TRADING.md`. Money is a decimal string in dollars; times are UTC
ISO-8601 with `Z`.

| Route | Auth | Returns |
| --- | --- | --- |
| `GET /api/v1/live/status` | research token | `mode` (`paper`/`live`), `control` (armed, armed_at, armed_by, reason), `trading_active`, `can_arm` + `can_arm_reason`, `gates[]` (id, label, ok, detail), `executor` (heartbeat: status, online, age_seconds, balance, last_error, ...), `limits`, `today` (realized_pnl, loss_used, loss_remaining, loss_limit_reached, orders_sent, resets_at), `exposure` (open_positions, max, open_cost, worst_case_loss), `totals`, `positions[]`, `recent_orders[]` (latest 25), `events[]` (control log) |
| `GET /api/v1/live/orders?limit=&offset=&include_skipped=` | research token | `{items: LiveOrder[], limit, offset}`, newest first |
| `POST /api/v1/live/control` | research token + `X-Live-Control-Token` (`LIVE_CONTROL_TOKEN`, 32+ chars) | body `{"armed": true|false, "actor"?: str, "note"?: str}` (`armed` must be a JSON boolean); returns the status. 503 when the token is not configured, 401 on a wrong token, 409 when arming and the executor is not ready (the detail names the closed gate). Disarming is always accepted. |

A `LiveOrder` carries `ticker`, `selection`, `contract_side` (`yes`/`no`), `contract_price`,
`requested_count`, `max_cost`, `status` (`pending_submit`, `filled`, `partial`, `no_fill`,
`rejected`, `error`, `unknown`, `skipped`), `position_status` (`none`, `open`, `settled`,
`unresolved`), `filled_count`, `fill_cost`, `fees`, `fills_reconciled`, `payout`, `net_pnl`,
`market_result`, `error` (the reason for a skip or failure), `expected_profit_per_contract` (at
the live-size fee), `signal_age_seconds`, and timestamps.
