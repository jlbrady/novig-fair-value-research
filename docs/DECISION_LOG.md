# Decision log

2026-09-17 — User explicitly replaced the destination venue with Kalshi.

- Replace OAuth with RSA-PSS signing, UUID outcomes with ticker/YES-NO mapping, order-level minimum-unit books with fixed-point aggregated contract ladders, and absolute PLACE messages with sequenced signed deltas.
- Replace global tick retrieval with market price_ranges. Separate authoritative market activity and reviewed game pregame knowledge; lifecycle uncertainty invalidates both.
- Include series-specific fees and account rounding; default fee verification false. No fee exemption based on pregame, no imported maker rebate or trading order code.
- Require independent reviewed proposition/rules hash rather than parse team meaning from titles/tickers. Archive original memos to preserve provenance; new current documents supersede venue-specific rankings and infrastructure details.
- Retain one-process/Owls/NFL provisional research design, regenerate Kalshi fixtures/schemas and use new mapping/strategy versions. Old local data remain untouched and are not replayed as Kalshi observations.
- Rename package/CLI, env contract and optional local container setup. Keep workspace path/module nfr stable to avoid disrupting the user's running IDE.
- Next: bounded joint authenticated book and contract/fee review, not deployment or purchases.
