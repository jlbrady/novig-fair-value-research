# Persistence and API specification (v1)

Frozen interface for the durable research store and the read API consumed by the
SillySportsDash frontend. Subordinate to `docs/KALSHI_GUIDING_PROMPT_UPDATED_2.md`: the
quantitative semantics below are the existing research system's, restated — this layer
persists and serves them, it does not change them.

Environment note (2026-09-18): the SillySportsDash repository is **not present** on this
machine (searched `/home/james-brady/projects`, home, `/mnt`, `/media`, `/opt`). This
contract is therefore drafted from the user's brief and this project's domain model; when
the frontend directory is mounted, reconcile it field-by-field before wiring adapters.

## 1. Concepts (do not collapse these)

```text
Event ─┬─ Market ─┬─ Opportunity ─┬─ Observation (many, time series)
       │          │               └─ DemoTrade (0..n, explicit decision)
       │          └─ (selection lives on opportunity/observation/trade, not on market)
       └─ Settlement / Result hangs off Event and Market
```

- **Market** = the two-sided venue market (event + market type + period + strike + venue
  ticker). **Selection** = the side we would take (`HOME`/`AWAY`/`OVER`/`UNDER`/`YES`/`NO`),
  because this project's quotes carry the side. The brief places `selection` on Market; we
  keep it on Opportunity/Observation/Trade because that matches the engine.
- **Opportunity** = logical condition `(market, selection, model)`; mutable lifecycle only.

  Creation rule (clarified 2026-09-18 after review): an opportunity is created/upserted for
  any row whose **raw** `probability_edge > 0` — a logical positive-edge condition, before
  costs. Cost detail (`net_edge`, `expected_return`, `decision`, `research_decision`) stays on
  the observation, and `current_status` is `active` while the latest observation's raw edge is
  positive and the event has not started, otherwise `expired` / `event_started`. Candidate
  status is therefore a property of observations, not the precondition for an opportunity to
  exist; a market can be a tracked, active, *unprofitable* opportunity, and the dashboard must
  show that honestly.

- **Observation** = immutable snapshot of what the system saw; append-only. Since 2026-12-05 the
  runner does not store a read that exactly repeats the side's last stored quote (owner decision;
  `nfr.services.record.unchanged_repeat`): a gap between observations means "unchanged", and a
  heartbeat is stored at least every 5 min, every read in the last 30 min before the start, and
  every read whose robust fair is above the ask (any possible paper entry).
- **DemoTrade** = explicit paper decision, never auto-created from an opportunity.

## 2. Storage

- SQLAlchemy 2.0 declarative, one `DATABASE_URL`. Default
  `sqlite:///data/research.db`; PostgreSQL requires only a URL change plus the driver.
- SQLite needs `PRAGMA foreign_keys=ON`; SQLite + `Numeric`/`Decimal` is used throughout.
- Schema is created by `scripts/init_db.py` (`Base.metadata.create_all`) with a
  `schema_migrations` row recording version `2026-09-18-v1`. Alembic is the documented
  production migration path but is deliberately not added yet.
- No ORM objects cross the API boundary; no raw SQL in services.

## 3. Tables

All tables carry `created_at`/`updated_at` (UTC, timezone-aware), and
`data_environment` (`live` | `synthetic`).

### events
`event_id PK`, `identity_key UNIQUE`, `sport`, `league`, `home_participant`,
`away_participant`, `display_name`, `scheduled_start` (tz-aware), `state`
(`scheduled`|`live`|`final`|`unknown`), `result` (nullable), `provider_refs` (JSON),
`data_environment`, timestamps. Index: `scheduled_start`, `(sport, league)`.

`identity_key = "evt:" + sha256(f"{sport}|{league}|{scheduled_start_iso_minute}|{home}|{away}")[:32]`
and `event_id = "evt_" + identity_key[4:36]`.

