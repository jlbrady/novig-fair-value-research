# Data source registry

Every source the project uses or evaluated, with its role, access model and current status.
No credential values appear here. Update when a source is added, retired or re-verified.

## In use

| Source | Purpose | Sports / markets | Freshness observed | Auth | Cost | Status |
| --- | --- | --- | --- | --- | --- | --- |
| **Owls Insight — Pinnacle realtime** (`api.owlsinsight.com/api/v1/{sport}/realtime`) | Primary sharp reference; two-sided prices per event, alternate lines included | NFL, MLB, EPL, WTA, ATP (profiles); mainline spreads/totals/moneylines | Aggregate feed age 1–8 s; per-event re-observation clock advances ~23% of polls; price changes concentrate within 1 h of start (4–6% of polls vs 0.04% beyond 3 h) | Bearer API key (`.env`) | Existing monthly allowance (300k units); read-only | Active; per-event `refreshedAt` semantics undocumented — see `OWLS_FRESHNESS_PROBE.md` |
| **Kalshi Trade API — public REST** (`external-api.kalshi.com/trade-api/v2`) | Venue discovery, market metadata, milestones, fee/rule revision, order books | Series: KXNFLSPREAD, KXNFLGAME, KXMLBGAME, KXMLBTOTAL, KXMLBSPREAD, KXEPLTOTAL, KXWTAMATCH, KXATPMATCH … | N/A (request/response) | None for public reads | Free | Active; paginated; beware 429 on bursty pagination (paces ~1 rps) |
| **Kalshi — historical markets** (`/historical/markets`) | Settled-outcome records for calibration and settlement-exception measurement | Same series | Batch; `GET /historical/cutoff` marks the live/historical boundary | None | Free | Active; 1,000 markets / 362 events scanned |
| **Kalshi — public trades** (`/markets/trades`, `min_ts`/`max_ts`) | Executed prices, realised size, venue-response measurement, horizon calibration | Any settled or open market | Per-print timestamps | None | Free | Active; supports pacing windows |
| **Kalshi — signed WebSocket** (`external-api-ws…/orderbook_delta`, `market_lifecycle_v2`) | Synchronised book state and lifecycle | Subscribed tickers | Sub-second book frames; `market_lifecycle_v2` is exchange-wide | RSA-PSS signed handshake | Free | Active; one subscription for all tickers; sequences validated per sid |
| **Retained primary documents** | Rules, fees, contract terms | — | Retrieved 2026-09-17/18 | — | Free | Kalshi fee schedule (`c326a69f…`), FOOTBALLSPREAD/BASEBALLGAMEWIN/KXEPLTOTAL/KXWTAMATCH terms, Pinnacle betting rules (`63d6432…`) |

## Evaluated and not used

| Source | Why not |
| --- | --- |
| **The Odds API** | Incorporation stopped by user instruction; adapter retained only as an optional comparison in `src/nfr/providers.py` |
| **Pinnacle direct API** | The project deliberately does not design around direct access (`PROJECT_PROMPT.md` §7) |
| **Owls line history** (`/api/odds/history`) | Reachable on this entitlement but returned zero data points for three sampled events across two markets; cannot substitute for live capture (`research/owls_history_probe.py`) |
| **Owls props / wide families** | Provider publishes no player-prop markets and no second-half/later-quarter markets; the family screen closed them structurally |

## Blocked or optional

| Source | Requirement | Impact if unavailable |
| --- | --- | --- |
| A sharp source covering **player props / wide Kalshi families** | New data subscription (user authorisation required) | The one reopening condition for the broader hypothesis; without it, wide families are untestable |
| **Kalshi account fee precision / rebate tier** | Account-holder action | Current model conservatively assumes $0.01 alignment with no rebate credit; verified as an upper bound (`docs/agent_research/economics/2026-09-18_kalshi_fee_schedule.md`) |

## Independence and roles

- **Fair value**: Pinnacle via Owls is the single external reference. It is independent of the
  venue's own prices; agreement between the two is evidence, disagreement is an investigation
  target. No second sharp source is currently licensed, so "consensus" weighting is not in use.
- **Venue truth**: Kalshi REST/WS is authoritative for prices, books, fees and settlement;
  historical endpoints are authoritative for outcomes.
- **Freshness discipline**: every observation retains provider, retrieval, normalisation and
  detection timestamps; the reference gate is 120 s on the provider re-observation clock and
  any edge claim additionally requires the price-change clock inside policy.
