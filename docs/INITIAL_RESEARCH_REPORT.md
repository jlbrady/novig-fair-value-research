# Initial research report — 2026-09-17

**Synthetic offline engineering output only. No live observations, fill simulation, calibration study or profitability evidence.**

Dataset: 12 fabricated replay scenarios, covering hypothetical NFL moneyline and half-point spread markets. Tests deliberately introduce corruption and outages; counts are regression coverage, not empirical failure rates. Identifiers are synthetic; snapshots/deltas follow the documented Kalshi fixed-point contract format. Fees are synthetic approved-series quadratic estimates with conservative balance rounding.

| Scenario | Outcome observations | Candidates | Final home observation reasons |
| --- | ---: | ---: | --- |
| already_repriced | 2 | 0 | SPREAD_TOO_WIDE, EDGE_BELOW_THRESHOLD |
| close | 4 | 1 | BOOK_INITIALIZING, NOT_OPEN_PREGAME, UNKNOWN_FEE_MODEL, INSUFFICIENT_LIQUIDITY, EDGE_BELOW_THRESHOLD |
| disconnect | 4 | 1 | BOOK_DISCONNECTED, UNKNOWN_FEE_MODEL, INSUFFICIENT_LIQUIDITY, EDGE_BELOW_THRESHOLD |
| illegal_tick | 2 | 0 | ILLEGAL_TICK_OR_CROSSED_BOOK |
| incorrect_mapping | 2 | 0 | UNVALIDATED_MAPPING |
| lifecycle_transition | 4 | 1 | BOOK_INITIALIZING, NOT_OPEN_PREGAME, UNKNOWN_FEE_MODEL, INSUFFICIENT_LIQUIDITY, EDGE_BELOW_THRESHOLD |
| missing_snapshot | 2 | 0 | BOOK_INITIALIZING, STALE_BOOK, UNKNOWN_FEE_MODEL, INSUFFICIENT_LIQUIDITY, EDGE_BELOW_THRESHOLD |
| owls_spread_lead_lag | 4 | 1 | SPREAD_TOO_WIDE, EDGE_BELOW_THRESHOLD |
| sharp_moves_first | 4 | 1 | SPREAD_TOO_WIDE, EDGE_BELOW_THRESHOLD |
| source_disagreement | 2 | 0 | INVALID_REFERENCE:source disagreement, EDGE_BELOW_THRESHOLD |
| stale_external | 4 | 1 | STALE_OR_INVALID_REFERENCE_TIMING, INVALID_REFERENCE:stale/future external data |
| suspension | 4 | 1 | BOOK_INITIALIZING, NOT_OPEN_PREGAME, UNKNOWN_FEE_MODEL, INSUFFICIENT_LIQUIDITY, EDGE_BELOW_THRESHOLD |

- Markets discovered: one synthetic canonical event/market per fixture; **zero live markets discovered**.
- Successfully mapped: 36/38 synthetic outcome observations validated; 2 mapping failures, engineered contract/team review mismatches. These are repeated synthetic observations, not distinct mapped real markets.
- Source freshness: observed provider quote ages range 0.0–120.0 seconds by fixture construction. This is not measured feed latency.
- Provider timestamp quality: fixtures use known market last_update timestamps; missing/future timestamps and duplicate pairs have dedicated unit tests. True source-event timestamps remain unavailable.
- Book availability: 28/38 decision observations have synthetic synchronized READY state; remaining states intentionally lack usable books. No authenticated WS snapshot has been observed.
- Candidate discrepancies: 7 of 38 outcome observations pass all synthetic gates. These cannot establish opportunity frequency.
- Raw edge distribution (where ask exists, including rejected observations): min -0.142857, median -0.010000, max 0.122857 per $1 payout. Adjusted edge min -0.226667, max 0.062857; buffers are assumptions.
- Lead/lag example: sharp_moves_first intentionally raises external home probability before an opposing Kalshi bid decreases; home ask rises from .52 to .60 after five seconds. This is a programmed scenario, not an observed lead/lag finding.
- Liquidity: baseline fixture shows 10 payout contracts at best executable level. No queue position, fill probability or persistent live depth is known.

Major data-quality problems and integration blockers: no credentials or live continuity dataset; RSA-authenticated Kalshi WS continuity and production payloads need validation; period/overtime/tie resolution metadata needs review; provider timestamps may be polling artifacts; actual Pinnacle free-tier access is unknown; the provisional 10s provider polling interval may be too slow for lead/lag. Private reconciliation currently reads one page and explicitly reports incomplete.

Rejection reasons (non-exclusive): {'BOOK_DISCONNECTED': 2, 'BOOK_INITIALIZING': 8, 'EDGE_BELOW_THRESHOLD': 28, 'ILLEGAL_TICK_OR_CROSSED_BOOK': 1, 'INSUFFICIENT_LIQUIDITY': 10, 'INVALID_REFERENCE:source disagreement': 2, 'INVALID_REFERENCE:stale/future external data': 2, 'NOT_OPEN_PREGAME': 6, 'SPREAD_TOO_WIDE': 6, 'STALE_BOOK': 2, 'STALE_OR_INVALID_REFERENCE_TIMING': 2, 'UNKNOWN_FEE_MODEL': 10, 'UNVALIDATED_MAPPING': 2}.

Current hypothesis: professional market information may identify persistent pregame dislocations, but this experiment only demonstrates deterministic offline processing. No statistical inference about the economic hypothesis is justified.

Decision: preserve these tests, then prioritize a short authenticated joint recorder validation and metadata/rules audit. Do not expand sources or infer ROI from engineered observations. Costs incurred: $0 paid API/data/cloud purchases; no expensive research-model run launched.

Reproduce with `.venv/bin/python research/first_cycle_report.py`; run a persisted single-scenario replay with `kalshi-research replay tests/fixtures/sharp_moves_first.json`. Decision history lives under ignored `data/`.
