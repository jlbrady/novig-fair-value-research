# Decision log

2026-09-17 — User explicitly replaced the destination venue with Kalshi.

- Replace OAuth with RSA-PSS signing, UUID outcomes with ticker/YES-NO mapping, order-level minimum-unit books with fixed-point aggregated contract ladders, and absolute PLACE messages with sequenced signed deltas.
- Replace global tick retrieval with market price_ranges. Separate authoritative market activity and reviewed game pregame knowledge; lifecycle uncertainty invalidates both.
- Include series-specific fees and account rounding; default fee verification false. No fee exemption based on pregame, no imported maker rebate or trading order code.
- Require independent reviewed proposition/rules hash rather than parse team meaning from titles/tickers. Archive original memos to preserve provenance; new current documents supersede venue-specific rankings and infrastructure details.
- Retain one-process/Owls/NFL provisional research design, regenerate Kalshi fixtures/schemas and use new mapping/strategy versions. Old local data remain untouched and are not replayed as Kalshi observations.
- Rename package/CLI, env contract and optional local container setup. Keep workspace path/module nfr stable to avoid disrupting the user's running IDE.
- Next: bounded joint authenticated book and contract/fee review, not deployment or purchases.

- Current cycle: add typed full-document settlement provenance and mapping v2. Missing or changed terms/source-rule hashes prevent approval. Distinguish conditional diagnostics from payout-adjusted economic edges.
- Use only evidenced exceptional-probability upper bounds and worst-case payouts for bounded scoring. No empirical bound exists for live NFL contracts, so no live mapping is approved.
- Retain strict quote-age and fee gates while timestamp meanings, account precision and event overrides are unresolved. Skip joint capture for economically eligible markets because none currently qualifies. Demo order integration remains a later separately authorized phase.

- Broaden from NFL to explicit NFL/MLB/NBA/NHL/NCAAF/EPL/UCL/ATP/WTA profiles according to user direction; keep exact aliases/lines/start milestones and exclude ambiguous markets.
- Treat exceptional settlements as an explicit conditional-research assumption; preserve separate execution approval and avoid fabricated rare-event probabilities.
- Replace per-market subscription sequence assumptions with one channel subscription and shared sid sequence routing after real capture disproved the former architecture. Preserve the failed attempt and justify a corrected sample.
- Use event refresh timestamps as an opt-in research freshness basis; record provisional 120s reference and 60s book thresholds without changing default live configuration.

- Adopt KALSHI_GUIDING_PROMPT_UPDATED_2.md with its Autonomous Progress Protocol; retain newer multisport/shared-subscription evidence and existing user restrictions above inherited older state.
- Add offline state clustering and as-of forward diagnostics before spending further provider quota. Censor targets after capture end; never backfill with a later price. Invalid/stale endpoints cannot provide marks. Consecutive states are correlated and bid movement is not execution P&L. Next phase is budgeted longer-window observation.

- 2026-09-17 (longer-window cycle): treat Kalshi `market_lifecycle_v2` as an exchange-wide stream. Only frames naming a selected market/event may create observations; unrelated lifecycle traffic must not trigger re-scoring, and per-sid sequence validation remains strict.
- Rank matched candidates by observed provider event-refresh age before revalidating and watching them, because positional selection repeatedly chose the stalest matched event; record ranking and selection flags in every summary. Selection must not alter the 120s reference or 60s book gates.
- Make post-capture persistence JSON-safe and independent of the analysis pass so a serialization or analysis failure cannot require manual summary recovery, and infer nothing from a failed run.
- Keep freshness evidence separated by clock (source last-update, event refresh, feed aggregate, receipt) and publish observed advance intervals only as poll-cadence-bounded bounds, never as upstream update periods.
- Do not treat a sub-cent positive raw conditional edge (NFL YES +0.00232 against a 0.02/contract fee) as any form of opportunity; no market is approved, and settlement and account precision remain unresolved.
