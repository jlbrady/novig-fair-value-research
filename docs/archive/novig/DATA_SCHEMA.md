# Archived Novig-era context — not current Kalshi guidance

# Data schema and timing

Pydantic frozen models with forbidden extra fields define the canonical contract in `src/nfr/domain.py`; generated JSON Schemas are in `docs/schemas/`. Decimal values serialize as strings to preserve arithmetic. UTC-aware timestamps are mandatory.

| Record | Semantic identity and required provenance |
| --- | --- |
| Event | sport, league, exact UTC scheduled start, home/away team identity, period, settlement rules; content-derived canonical event ID |
| Market | event, type, period, participant and strike; content-derived canonical key |
| Quote | market, provider, bookmaker/source, provider event/market/outcome identifiers, side, decimal odds plus raw odds/format, source family, provider freshness/metadata, receipt monotonic ns, source/receipt/processed times, timestamp-kind, lifecycle flags and raw payload ID |
| Mapping | canonical market, Novig event/market IDs, each outcome's ID/index/team, validation flag, reason, version |
| Order/book | market/outcome/order IDs, CASH quantity in minimum units, bid price, book state, last receipt, market and event lifecycle |
| Fair value | market/side, per-source de-vig probability and age, full input quotes, consensus, uncertainty proxy, method/version, validity/reason |
| Decision | complete mapping/fair/book/config/tick inputs, bid/ask/size, each allowance, raw/net edge, threshold, decision and reasons, content-derived decision ID |
| Own order/fill | typed future reconciliation boundaries; authoritative completeness is not assumed from one REST page |

Raw JSONL stores provider, opaque payload, local receipt, metadata, and SHA-256 ID. Odds adapter retains response text even on HTTP failure. Only usage/status/duration metadata is kept; the request URL containing the API key is omitted. Normalized data references raw IDs. Opportunity logs contain both sides and all rejections when valid quote observations exist. Provider normalization failures get a separate rejection stream; missing quotes cannot produce a meaningful price comparison.

`t0` is provider `last_update` where available, **not a verified underlying sportsbook event time**. Market timestamps take precedence over bookmaker-level fallbacks and the distinction is retained. `t1` is local receipt, `t2` strategy decision (plus separate processing time), and `t3` acknowledgment/fill is absent in this read-only cycle. Request elapsed time uses monotonic nanoseconds; historical ordering uses supplied UTC receipt timestamps. Clock skew/future timestamps are rejected conservatively. No source latency claim follows from HTTP duration.

Initial matching is exact, including start time. There is no fuzzy team matching or automatic tolerance. Display names act as a provisional reviewed identity vocabulary, not globally reliable participant IDs. Unrecognized aliases and missing period/rules metadata fail closed. Novel markets and settlement-rule differences require a reviewed mapping version before expanding support.

History is local and single-writer; JSONL has no multi-process transactional guarantees. A crash can leave a truncated final line, which analytical readers must flag rather than silently fill. Duplicate decision IDs are observations of replay repetition, not independent opportunities. Retain raw files and all rejected observations for audit. Optional Parquet/DuckDB dependencies are provided, but no export or database is needed to validate this first cycle.

## Spread identity

Canonical SPREAD strike is the signed **home handicap**, shared by HOME and AWAY quotes. The paired source line must be equal and opposite. Only finite half-point lines pass the present binary model. Novig strike anchoring is accepted only with a reviewed HOME_HANDICAP convention; unknown orientation is unvalidated. Main-line selection uses the primary outcome point; alternateLines remain in raw storage. League, teams, exact start, rules, period and participant must still match independently.

Owls source timestamps prefer explicit market.last_update and otherwise book.last_update. `provider_freshness_age_seconds` is retained separately and ages forward from receipt; top-level freshness never replaces event-specific quote age. `provider_received_monotonic_ns` names a **local receipt clock reading**, not a provider-side receipt timestamp, and is meaningful only within the same process/session. Unfamiliar provider extras are preserved in raw payloads and metadata, not interpreted as canonical semantics.

Decision v2 adds near-touch contracts, spread in legal ticks, observed displayed-participation capacity and explicit UNMEASURED trailing-volume status. These are research observations, not live position-size approvals. Canonical decision hashes include v2 mapping/strategy versions and all input fields, so new-engine hashes may differ from first-cycle baseline hashes.
