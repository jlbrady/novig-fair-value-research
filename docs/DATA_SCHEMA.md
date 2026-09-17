# Canonical and Kalshi schema

Frozen Pydantic models in src/nfr/domain.py define event, market, quote, reviewed mapping, BookLevel, own-order/fill boundaries and fair value. Generated JSON Schemas are under docs/schemas. Decimal values serialize as strings; timestamps must be UTC-aware.

Canonical SPREAD strike is the signed home handicap; HOME/AWAY source points must be equal/opposite and half-point only. Event identity includes exact teams/start, league, full-game period and rules. A venue ticker never substitutes for those semantics.

Mapping: canonical market, Kalshi series/event/market tickers, canonical side represented by YES, rules hash, reviewed flag/version/reason. There are no destination outcome IDs or indices. A reviewed HOME YES maps HOME→yes/AWAY→no; an AWAY YES reverses that mapping. This is allowed only when the proposition and its complement match the two external outcomes including void rules.

BookLevel: side yes/no, dollar Decimal price, Decimal contract count. Snapshot contains subscription sid/seq and optional yes_dollars_fp/no_dollars_fp arrays. Delta contains market_ticker, side, price_dollars, delta_fp; receipt time and sequence state accompany the book. Aggregate levels replace order-level PLACE/CANCEL objects.

Quotes retain raw American/decimal odds, normalized odds, source family, raw record ID, provider/book/market identity, source/provider freshness metadata and local monotonic receipt. Provider cache timestamps are not true source-market event timestamps. Decisions retain full inputs, all fee/risk allowances, hypothetical minimum research quantity, executable side/book state, complete rejection reasons and deterministic ID.

Fee amounts use dollars and contract quantities. Conservative single-fill estimate aligns price*quantity plus six-decimal trade fee to configured account precision, without accumulator rebate assumptions. No fill, P&L or legal position sizing is implied by a candidate.

Raw streams kalshi_rest/kalshi_ws are separate from old stored history; old data are not loaded or relabeled. JSONL remains single-writer, requires truncated-line auditing and duplicate-ID deduplication. Full historical fill/order/settlement replay is a later phase.