### markets
`market_id PK`, `identity_key UNIQUE`, `event_id FK→events`, `market_type`
(`MONEY`|`SPREAD`|`TOTAL`), `period`, `strike` (nullable numeric string), `is_live` (bool),
`venue` (`kalshi`), `venue_ticker` (nullable), `venue_event_ticker` (nullable),
`yes_side` (nullable), `data_environment`, timestamps. Indexes: `event_id`,
`(market_type, period)`, `venue_ticker`.

`identity_key = "mkt:" + sha256(f"{event_id}|{market_type}|{period}|{strike or '-'}|{venue}")[:32]`

### opportunities
`opportunity_id PK`, `identity_key UNIQUE`, `event_id FK`, `market_id FK`,
`selection`, `model_id`, `model_version`, `first_detected_at`, `last_detected_at`,
`last_qualifying_at`, `current_status` (`active`|`expired`|`event_started`|`settled`|
`invalidated`), `data_environment`, timestamps. Indexes: `current_status`,
`(event_id)`, `last_detected_at`, `(market_id, selection)`.

`identity_key = "opp:" + sha256(f"{market_id}|{selection}|{model_id}")[:32]`

### observations
`observation_id PK`, `identity_key UNIQUE`, `market_id FK` (required),
`selection` (required), `opportunity_id FK` (**nullable**: a census observation for a row
that never had a positive edge is still persisted, unattached to any opportunity — see §4a),
`observed_at`
(source time), `ingested_at`, `source` (`owls_insight`|`kalshi`|…), `source_market_id`,
`market_price` Numeric(12,8), `market_odds_decimal` Numeric(18,8) nullable,
`market_implied_probability` Numeric(12,8), `fair_price` Numeric(12,8) nullable,
`fair_probability` Numeric(12,8) nullable, `probability_edge` Numeric(12,8) nullable,
`expected_return` Numeric(12,8) nullable, `raw_edge`, `net_edge`, `fee_per_contract`,
`allowances` (JSON), `available_liquidity` Numeric(18,4) nullable, `evaluated_quantity`
Numeric(18,4) nullable, `decision`, `research_decision`, `settlement_basis`,
`loss_model_confidence` nullable, `quote_age_seconds` Numeric(12,3) nullable,
`book_state`, `raw_record_id` (nullable hash), `data_environment`, ts. Indexes:
`(opportunity_id, observed_at)`, `(market_id, selection, observed_at)`, `observed_at`.

```text
owner = opportunity_id or f"{market_id}|{selection.upper()}"     # census rows have no opportunity
identity_key = "obs:" + sha256(f"{owner}|{observed_at.isoformat()}|{source}|{raw_record_id or ''}")[:32]
```

### demo_trades
`demo_trade_id PK`, `identity_key UNIQUE`, `opportunity_id FK`, `event_id FK`,
`market_id FK`, `selection`, `strategy_id`, `strategy_version`, `status`
(`open`|`won`|`lost`|`push`|`void`|`closed`), `opened_at`, `closed_at` nullable,
`stake` Numeric(18,4), `quantity` Numeric(18,4), `entry_price` Numeric(12,8),
`entry_fair_probability`, `entry_probability_edge`, `entry_expected_return`,
`entry_fee_per_contract`, `settlement_price` nullable, `payout` nullable, `gross_pnl`,
`net_pnl`, `return_fraction`, `is_simulated` (always true), `data_environment`, ts.
Indexes: `status`, `opened_at`, `(opportunity_id)`.

`identity_key = "trd:" + sha256(f"{opportunity_id}|{opened_at.isoformat()}|{strategy_id}")[:32]`

## 4. Units and formulas (exact)

- Probabilities are normalised decimals in `[0,1]`: `probability_edge = 0.034` means
  3.4 percentage points, never `3.4`.
- Canonical internal price representation is **dollar contract price** for the venue
  (`market_price` ∈ (0,1)) plus **decimal odds** where a bookmaker quote is the origin.
  American odds exist only at adapter boundaries.
