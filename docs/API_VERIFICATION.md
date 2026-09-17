# Kalshi API verification — 2026-09-17

Official documentation was retrieved during the pivot. Offline tests validate parsers/signing; no authenticated live observation has occurred.

| Contract | Source / implementation |
| --- | --- |
| Production/demo | [Environments](https://docs.kalshi.com/getting_started/api_environments): production external-api.kalshi.com/trade-api/v2 and external-api-ws.kalshi.com/trade-api/ws/v2; demo external-api.demo.kalshi.co/trade-api/v2 and external-api-ws.demo.kalshi.co/trade-api/ws/v2. |
| Signing | [Auth](https://docs.kalshi.com/getting_started/quick_start_authenticated_requests): RSA-PSS SHA256 with digest-length salt, milliseconds + uppercase method + full root path excluding query; key/timestamp/signature headers. No OAuth endpoint. |
| Books | [WS book updates](https://docs.kalshi.com/websockets/orderbook-updates): orderbook_snapshot then orderbook_delta; sid/seq consistency; yes_dollars_fp/no_dollars_fp levels, price_dollars/delta_fp signed updates. Quantities are contract counts. |
| Channels | [WS guide](https://docs.kalshi.com/getting_started/quick_start_websockets): explicit cmd subscribe, channels orderbook_delta and market_lifecycle_v2; optional private fill/positions channels require explicit subscriptions. Client currently captures public lifecycle/books only. |
| Precision/ticks | [Fixed point](https://docs.kalshi.com/getting_started/fixed_point_migration), [market metadata](https://docs.kalshi.com/api-reference/market/get-market): use dollar strings/fractional counts and market price_ranges. Subpenny markets cannot be handled by an assumed penny-only global table. |
| Rules and lifecycle | [Lifecycle](https://docs.kalshi.com/getting_started/market_lifecycle): market active is distinct from game pregame. Contract rules and reviewed event start determine eligibility; book receipt alone does not certify rules or lifecycle. |
| Fees | [Series](https://docs.kalshi.com/api-reference/market/get-series) exposes fee_type/multiplier. [Official fee PDF](https://kalshi.com/docs/kalshi-fee-schedule.pdf) lists general taker quadratic coefficient .07 with series exceptions. Pregame is not exempt by assumption. Selected series remains unverified in live config. |
| Rounding | [Fee rounding](https://docs.kalshi.com/getting_started/fee_rounding): trade fee rounded up to six dollar decimals, balance alignment/rounding fee and per-order rebate accumulator. Default estimate conservatively uses .01 balance precision without rebates; confirm account clearing/precision before research sizing. |

Public market/event/series/orderbook GETs support raw collection without a private key; WebSocket handshake requires signing. Portfolio reads are signed and currently one-page/incomplete reconciliation boundaries. Cursor pagination, complete reconciliation and live callback coordination remain next-cycle work. Non-200 reads retain raw responses and return sanitized status errors without automatic retries. Rate budgets are account-tier/token-cost dependent; no inherited former-venue rate limits apply.

Owls remains a vendor freshness hypothesis, verified offline against its official 0.20.0 async SDK. No provider subscription, faster feed, premium model or infrastructure purchase occurred. Former venue assumptions are archived, not current evidence.

Fee review must cover the exact event as well as its series, including event-level overrides. `event_fee_update` invalidates readiness pending authoritative fee/rules reconciliation; no live coordinator is claimed. See [Kalshi lifecycle documentation](https://docs.kalshi.com/websockets/market-and-event-lifecycle).

Multisport live verification: /milestones?related_event_ticker confirms selected start times; /events/fee_changes?event_ticker provides selected-event fee override history; /series/fee_changes currently returns series_fee_change_arr. Selected MLB multiplier 0.5 differs from NFL/EPL/WTA 1. Full histories/current metadata were captured; account precision was not confirmed. Live server merges repeated book subscriptions into a shared sid, so client now subscribes once and validates global subscription sequence across books/control messages. The previous per-market subscription design is superseded. See MULTISPORT_RESEARCH_REPORT.md.
