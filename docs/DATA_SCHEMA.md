# Canonical and Kalshi schema

Frozen Pydantic models in src/nfr/domain.py define event, market, quote, reviewed mapping, BookLevel, own-order/fill boundaries and fair value. Generated JSON Schemas are under docs/schemas. Decimal values serialize as strings; timestamps must be UTC-aware.

Canonical SPREAD strike is the signed home handicap; HOME/AWAY source points must be equal/opposite and half-point only. Event identity includes exact teams/start, league, full-game period and rules. A venue ticker never substitutes for those semantics.

Mapping: canonical market, Kalshi series/event/market tickers, canonical side represented by YES, rules hash, reviewed flag/version/reason. There are no destination outcome IDs or indices. A reviewed HOME YES maps HOME→yes/AWAY→no; an AWAY YES reverses that mapping. This is allowed only when the proposition and its complement match the two external outcomes including void rules.

BookLevel: side yes/no, dollar Decimal price, Decimal contract count. Snapshot contains subscription sid/seq and optional yes_dollars_fp/no_dollars_fp arrays. Delta contains market_ticker, side, price_dollars, delta_fp; receipt time and sequence state accompany the book. Aggregate levels replace order-level PLACE/CANCEL objects.

Quotes retain raw American/decimal odds, normalized odds, source family, raw record ID, provider/book/market identity, source/provider freshness metadata and local monotonic receipt. Provider cache timestamps are not true source-market event timestamps. Decisions retain full inputs, all fee/risk allowances, hypothetical minimum research quantity, executable side/book state, complete rejection reasons and deterministic ID.

Fee amounts use dollars and contract quantities. Conservative single-fill estimate aligns price*quantity plus six-decimal trade fee to configured account precision, without accumulator rebate assumptions. No fill, P&L or legal position sizing is implied by a candidate.

Raw streams kalshi_rest/kalshi_ws are separate from old stored history; old data are not loaded or relabeled. JSONL remains single-writer, requires truncated-line auditing and duplicate-ID deduplication. Full historical fill/order/settlement replay is a later phase.

## Settlement review and mapping v2

Mapping now embeds typed SettlementReview: full terms URL/SHA256, provider rules URL/SHA256, disposition UNRESOLVED/VERIFIED_BINARY/BOUNDED, reviewed state, evidence and optional exceptional_probability_upper. parse_market checks independently supplied observed document hashes against the review; missing/changed provenance prevents approval. Synthetic fixtures contain explicit fictional document bytes and approvals; they must never become live reviews. Mapping/strategy versions are now kalshi-reviewed-v2 / kalshi-baseline-v2.

Decisions distinguish conditional_binary_edge from economic raw_edge. expected_payout_bounds and edge_basis identify conservative lower-bound scoring; evaluated_contracts records fee quantity. Unresolved settlement sets bounds/raw_edge/estimated_net_edge to null and records UNRESOLVED_SETTLEMENT. JSON Schema includes SettlementReview. Historical v1 decisions retain their original interpretation and must not be merged without version-aware analysis.

Multisport additions: Quote.observed_refresh_timestamp and freshness_basis retain event re-observation separately from price-change source_timestamp; raw event freshness remains in provider_metadata.event_observation. TOTAL uses OVER/UNDER and identical positive half-point strike. Mapping.semantics_validated is distinct from trade approval; research records include terms/fee evidence in config/research_mappings.json. Decisions include conditional_estimated_net_edge, explicit settlement assumption and separate research_decision/research_reasons. Strategy.research_normal_settlement defaults false.

## Observation diagnostics

derived/multisport_observation_analysis.json records unique/duplicate decision counts and per-ticker/contract-side consecutive state counts, candidate episodes and forward diagnostics. Each diagnostic retains origin_id, horizon_seconds, target, status, optional asof_id, nullable bid_movement and reference_movement. CENSORED_CAPTURE_END never supplies a price; OBSERVED_ASOF uses an available receipt-time record, but either movement may remain null due to endpoint validity/age. Amounts are Decimal dollar/probability differences serialized as strings; state counts are correlated diagnostics.