- For a Kalshi binary contract, `market_implied_probability == market_price`.
- `probability_edge = fair_probability − market_implied_probability` (per $1 payout).
- `raw_edge` mirrors the engine's `conditional_binary_edge`; `net_edge` mirrors
  `conditional_estimated_net_edge` when the row is conditional research, otherwise
  `estimated_net_edge`. `expected_return` is an alias of `net_edge` inside the API and is
  **expected net profit per $1 of payout after fees, rounding and allowances**.
- `fee_per_contract` mirrors the engine's resolved taker fee; the exact model is
  `ceil(M × 0.07 × C × P × (1−P))` (maker `0.0175`), verified against the venue schedule.
- Settlement economics for a demo trade: `quantity = stake / entry_price`;
  `payout = quantity × settlement_price` where `settlement_price` is `1` won, `0` lost,
  the recorded scalar for an exceptional state, and `stake/quantity` for push/void;
  `gross_pnl = payout − stake`; `net_pnl = gross_pnl − entry_fee_per_contract × quantity`;
  `return_fraction = net_pnl / stake`.
- All money fields are Decimal in the store and JSON numbers in the API with ≤8 decimal
  places; the API also returns backend-computed `net_pnl`/`return_fraction` so the frontend
  never re-derives them.
- All timestamps are timezone-aware UTC, serialised ISO-8601 with `Z`.

## 4a. Accepted scan-row contract (added 2026-09-18 by the parent)

`record_scan(rows)` consumes the dicts the census/recorder already produce
(`data/derived/board_census_rows.jsonl` is the reference shape) plus four additive keys the
producer must emit. All numeric values arrive as `str` or `Decimal` (never float) and all
timestamps as ISO-8601 with an offset. Missing keys are treated as `None`.

| Group | Keys | Notes |
| --- | --- | --- |
| Event | `sport`, `league`, `scheduled_start`, `home_team`, `away_team`, `period` | `sport`/`period` default to `americanfootball` / `FULL_GAME`; participants are **required** (see fail-closed rule) |
| Market | `kalshi_ticker`, `series_ticker`, `market_type`, `strike`, `is_live` | `venue` is `kalshi`; `market_type` ∈ `MONEY`/`SPREAD`/`TOTAL` |
| Selection | `side`, `yes_side` | `side` ∈ `HOME`/`AWAY`/`OVER`/`UNDER`/`YES`/`NO` |
| Observation | `received_at`, `ask`, `venue_yes_bid`, `venue_yes_ask`, `venue_no_bid`, `venue_no_ask`, `fair_probability`, `fair_valid`, `fair_reason`, `uncertainty`, `source_age_seconds`, `fee_per_contract`, `fee_multiplier`, `allowance`, `raw_edge`, `net_edge`, `decision`, `ask_size_contracts`, `latest_quote_received_at`, `scored_after_receipt` | `observed_at = received_at`; `market_price = market_implied_probability = ask`; `quote_age_seconds = source_age_seconds`; `available_liquidity = ask_size_contracts`; `raw_record_id` = sha256 of the row's canonical JSON |

Rules:

- **Fail closed on identity.** A row without usable `home_team`/`away_team`/`scheduled_start`
  (or without `kalshi_ticker`) is counted as rejected with a reason; nothing is persisted for
  it and no placeholder participant is invented. Deriving a participant from a venue ticker
  abbreviation is not an accepted substitute.
- **Every non-rejected row persists its event, market and observation**, whether or not the
  fair value is valid and whether or not any edge exists. `fair_probability`, `fair_price`,
  `raw_edge`, `net_edge`, `fee_per_contract` stay nullable. This keeps the store a census.
