# Archived Novig-era context — not current Kalshi guidance

# Architecture

One Python process, typed in-memory state, append-only local history. Logical modules live under `src/nfr`; they are not services. Durable JSONL is sufficient for a bounded first cycle; PostgreSQL and Parquet/DuckDB remain migration options once measured volume warrants them. No infrastructure is provisioned.

```mermaid
flowchart LR
    A[External raw payload] --> B[Exact normalization]
    B --> C[Canonical semantic match]
    D[Novig metadata and rules review] --> C
    B --> E[Two-sided de-vig and quote age]
    F[Initial book and incremental ticks] --> G[Local book state]
    H[Lifecycle and connection state] --> G
    C --> I[Deterministic opportunity evaluation]
    E --> I
    G --> I
    I --> J[Append candidate and rejection history]
    J --> K[Receipt-ordered replay]
```

`owls.py`: primary Owls adapter using official async SDK 0.20.0, dedicated client with Bearer auth, raw response hook before SDK validation, no automatic retries or subscription management. `providers.py`: optional control adapter and shared explicit American/decimal conversion; injected async HTTP transport, provider interface, one-request Odds API adapter, raw capture before parse and normalized records with provider provenance. `mapping.py`: exact NFL event and MONEY/SPREAD market matching, home-anchored signed half-point spread identity; periods and settlement rules require explicit review. `novig.py`: read-only auth/REST/WS boundaries and local order-level books. `fair_value.py`: each source de-vigged independently, equal fresh-source mean, disagreement and assumed uncertainty floor. `signals.py`: deterministic hard gates and adjusted edge. `storage.py`: single-writer JSONL and fsync. `replay.py`: timestamped fixture processing; `cli.py`: safe entrypoints.

Books progress UNKNOWN/INITIALIZING → READY only after a complete two-outcome snapshot. Disconnect, lifecycle changes and invalid parsing clear state. A fresh new snapshot is required after each interruption. STALE is a representable state; the decision gate also rejects based on age even if the connection is still open. Market OPEN alone does not establish pregame: authoritative event OPEN_PREGAME and future scheduled start are required. Going live drains resting state; returning from live never establishes pregame automatically.

Each outcome has bids. Buying home crosses the best away bid at `1 - away_bid`; size is the sum at that level divided by 100, in $1 payout contracts. PLACE updates carry absolute remaining quantities; embedded fills are not subtracted again. Repeated PLACE/CANCEL messages are idempotent at this state level. Near-touch depth is measured through two supplied legal ticks; a candidate must support the minimum research quantity at no more than 10% of best-level displayed depth and pass a maximum two-tick spread gate. Trailing matched volume remains explicitly UNMEASURED. No queue or fill simulation is claimed. Observed displayed size is not a promise of execution.

Edge per $1 payout contract is fair probability minus ask. Adjusted edge subtracts fee, uncertainty floor/disagreement, latency, adverse selection and model-risk allowances. All allowances are transparent assumptions; the result is a research candidate, not an instruction to trade. Configuration snapshots and tick sets accompany every record. Fee verification expires after 30 days.

Live Novig capture remains gated by credentials and protocol validation. REST snapshots must not be blindly merged with buffered ticks: the docs do not establish a sequence-number contract. Prefer ordered per-market initial WS books, validate shape against captured messages, bootstrap event lifecycle on reconnect, and invalidate on any continuity doubt. WS consumers process frames sequentially and capture private frames without taking action. A callback exception invalidates through `on_disconnect`; bounded reconnections refresh authentication and resubscribe. Token and private history must remain outside committed files.

Testing covers quantitative arithmetic, semantic reversals and mismatches, absolute book updates, currency units, raw persistence, HTTP boundaries, rate limits and replay hard stops. A full event-driven fill backtester and paper trader are later phases, beyond this cycle.

## Current focus and boundaries

NFL main spreads now lead the research universe. The normalized key uses the **home team's handicap**, so home -3.5 and away +3.5 belong to one market; reversing that sign changes identity. Integers/quarter lines are rejected because proportional de-vig estimates a two-outcome probability without push/split settlement. Only primary prices are normalized; nested alternateLines and unfamiliar market keys never silently replace main lines.

Owls quotes retain raw American odds, source family, metadata.freshness, per-market/book last_update provenance and receipt monotonic nanoseconds. Metadata timestamp or receipt time is never substituted for missing source timestamps. Missing timestamp records can be archived but fail probability freshness checks. The estimate checks both per-quote age and provider freshness age plus elapsed local time. Closely related Pinnacle/PS3838 observations do not pass independent-source consensus validation.

Historical fixtures declare their own provider/scope and stay usable after live configuration changes. Synthetic Owls fixtures use the official SDK's normalized event/book/market envelope, with explicit rules and strike-convention confirmation. Live Owls and Novig schema/coverage validation still awaits credentials. This cycle does not implement a complete simultaneous live feed coordinator or paper-fill engine.
