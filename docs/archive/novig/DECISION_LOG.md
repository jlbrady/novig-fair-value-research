# Archived Novig-era context — not current Kalshi guidance

# Decision log

2026-09-17 — First cycle

- Use one primary worker and one process; do not provision infrastructure, buy feeds or build trading endpoints.
- Package logical components under `src/nfr` to avoid generic top-level Python package collisions. Use Python 3.12+, asyncio, httpx, websockets and Pydantic.
- Begin with provisional NFL pregame full-game MONEY. Reject period/participant/strike/settlement mismatch and reversed outcome indices. Support totals/spreads only after explicit semantics and tests are added.
- Use The Odds API on the hyphenated official domain. The initial adapter requests only configured bookmakers and markets. It records one request at a time and stores quota headers; no paid service was used.
- Use exact event/team/time matching; prefer missing a market over fuzzy matching. Missing live period/rule data remains unvalidated.
- Persist raw/normalized/decision JSONL with full deterministic input snapshots and stable hashes. Defer PostgreSQL and Parquet storage until volume warrants migration.
- Use proportional de-vig and equal-weight consensus only for explicitly enabled fresh sources; retain all estimates and fail on material disagreement. Uncertainty is an assumed floor, not statistical proof.
- Model binary asks as complements of opposing bids and quantities as `qty / 100`; PLACE is absolute remaining size. Lifecycle interruption/disconnect clears books and requires resynchronization.
- Stub WS snapshot normalization and complete paginated reconciliation until credentials establish actual contracts; document authentication discrepancies instead of inventing fields.
- Report synthetic fixture metrics separately from any future live dataset. This cycle tests correctness, not alpha.

## 2026-09-17 — Focus revision from new research

- Read both new supporting memos; retain governing prompt precedence and read-only first-cycle limits. Do not interpret bankroll, model-cost scores or tiny-live recommendations as authorization.
- Promote Owls Insight's dedicated Pinnacle REST feed to primary because it permits measuring sharper/fresher information with the user's planned credentials. Vendor speed remains unverified; do not purchase a plan or WebSocket add-on.
- Promote NFL **main full-game spreads**, initially half-point only, ahead of the original moneyline baseline. Home-signed strike is canonical; require a reviewed Novig HOME_HANDICAP convention and matching rules before accepting a real mapping.
- Keep EPL/UCL totals second strategically, MLB moneylines as a possible near-term daily validation challenger, and NBA spreads as a rotation challenger; avoid enabling several sports at once or trusting unverified seasonal schedule claims.
- Keep The Odds API implementation as optional slower control; no second-source subscription or automatic fallback is enabled. Same-book feeds and Pinnacle/PS3838 family relationships must not manufacture independent consensus evidence.
- Add raw American-price provenance, SDK-validated capture boundaries, independent provider freshness and receipt monotonic timing, missing/stale metadata rejection, and conservative depth/spread research gates. Leave uncertainty and economic buffers unchanged because new reports contain no measured calibration or executable-edge evidence.
- Use mapping/strategy versions exact-v2/baseline-v2 to distinguish revised semantics and decision hashes; replay retains original fixture scope independently of active provider configuration.
- Defer integer/quarter-line fair probabilities, soccer rule mapping, allocation, live sizing, paid upgrades and fill simulation. Next experiment is a bounded joint authenticated recorder audit.