- **An opportunity is upserted only when `raw_edge > 0`** (the logical positive-edge
  condition, before costs). Its `current_status` is `active` while the latest observation has
  a positive raw edge and the event has not started; otherwise `expired`, `event_started`,
  `settled` or `invalidated`. Candidate status is an observation property, never a
  precondition for existence.
- **`decision`/`research_decision` are copied verbatim** from the row; the service must never
  upgrade a `DIAGNOSTIC_ONLY` row into a candidate, and `expected_return` is `net_edge` for
  conditional research rows (see §4).
- **`market_odds_decimal` is only set when a bookmaker quote is the origin.** For a Kalshi
  contract observation there is no decimal-odds field.

## 5. Frozen module interfaces

```python
# nfr/persistence/db.py
def engine_for(database_url: str | None = None) -> Engine
def session_factory(engine: Engine | None = None) -> sessionmaker[Session]
@contextmanager
def session_scope(database_url: str | None = None) -> Iterator[Session]
def init_db(database_url: str | None = None) -> None
def drop_all(database_url: str | None = None) -> None      # dev/test only

# nfr/persistence/records.py  (pydantic, frozen, extra="forbid")
EventRecord, MarketRecord, OpportunityRecord, ObservationRecord, DemoTradeRecord,
TradeSettlement

# nfr/persistence/repositories.py
class EventRepository:      upsert(EventRecord) -> EventRow; get(event_id) -> EventRow | None
class MarketRepository:     upsert(MarketRecord) -> MarketRow; get(market_id)
class OpportunityRepository:
    upsert(OpportunityRecord) -> tuple[OpportunityRow, bool]
    get(opportunity_id) -> OpportunityRow | None
    list(filters: OpportunityFilters, limit: int, offset: int) -> tuple[list[OpportunityRow], int]
    set_status(opportunity_id, status, at) -> OpportunityRow | None
class ObservationRepository:
    insert(ObservationRecord) -> tuple[ObservationRow, bool]
    latest(opportunity_id) -> ObservationRow | None
    list_for_opportunity(opportunity_id, limit, offset) -> tuple[list[ObservationRow], int]
    list_for_market(market_id, selection | None, limit, offset) -> tuple[list[ObservationRow], int]
        # census view: observations for a market/selection with or without an opportunity
class TradeRepository:
    upsert(DemoTradeRecord) -> tuple[DemoTradeRow, bool]
    get(demo_trade_id) -> DemoTradeRow | None
    list(filters: TradeFilters, limit, offset) -> tuple[list[DemoTradeRow], int]
    apply_settlement(demo_trade_id, settlement: TradeSettlement) -> DemoTradeRow

# nfr/services/record.py
def record_scan(rows: Iterable[dict], *, session=None, model_id="kalshi-fair-value",
                model_version=None, environment="live") -> ScanSummary
def record_row(row: dict, *, session, model_id, model_version, environment) -> RowOutcome
def expire_silent_opportunities(now: datetime, max_silence_seconds: int, *, session=None) -> int

# nfr/services/trading.py
def open_demo_trade(opportunity_id: str, *, stake: Decimal, strategy_id: str,
                    strategy_version: str, opened_at: datetime | None = None,
                    session=None) -> DemoTradeRow
def settle_demo_trade(demo_trade_id: str, *, result: str, settlement_price: Decimal | None = None,
                      closed_at: datetime | None = None, session=None) -> DemoTradeRow
def close_demo_trade(demo_trade_id: str, *, exit_price: Decimal, closed_at=None, session=None)

# nfr/services/performance.py
def summary(*, strategy_id=None, environment="live", session=None) -> dict
def series(*, strategy_id=None, environment="live", since=None, bucket="day", session=None) -> list[dict]

# nfr/api/app.py
def create_app() -> FastAPI          # mounts routers, CORS from API_ALLOWED_ORIGINS
```

## 6. API v1 (read-only)

