# Archived Novig-era context — not current Kalshi guidance

# Research focus update — 2026-09-17

Both new memos change the research priorities, not the evidence standard. NFL pregame main spreads now lead; Owls Pinnacle REST now supplies the primary external boundary. No paid upgrades or live execution have been initiated.

The category memo explicitly supplies no measured Novig handles, depth distributions or strategy returns. Its NFL/soccer/MLB ranking is therefore a useful experiment ordering, not proof of market quality. This implementation keeps one sport first, lists EPL/UCL main totals next strategically, MLB moneylines as a daily-data challenger and NBA spreads as a rotation challenger. It does not activate markets by season dates or implement the memo's capital sleeve percentages.

The data-source memo provides a concrete hypothesis: a dedicated sharp feed may preserve price information that a 40–60s polling aggregator loses. The new Owls adapter can test that hypothesis through raw capture, quote timestamps and independent provider freshness. Pinnacle is the only requested source; PS3838 is not an independent vote merely because it is a separate endpoint. The Odds API stays as an optional control; automatic subscriptions, broad polling and WebSocket upgrades are absent.

Spread mapping adds a real modeling constraint: sportsbook proportional de-vig is a two-sided baseline; it cannot supply an unconditional binary win probability when a push or split payout is possible. Consequently only half-point spreads pass, and settlement/overtime/void rules plus Novig strike orientation still require review. A missing strike convention leaves mapping unvalidated. This is stricter than the category memo's broad spread recommendation and preserves the governing requirement for identical executable contracts.

Suggested initial experiment settings are 10s Owls REST cadence, five requests and 15s maximum reference age. The CLI runs one request only. Existing uncertainty, latency, adverse-selection and model-risk allowances stay conservative; the memo's 1.5-cent example is not empirical justification for reducing them. Candidate liquidity gates now cap the hypothetical minimum research quantity at 10% of best-level displayed size and require at most two legal ticks of spread. Trailing matched volume is explicitly unknown.

Offline validation covers SDK auth/path and raw-before-parse persistence, American conversion, freshness rejection, HTTP/schema failures without retries, signed strikes, pushes/quarter lines, unreviewed rules/conventions, reversed indices, related sources and depth limits. `tests/fixtures/owls_spread_lead_lag.json` processes a synthetic source-first spread move through mapping/de-vig/book/decision history. It demonstrates engineering behavior only.

Credentials next: populate the ignored `.env` with OWLS_INSIGHT_API_KEY and Novig client ID/secret (or clarify the granted authentication contract). First validate one response from each venue, dynamic ticks, per-market initial snapshot and resolution semantics; then build a quota-bounded joint recorder. Real Novig WS initial snapshot shape and complete reconciliation remain open from the prior cycle.
