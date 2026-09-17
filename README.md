# Kalshi fair-value research

Read-only research pipeline: Owls Pinnacle odds → exact canonical market → reviewed Kalshi YES/NO proposition → de-vig/freshness → synchronized executable book → fee-adjusted opportunity log → deterministic replay. [docs/KALSHI_GUIDING_PROMPT.md](docs/KALSHI_GUIDING_PROMPT.md) governs scope and defines the current goal; the initial prompt is retained for history. No order-placement, cancellation, paid subscription management or live-trading command exists.

NFL pregame half-point main spreads are the provisional first target. Kalshi-specific coverage, contract rules and liquidity must be measured before adopting earlier sport rankings. EPL/UCL totals, MLB moneylines and NBA spreads are staged research challengers, not enabled markets. Integer/quarter lines, props, futures, combos and live taking remain out of scope.

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest -q
.venv/bin/kalshi-research replay tests/fixtures/owls_spread_lead_lag.json
.venv/bin/python research/first_cycle_report.py
```

Python >=3.12; tested on 3.13.5. `requirements-dev.lock` records validated versions. Package/CLI now use Kalshi branding; internal `nfr` module path stays stable. The existing workspace directory name is historical and need not change to run the project.

Copy `.env.example` to ignored `.env`. Set OWLS_INSIGHT_API_KEY for the primary external recorder. Kalshi public discovery does not need credentials; private reads and WebSocket books require KALSHI_API_KEY_ID and KALSHI_PRIVATE_KEY_PATH pointing to the ignored local RSA PEM file `secrets/kalshi-private-key.pem`. Production and demo keys are separate. Never commit key material.

```bash
.venv/bin/kalshi-research record-owls-once
.venv/bin/kalshi-research record-kalshi-once --series-ticker REVIEWED_SERIES_TICKER
```

Each command is bounded to one external snapshot or two public Kalshi discovery reads. The Kalshi command records series fees plus one market page and reports whether pagination is incomplete. It does not select a series from an invented ticker or approve mappings. The optional slower control command `record-odds-once` requires ODDS_API_KEY.

Live configuration intentionally has `rules_confirmed: false` and `fee_verified: false`. Mapping needs a reviewed canonical proposition tied to market/event tickers and a hash of rules_primary/rules_secondary. YES can map to HOME or AWAY; NO is accepted as its counterpart only for a verified exhaustive binary with matching void rules. Fees require selected-series review, fee multiplier/type and account precision. Synthetic fixtures assert these facts only for regression tests.

Kalshi quantities are decimal contract counts, not cents or minimum currency units. WS state requires initial snapshots and consecutive subscription sid/seq; duplicates, gaps, reconnects and lifecycle uncertainty invalidate it. REST books remain raw observations and are never silently merged into sequenced WS state. Fee estimates include a conservative rounding debit without assuming accumulator rebates; unknown fee types fail closed.

Raw/normalized/opportunity history is ignored under data/. Replays append duplicates with stable decision IDs; deduplicate by ID for research. Old venue history remains on disk but is not read by Kalshi replay. No cloud/database resources were provisioned. Dockerfile provides an optional local development image; no deployment occurs automatically.

See [architecture](docs/ARCHITECTURE.md), [API verification](docs/API_VERIFICATION.md), [plan](docs/RESEARCH_PLAN.md) and [report](docs/INITIAL_RESEARCH_REPORT.md). Original memos remain clearly marked historical in docs/archive/novig.

Fee review must cover the exact event as well as its series, including event-level overrides. `event_fee_update` invalidates readiness pending authoritative fee/rules reconciliation; no live coordinator is claimed. See [Kalshi lifecycle documentation](https://docs.kalshi.com/websockets/market-and-event-lifecycle).

Optional local container: `docker build -t kalshi-fair-value-research:local .` then `docker run --rm kalshi-fair-value-research:local`. Dependencies use the validated lock as constraints; credentials and raw data are excluded from the image.

[First live integration audit](docs/LIVE_INTEGRATION_AUDIT.md) records successful authentication/snapshot capture and the exceptional-settlement blocker. Live candidate approval remains disabled.

[Current cycle report](docs/CURRENT_CYCLE_REPORT.md): settlement provenance/bounds and bounded discovery diagnostics. Reproduce historical overlap with `.venv/bin/python research/overlap_audit.py`; `--refresh-source` explicitly permits one new Owls snapshot. No live comparison is approved.