```text
GET /api/v1/health
GET /api/v1/opportunities?status=&sport=&league=&market_type=&is_live=&min_expected_value=
    &detected_after=&detected_before=&environment=&limit=&offset=
GET /api/v1/opportunities/{opportunity_id}?observation_limit=&observation_offset=
GET /api/v1/opportunities/{opportunity_id}/observations?limit=&offset=
GET /api/v1/markets/{market_id}
GET /api/v1/trades?status=&sport=&event_id=&opened_after=&opened_before=&environment=&limit=&offset=
GET /api/v1/trades/{demo_trade_id}
GET /api/v1/performance/summary?strategy_id=&environment=
GET /api/v1/performance/series?strategy_id=&environment=&since=&bucket=day|hour
GET /openapi.json, GET /docs
```

List responses: `{"items": [...], "total": n, "limit": l, "offset": o}`.
Default `limit=50`, max `200`. `environment` defaults to `live`; `all` and `synthetic` are
explicit. No write endpoints exist.

Opportunity DTO: `opportunity_id, status, selection, model_id, model_version,
first_detected_at, last_detected_at, last_qualifying_at, data_environment`, nested
`event {event_id, sport, league, home_participant, away_participant, display_name,
scheduled_start, state, result}`, nested `market {market_id, market_type, period, strike,
is_live, venue, venue_ticker}`, nested `latest_observation` (see below), `trade_count`,
`best_probability_edge`, `best_expected_return` (derived from observations).

Observation DTO: `observation_id, observed_at, ingested_at, source, market_price,
market_implied_probability, market_odds_decimal, fair_price, fair_probability,
probability_edge, expected_return, raw_edge, net_edge, fee_per_contract, available_liquidity,
evaluated_quantity, decision, research_decision, settlement_basis, book_state,
quote_age_seconds, data_environment`.

Trade DTO: all `demo_trades` columns except `identity_key`, plus nested
`event`/`market` summaries and `is_simulated: true`.

Performance summary: `open_trades, closed_trades, wins, losses, pushes, voids,
total_staked, total_payout, realized_gross_pnl, realized_net_pnl, realized_return_fraction,
average_entry_probability_edge, average_entry_expected_return, first_opened_at,
last_closed_at, environment`.
Series item: `bucket_start, cumulative_realized_net_pnl, cumulative_return_fraction,
trades_closed`.

## 7. Configuration

New environment variables (added to `Settings` and `.env.example`, never committed with
values): `DATABASE_URL` (default `sqlite:///data/research.db`), `API_ALLOWED_ORIGINS`
(default `http://localhost:3000`, comma-separated). No secrets in the frontend or in API
responses; CORS origins come from the environment only.

## 8. Required test invariants

1. repeated ingestion does not duplicate events/markets/opportunities/observations
2. one opportunity accumulates many observations
3. historical observations are never overwritten
4. probability/EV units serialise consistently (normalised, decimal-places bounded)
5. every persisted timestamp is timezone-aware
6. demo trades and opportunities are separate; no trade is auto-created
7. demo trades settle and compute payout/net P&L correctly for won/lost/push/void/close
8. performance summary maths is correct on a hand-computed example
9. performance series is ordered and cumulative
10. API filters work (status, sport, league, market_type, is_live, min_expected_value, dates)
11. pagination is correct (`total`, `limit`, `offset`)
12. API responses expose no secrets and no storage-only fields
13. synthetic seed data is identifiable and separable
14. the pre-existing quantitative test suite still passes

## 9. Worker write scopes

- **Persistence** (`nfr/persistence/**`, `tests/test_persistence.py`, `scripts/init_db.py`)
- **Services** (`nfr/services/**`, `tests/test_services.py`, `scripts/seed_demo_data.py`,
  `scripts/import_existing_results.py`)
- **API** (`nfr/api/**`, `tests/test_api.py`, `docs/API_CONTRACT.md`, README section)

The parent owns `pyproject.toml`, `src/nfr/config.py`, `.env.example`, this specification,
integration and commits.
