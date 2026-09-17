# Archived Novig-era context — not current Kalshi guidance

# Best Initial Low-Cost External Data Source for a Novig Positive-EV System

## Executive summary

The attached research report frames the problem correctly: this is **not an arbitrage scanner**. It is a systematic fair-value engine that estimates the true probability of a Novig contract from external market information and trades when the executable Novig price is sufficiently far from that estimate after uncertainty, latency, fees, and adverse selection. The report's canonical schema, Novig mapping model, and recommendation to keep the trading loop deterministic are all sound. fileciteturn0file0

After re-evaluating the available data vendors as of **September 17, 2026**, I would change one part of the report's initial recommendation:

> **My first-choice low-cost external feed today would be Owls Insight MVP, starting with its $49.99/month plan, not The Odds API.**

The reason is very specific to your use case. [Owls Insight](https://www.owlsinsight.com/docs) currently documents dedicated **real-time Pinnacle and PS3838 sharp-odds endpoints**, normalized sportsbook data, explicit freshness metadata, historical odds, player props, Python and TypeScript SDKs, and optional WebSocket streaming. The MVP tier is $49.99/month with 300,000 REST requests/month and 400 requests/minute; WebSocket access is an additional $99.99/month, while the $200/month Hall of Fame tier includes one WebSocket connection and unlimited monthly REST requests. Its documentation describes dedicated real-time Pinnacle/PS3838 feeds for major sports, and its WebSocket interface can push changes rather than requiring polling. citeturn13search1turn14search0

That is unusually well aligned with your hypothesis:

\[
\text{sharp external price}
\rightarrow
\text{de-vigged fair probability}
\rightarrow
\text{Novig executable-price discrepancy}
\rightarrow
\text{trade}
\]

The attached report originally favored The Odds API partly because it was inexpensive and included Pinnacle. It remains an excellent **second source and research/backtesting source**, particularly at $30/month, but its official refresh schedule is approximately **60 seconds pre-match and 40 seconds in-play for featured sportsbook markets**, with exchange markets around 20 seconds pre-match and 10 seconds in-play. Those intervals are acceptable for discovering whether multi-minute pregame mispricings exist, but they are far too coarse to evaluate a strategy whose edge may disappear within seconds. citeturn18search0turn17search0

My current ranking is therefore:

| Rank | Initial source | Best starting configuration | Cost-effectiveness | Why |
|---|---|---:|---:|---|
| **First** | **Owls Insight** | MVP REST | **9.2/10** | $49.99 gives dedicated sharp Pinnacle/PS3838 data, history, freshness metadata and broad normalized coverage; optional low-cost WebSocket path. citeturn13search1turn14search0 |
| **Second** | **The Odds API** | 20K or 100K | **8.5/10** | $30–$59, mature/easy API, Pinnacle + Betfair among covered sources, excellent historical snapshots and unusually clear commercial-use rights; major weakness is 40–60-second sportsbook refresh. citeturn18search0turn17search0turn18search1 |
| **Third** | **Odds-API.io** | Solo/Starter REST, then WS if justified | **8.2/10** | ~1-second REST and vendor-advertised sub-100-ms WebSocket delivery, with Betfair Exchange/SingBet and other sharp alternatives; however, Pinnacle is no longer its principal sharp source and historical depth is less transparent publicly. citeturn19search1turn19search2turn19search3 |

There is an important caveat to the first-place recommendation. **Owls Insight appears to be a newer and materially smaller vendor than The Odds API.** Its terms explicitly say availability is not guaranteed and that upstream coverage can change. Its sub-second/sharp-feed performance should therefore be treated as a claim to benchmark, not as an assumption. citeturn15view2 I would exploit its three-day MVP trial and record source timestamps versus local receipt timestamps before depending on it.

Accordingly, the practical recommendation is slightly more nuanced:

> **Start with Owls Insight MVP as the primary live research feed and simultaneously keep The Odds API's free or $30 tier as a slower control/reference feed. Do not pay for WebSocket immediately. Measure how long your candidate Novig edges actually persist. If their half-life is only a few seconds, move Owls to WebSocket; if they survive tens of seconds or minutes, REST may be sufficient.**

One further opportunity is worth pursuing in parallel without blocking development: **apply directly to Pinnacle.** Pinnacle's September 2026 materials now describe a bespoke API available by application to individuals and business partners, and the application specifically asks prediction-market users which exchanges they intend to trade on, required latency, targeted sports and expected turnover. Pricing is variable and not public. If Pinnacle offers you a direct data-only arrangement under $500/month, it could ultimately be preferable to any aggregator. citeturn21search0turn21search2

One terminology point from the attached report should remain in the implementation: Novig is better described as having **no embedded sportsbook vig** than as having universally zero transaction cost. Novig's documented straight-contract fee applies to **live taker** activity, while straight contracts outside live trading and maker activity have different economics. Thus the external-feed latency requirement depends greatly on whether you begin with pregame taking, live taking, or passive quoting. citeturn12view3

## Required data fields and what the source actually needs to provide

The attached report proposes a good canonical market-quote schema. Explicitly, the fields are: fileciteturn0file0

**Canonical event identity:** `canonical_event_id`, `sport`, `league`, `scheduled_start`, `home_team`, `away_team`.

**Canonical market identity:** `market_type`, `period`, `participant_id`, `strike`, `outcome_side`.

**Provider identity:** `provider`, `provider_event_id`, `provider_market_id`, `provider_outcome_id`.

**Pricing:** `odds_decimal`, `implied_probability`, `fair_probability`, `available_size`.

**Timing and state:** `source_timestamp`, `received_timestamp`, `processed_timestamp`, `is_live`, `status`.

**Raw/audit data:** `raw_payload`.

The attached design then separately stores the Novig mapping:

`canonical_event_id`, `canonical_market_key`, `novig_event_id`, `novig_market_id`, `novig_outcome_id`, `novig_outcome_index`, `mapping_version`, `confidence`, and `validated`. fileciteturn0file0

It is important, however, **not to require a vendor to supply every one of those fields**. Several are properly created by your own system.

### Fields the external vendor really needs to provide

The minimum useful feed is:

| Requirement | Why it matters |
|---|---|
| Sport and league | Needed to partition and match events |
| Provider event ID | Stable provider-side identity |
| Scheduled start time | One of the strongest cross-provider matching signals |
| Home/away teams or participants | Event mapping |
| Market type | Moneyline, spread, total, player prop, etc. |
| Period | Full game, first half, quarter, period, etc. |
| Player/participant name or preferably stable ID | Required for player props |
| Strike / line | e.g. `+3.5`, `47.5`, `273.5 passing yards` |
| Outcome semantics | home/away, over/under, yes/no |
| Bookmaker/source identity | Critical for source weighting |
| Decimal or convertible odds | Raw price input |
| **Book/market update timestamp** | Critical for avoiding stale “+EV” signals |
| Live/pregame state | Needed for strategy and Novig-fee logic |
| External liquidity/available size | Valuable for exchanges; optional for ordinary sportsbooks |

Your program should derive `canonical_event_id`, `implied_probability`, `fair_probability`, `received_timestamp`, `processed_timestamp`, and the normalized `canonical_market_key` itself. `raw_payload` is simply the untouched provider response you archive.

For example, if Pinnacle quotes both sides of a two-way market at decimal odds \(O_A\) and \(O_B\),

\[
q_A=\frac{1}{O_A},\qquad q_B=\frac{1}{O_B}
\]

and a simple proportional de-vig gives:

\[
p_A=\frac{q_A}{q_A+q_B},
\qquad
p_B=\frac{q_B}{q_A+q_B}
\]

You therefore **do not need to purchase a vendor's proprietary “fair odds” field**. In the first version I would actually prefer to calculate fair probability yourself so that the methodology is transparent, reproducible, and can later be calibrated against outcomes and closing prices.

### Field coverage by candidate source

Here, **native** means directly represented by the API, **partial** means names/market strings are present but a stable normalized ID or all variants are not assured, and **N/A** means the field is normally not relevant to a fixed-odds sportsbook.

| Source | Event metadata | Market / period / strike | Player/participant identity | Per-source update time | Live state | Liquidity/size | Historical odds |
|---|---|---|---|---|---|---|---|
| **Owls Insight** | Native | Native; broad markets/alternates | Strong; props/stats supported, though normalize IDs yourself across sources | **Native freshness metadata / change timestamps** | Native | Available for some exchange-style sources; not ordinary books | **Yes, MVP+**; archived odds/props/stats and long backfills for selected sports. citeturn14search0 |
| **The Odds API** | Native `id`, sport, start, home, away | Native; featured, periods, alternates and props for supported sports/books | **Partial**: props carry player descriptions; participant endpoint supplies stable IDs for supported participants | **Native `last_update`**, including market-level timestamps for additional markets | Upcoming/live event support | Generally no sportsbook size; exchange back/lay supported but not intended as a depth feed | **Excellent**: featured snapshots from 2020, 5-minute from Sept. 2022; extra markets from May 2023. citeturn17search1turn17search2 |
| **Odds-API.io** | Native | Native main markets and broad bookmaker markets | Partial/endpoint dependent | Native `updatedAt` in documented responses | Native | Stronger for exchanges/prediction markets; vendor advertises depth on some venues | History exists, but public documentation is less transparent on full depth/retention than The Odds API. citeturn19search5turn19search7 |
| **SportsGameOdds** | **Very strong** event/team/player metadata | **Very strong**: 875+ markets advertised, partials, props, alternate lines | **Strong stable player IDs** | Native timestamps | Native | Not generally sportsbook capacity; some exchange/prediction coverage | Pro tier; depth varies by league/tier. citeturn16search5turn16search6 |
| **Pinnacle direct** | Expected strong, but current bespoke response schema is not publicly specified | All Pinnacle odds; configurable sports/feed breadth | Exact schema **unspecified publicly** until access granted | Custom latency product | Prematch + live | Limits/size availability unspecified publicly | Public historical offering unspecified. citeturn21search2 |
| **Betfair Exchange** | Native event/market/selection IDs | Rich exchange market catalogue | Runner/selection IDs | Stream timestamps | Native | **Excellent: back/lay prices and sizes** | Strong Exchange historical service | Technically excellent, but direct live read-only use is specifically restricted. citeturn20search0turn20search1turn20search24 |
| **Sportradar/Betradar** | **Excellent** IDs and metadata | Excellent prematch/live/props | Excellent competitor IDs | Native | Native | Product dependent | Product/contract dependent | Technically institutional-grade, but production economics are opaque for a bootstrap project. citeturn22search8turn22search11 |
| **API-Football/API-Sports** | Excellent sport-specific metadata | Good market catalog | Strong sports/player IDs | Native update fields | Native | No | Very limited odds history despite long statistical history | Very cheap, but odds freshness is poorly suited to your primary strategy. citeturn22search0turn22search4 |
| **Bet365 direct** | Public developer feed not identified | — | — | — | — | — | — | Treat Bet365 as a **bookmaker source obtained through an aggregator**, not as an initial API vendor. Odds-API.io, SportsGameOdds and Owls all advertise Bet365 coverage. citeturn19search5turn16search5turn14search2 |

The largest field-related mistake would be optimizing for the vendor with the most metadata rather than the vendor with the **best combination of sharpness and freshness**. Your initial fair-value model does not need box scores, standings, hundreds of statistical features, or an injury feed. It needs trustworthy external market prices, exact market semantics, and timestamps.

That is why, for this application, a fast Pinnacle/PS3838 feed is more strategically valuable than a much richer but slow sports-statistics API.

## Provider-by-provider comparison

### Core comparison

| Provider | Price relevant to a ≤$500/mo bootstrap | Freshness / update frequency | Access / limits | Sports and markets | Licensing / reliability | Integration judgment |
|---|---:|---|---|---|---|---|
| **[Owls Insight](https://www.owlsinsight.com/docs)** | Bench $9.99; Rookie $24.99; **MVP $49.99**; MVP+WS **$149.98**; Hall of Fame **$200**, including one WS connection | Website advertises **<1s sharp realtime**. Dedicated Pinnacle/PS3838 realtime endpoints on MVP; WS pushes updates on change. | MVP: 300K req/mo, 400 req/min, 15 concurrent. Hall: unlimited monthly, 1,000 req/min. WS add-on has no message cap advertised. | 33 books/markets/exchanges advertised; major US sports, soccer, tennis and others; Pinnacle, PS3838, Circa, retail books, exchanges and prediction markets. | Terms allow subscribed use but prohibit resale/redistribution without consent and explicitly do **not guarantee uninterrupted service**. Coverage can change. | **Best technical fit**, very easy Python integration, but benchmark the young vendor's actual feed latency/continuity before trusting it with money. citeturn13search1turn14search0turn15view2 |
| **[The Odds API](https://the-odds-api.com/)** | Free 500 credits; **$30/20K**; **$59/100K**; $119/5M; $249/15M | Featured sportsbook: 60s prematch/40s live; props/periods ~60s; exchanges 20s/10s. | REST; paid API limit about 30 requests/sec; quota based on markets/regions. | 100+ sports and 100+ bookmakers advertised, including Pinnacle and Betfair in current coverage. | Exceptionally clear terms: commercial apps, derived analytics, indefinite storage and ML use permitted; raw data resale/competing feed prohibited. Operating since 2017. | **Best conservative baseline and historical source**, but too stale for fast lead/lag. citeturn18search0turn17search0turn18search1 |
| **[Odds-API.io](https://odds-api.io/)** | Solo **£49**; Starter £99; Growth £179; Pro £229. WS doubles plan price: Solo+WS £98, Starter+WS £198, etc. Prices are GBP, so I would not pretend the USD equivalent is fixed. | REST claims ~1s update frequency; WS markets **sub-100ms** on pricing page and 50–200ms after line change in its documentation/blog. | REST paid: 5,000 req/hour. WS unlimited realtime events, number of books limited by tier. | 265+ bookmakers, 34 sports, 12,000+ leagues advertised. Current sharp strategy emphasizes **Betfair Exchange, SingBet/SBOBet-type sources and prediction markets**, rather than Pinnacle. | Analytics/modeling permitted; resale/redistribution requires written consent. Vendor advertises 99.9% uptime, but treat it as vendor-reported rather than an audited SLA. | Excellent fast-feed candidate; **verify source quality and provider timestamps in a trial**. citeturn19search0turn19search1turn19search2turn19search3 |
| **[SportsGameOdds](https://sportsgameodds.com/)** | Free; **$99 Rookie**; **$299 Pro**; realtime All-Star is custom/unknown | Free ~10 min; Rookie ~3 min; Pro **sub-minute**; website says odds average ~30–60 sec; WS is All-Star/custom. | 10/50/300 requests per minute respectively; 2,500/100K/unlimited event objects. | 67+ leagues, 28+ sports, 85+ bookmakers; Pinnacle, props, alternates, partial-game markets, prediction markets. | Subscription license; commercial redistribution/derivative rights are more restrictive than The Odds API. Vendor reports 99.9%+ uptime. | Excellent schema and metadata, but **$299 Pro is expensive for data still refreshing on a sub-minute rather than sub-second basis**. citeturn16search5turn16search7turn16search9 |
| **[Pinnacle direct](https://www.pinnacle.com/en/api)** | **Unknown / bespoke** | Custom latency and call rates; pre-match and in-play. | Application and commercial review; exact rate limits contractual. | All Pinnacle odds; configurable feed. | Explicitly application-gated. Pinnacle prohibits unauthorized scraping/automated harvesting outside an authorized written arrangement. | **Apply now, but do not block your build on approval.** Could become #1 if quoted within budget. citeturn21search0turn21search2turn21search14 |
| **[Betfair Exchange API](https://developer.betfair.com/)** | Delayed development key free; live key **£499 one-time activation**, not monthly | Delayed REST snapshots can be 1–180s behind; delayed stream conflates changes every 3 minutes. Live stream is low-latency. | REST/JSON-RPC/Stream. Live key requires verified/funded account. | Broad Betfair Exchange sports; excellent prices and liquidity depth where markets are active. | **Crucial restriction:** Betfair explicitly says live read-only price collection is not permitted; if you do not intend to bet on Betfair, use the delayed key. Commercial use needs appropriate license. | Poor direct choice for a Novig-only reference engine despite excellent underlying data; get Betfair through an authorized aggregator instead. citeturn20search0turn20search1turn20search3turn20search4 |
| **[Sportradar](https://developer.sportradar.com/)** | Trial free; **production price unknown / sales contract** | Odds Comparison Live REST updates ~15–30s; other push/live products contractual. | Trial defaults: 1,000 calls/rolling 30 days, 1 QPS. | Odds Comparison Core now supports 140+ global bookmakers; very broad institutional sports coverage. | Contract-specific commercial licensing/support. Production cost not publicly transparent. | Excellent technology, wrong first purchase for a bootstrap strategy unless sales unexpectedly offers a cheap package. citeturn22search1turn22search8turn22search14 |
| **[API-Football / API-Sports](https://www.api-football.com/)** | Free; **$19 Pro**, **$29 Ultra**, **$39 Mega** for API-Football | Football pre-match odds typically update **every 3 hours**; live odds 5–60s, commonly ~5s. NFL pre-match odds update four times/day. | Football paid plans up to 7,500/75,000/150,000 calls/day; REST. | Very good football metadata; API-Sports has separate sport products. | Cheap developer product; commercial/redistribution specifics should be reviewed for your exact deployment. | Excellent **secondary stats/live-context source**; poor primary price-discovery source for a multi-sport sharp-reference strategy. citeturn22search0turn22search4turn22search6turn22search18 |
| **Bet365 direct** | **Unknown; no public developer odds API identified** | Unspecified | Unspecified | Major global bookmaker, but use through an aggregator. | Do not make undocumented website scraping a dependency. | **Not a direct API candidate.** Owls, SportsGameOdds and Odds-API.io all expose Bet365 through their own feeds. citeturn14search2turn16search5turn19search5 |

### Why Owls Insight changes the initial recommendation

At $49.99/month, Owls MVP exposes an unusually relevant combination: its documentation says MVP unlocks **real-time sharp odds**, including a normalized Pinnacle realtime endpoint and a separate PS3838 realtime endpoint, while also giving access to its historical database. Its Python SDK has both synchronous and async clients, which fits the Python/`asyncio` architecture in your attached design almost perfectly. citeturn14search0

The most important feature is not its 33-source total. It is this narrower path:

```text
Pinnacle realtime
        │
        ├──── optionally PS3838 / Circa / another sharp confirmation
        │
        ▼
your local de-vigging + timestamp checks
        │
        ▼
reference fair probability
```

That is preferable to averaging every sportsbook equally. A soft recreational sportsbook can be useful for consensus information, but it should not automatically receive the same fair-value weight as a sharper market.

There is one economic wrinkle. MVP's **300,000 monthly request cap** sounds large next to its 400-request/minute burst limit, but it averages only about:

\[
\frac{300{,}000}{30\times24\times60}\approx6.94
\]

REST requests per minute if run continuously for a 30-day month.

Thus the MVP REST plan is excellent for **selective pregame polling and proving the signal**, but not for continuously polling dozens of sports every second. One endpoint polled every ten seconds around the clock alone would consume about 259,200 requests per 30-day month.

That makes the upgrade decision unusually clear:

- **MVP $49.99:** build the mapper, collect data, test pregame value.
- **MVP + WebSocket $149.98:** use push updates if the data show second-scale edges.
- **Hall of Fame $200:** likely more economical once you genuinely need high-volume operation because it includes one WebSocket connection and unlimited monthly REST requests. citeturn13search1turn14search0

I would **not** purchase Hall of Fame on day one. The goal is to determine whether faster data actually creates more monetizable EV.

### Why The Odds API remains extremely useful

[The Odds API](https://the-odds-api.com/) has three major strengths over the newer alternatives.

First, its economics are excellent: $30 gets 20,000 credits and $59 gets 100,000; every paid tier includes all bookmakers, markets and historical odds. Pinnacle and Betfair are both listed in current coverage. citeturn18search0

Second, its historical archive is unusually useful for inexpensive research. Featured-market snapshots go back to June 2020, moving from 10-minute to 5-minute intervals beginning in September 2022; additional markets such as player props and period markets have 5-minute historical snapshots from May 2023. citeturn17search1turn17search2

Third, its terms are very friendly to exactly the program you intend to build: they expressly permit commercial applications, indefinite storage, derived values, analytical tools, research and model training, while prohibiting essentially the resale of the raw feed as a competing data service. citeturn18search1

A representative response structure looks like this; this is a shortened schematic based on the documented schema:

```json
{
  "id": "provider_event_id",
  "sport_key": "americanfootball_nfl",
  "commence_time": "2026-09-20T17:00:00Z",
  "home_team": "Home Team",
  "away_team": "Away Team",
  "bookmakers": [
    {
      "key": "pinnacle",
      "last_update": "2026-09-20T16:55:10Z",
      "markets": [
        {
          "key": "spreads",
          "outcomes": [
            {
              "name": "Home Team",
              "price": 1.91,
              "point": -3.5
            },
            {
              "name": "Away Team",
              "price": 1.91,
              "point": 3.5
            }
          ]
        }
      ]
    }
  ]
}
```

The actual API also supports additional period and player-prop market keys; player-prop responses put the athlete name in an outcome description and expose market-level `last_update`, which is useful for your canonical mapper. citeturn17search1turn13search12

The downside is decisive for latency-sensitive strategies: **querying the endpoint every second does not make the upstream source update every second**. If The Odds API refreshes a Pinnacle sportsbook market every 40–60 seconds, your HTTP request can be fast while the information itself remains old. citeturn17search0

That distinction—**HTTP response latency versus underlying source-data age**—should be central to your vendor evaluation.

### Why Odds-API.io is the fast alternative

[Odds-API.io](https://odds-api.io/) is considerably more attractive when speed matters. Paid REST plans allow 5,000 requests/hour and advertise roughly one-second updates. The WebSocket add-on doubles the base plan cost and advertises push delivery with sub-100-ms latency; its WebSocket material says typical updates arrive around 50–200 ms after the bookmaker changes its line. citeturn19search2turn19search3

A documented response has a shape roughly like:

```json
{
  "id": 12345678,
  "home": "Home Team",
  "away": "Away Team",
  "date": "2026-09-20T17:00:00Z",
  "sport": {
    "name": "American Football"
  },
  "league": {
    "name": "NFL"
  },
  "bookmakers": {
    "Betfair": [
      {
        "name": "Moneyline",
        "updatedAt": "2026-09-20T16:58:40Z",
        "odds": [
          {
            "home": "1.800",
            "away": "2.100"
          }
        ]
      }
    ]
  }
}
```

Its current weakness for your particular plan is that its own February 2026 explanation says it moved away from depending on Pinnacle and emphasizes **Betfair Exchange, SingBet and other sharp markets**, along with Polymarket/Kalshi. That is not necessarily bad—the correct benchmark does not have to be Pinnacle—but it means its informational value needs to be tested rather than assumed from the Pinnacle reputation you originally heard about. citeturn19search1

### What to do about direct Pinnacle

Pinnacle is now worth contacting directly.

There are somewhat transitional-looking official materials: an older localized help page stated that public access was unavailable, while Pinnacle's current English API page and its September 1, 2026 help material direct interested users to the API team. The current API page explicitly describes access for both individual customers and business partners and has a dedicated section for **prediction-market applicants**. It requests the exact details relevant to your project: target prediction exchanges, sports/markets, latency requirement and expected turnover. citeturn21search0turn21search2

The current public price is simply:

> **Unknown.**

Pinnacle says cost varies with speed and breadth. citeturn21search2

I would therefore send them a very narrow request:

```text
Use case:
Internal fair-value reference feed for automated trading on Novig

Initial sports:
NFL, NBA, NCAAF/NCAAB, NHL, MLB

Initial markets:
Moneyline, spreads, totals

Need:
Read-only odds
Provider/source timestamps
Prematch first
Live later

Latency:
Quote options for ~1 s and sub-second delivery

Budget:
Request smallest available package
```

Do not scrape Pinnacle while waiting. Its current terms expressly prohibit unauthorized automated data collection and scraping unless covered by a written agreement. citeturn21search14

### Scraping and public feeds

I would place sportsbook scraping near the bottom of the architecture options.

It looks inexpensive because the nominal data price is $0, but its real cost includes selectors/schema changes, bot defenses, IP infrastructure, missing timestamps, inconsistent market naming, failed fetches exactly during high-interest games, and potential terms/licensing issues. Pinnacle, for example, explicitly prohibits automated scraping without authorization. citeturn21search14

Public score/stat feeds can still be useful later for:

```text
event metadata
game state
injuries
lineups
results
model features
settlement verification
```

but they are not a substitute for a sharp market-pricing feed.

Novig's own public historical files are similarly valuable for studying Novig liquidity, trades and daily market behavior, but they cannot provide the independent external fair value you need. Your attached report correctly recommends recording the real-time Novig book yourself from the beginning. fileciteturn0file0

## Novig mapping and system architecture

Novig's current API documentation is sufficiently complete that the destination side is **not unspecified**. It documents REST order operations, WebSocket market/book/lifecycle/private streams, OAuth client-credentials authentication and event/market/outcome metadata. citeturn10view0turn11view0

The normalized data flow should be:

```mermaid
flowchart LR
    A[Owls Pinnacle / PS3838] --> B[External Feed Adapter]
    A2[Optional secondary feed] --> B

    B --> C[Canonical Event + Market Normalizer]
    C --> D[Freshness / Staleness Filter]
    D --> E[De-vig + Fair Value Engine]

    N1[Novig Market Metadata] --> M[Deterministic Novig Mapper]
    C --> M

    N2[Novig Market WebSocket] --> F[Local Executable Order Book]
    M --> F

    E --> G[EV Signal Engine]
    F --> G

    G --> H[Risk + Uncertainty Gate]
    H --> I[Novig REST Execution]

    B --> DB[(Timestamped Event Store)]
    F --> DB
    G --> DB
    I --> DB

    AG[Optional Agent] -. mapping suggestions / anomaly triage .-> M
    AG -. never directly places orders .-> I
```

### Canonical market mapping

Your external adapter should create an internal key roughly like:

```text
NFL
| 2026-09-20T17:00Z
| HOME_TEAM
| AWAY_TEAM
| SPREAD
| FULL_GAME
| no-player
| HOME -3.5
```

and independently create the corresponding Novig key from Novig's metadata.

Novig's official data model is:

```text
Event
  └── Market
        ├── Outcome
        └── Outcome
```

and every order is ultimately placed against an **`outcomeId`**, not merely a market ID. Novig prices outcomes on a probability-like 0.001–0.999 scale. citeturn11view1

The sequence should therefore be deterministic:

```text
external event
    ↓
sport / league
    ↓
scheduled start tolerance
    ↓
home + away identities
    ↓
Novig eventId
    ↓
market type
    ↓
period
    ↓
strike
    ↓
player / competitor where applicable
    ↓
Novig marketId
    ↓
side semantics
    ↓
Novig outcomeId
```

One Novig-specific rule deserves a hard assertion in code: **never infer the outcome from its array position.**

Novig says to use the outcome's `index`. For MONEY and SPREAD, index 0 corresponds to home and index 1 to away; for TOTAL and similar markets, index 0 corresponds to Over/Yes and index 1 to Under/No. Soccer three-way outcomes require special handling because Novig represents home-win, away-win and draw possibilities through separate binary market structures. citeturn11view2

That implies a validation rule such as:

```python
assert mapping.validated is True
assert mapping.novig_outcome_id is not None
assert mapping.market_type == expected_market_type
assert mapping.strike == expected_strike
assert mapping.participant_id == expected_participant_id
```

before an opportunity is even eligible for execution.

### External odds to Novig fair value

Suppose Pinnacle supplies:

```text
Home: 1.80
Away: 2.10
```

The raw implied probabilities are:

\[
q_H=1/1.80=0.5556
\]

\[
q_A=1/2.10=0.4762
\]

These sum to 1.0318 because of bookmaker margin.

A proportional de-vig produces:

\[
p_H=\frac{0.5556}{1.0318}\approx0.5385
\]

\[
p_A\approx0.4615
\]

If the Novig executable ask on the corresponding home outcome is 0.520, the simple gross model says:

\[
EV_{\text{gross}}
=
0.5385-0.520
=
0.0185
\]

or approximately **1.85 cents of expected value per $1 payout contract**, before accounting for estimation uncertainty, latency, transaction costs and adverse selection.

The production rule should therefore not be:

```python
if fair_p > novig_price:
    buy()
```

It should be closer to:

\[
\hat p-x >
C_{\text{fee}}
+C_{\text{latency}}
+C_{\text{model}}
+C_{\text{adverse}}
+k\sigma_{\hat p}
\]

This matters particularly in live trading because Novig documents a probability-dependent live taker fee for straight contracts. citeturn12view3

### Source timestamps are a first-class trading feature

Every incoming price should carry at least:

```python
source_timestamp
provider_received_timestamp  # if vendor exposes one
local_received_timestamp
normalized_timestamp
```

Then calculate:

```python
source_age_ms = (
    local_received_timestamp
    - source_timestamp
).total_seconds() * 1000
```

The signal engine should reject a quote whose data age exceeds the strategy's configured maximum.

This is more important than measuring only how quickly an HTTP endpoint responds.

For example:

```text
HTTP round trip                     60 ms
Vendor received Pinnacle update   1.4 s ago
Your "60 ms feed" is actually     ~1.46 s stale
```

Owls' explicit freshness metadata is therefore unusually useful for this project, assuming your empirical testing confirms it represents the underlying sharp-feed age rather than merely its API-cache age. Its docs distinguish general timestamps from last-odds-change information and expose freshness metadata on sharp realtime endpoints. citeturn14search0

### Novig market-state handling

Novig's global WebSocket tape should not be treated as a complete initial book snapshot. Its documentation says market-specific subscriptions provide an initial `book` state, whereas the global tape supplies subsequent changes without that initial state. citeturn12view1turn12view2

Therefore:

```text
discover Novig market
        ↓
subscribe to specific market
        ↓
receive initial book
        ↓
mark synchronized
        ↓
process incremental updates
        ↓
evaluate external fair value
```

You should also consume the lifecycle channel because suspensions and market-state changes can invalidate a local book. citeturn12view1turn12view2

When a trade signal survives the risk filters, the final request operates on `outcomeId`. A schematic order request based on Novig's documented interface is:

```json
{
  "outcomeId": "NOVIG_OUTCOME_UUID",
  "price": 0.525,
  "qty": 100,
  "currency": "CASH",
  "tif": "PO",
  "flags": "EV001"
}
```

Novig documents `qty=100` CASH units as one $1-payout contract. It also exposes a dynamic tick table through its API, so your execution code should obtain legal ticks rather than hardcoding price increments. citeturn11view3turn12view3

The order path can comfortably remain REST initially. Novig currently documents 64 shared placement requests/second and much larger cancellation/read limits, so your initial bottleneck is unlikely to be Novig's API throughput. citeturn12view0

## Algorithmic versus agentic design

For this system, the correct answer is **algorithmic trading core, optional agentic research/operations layer**.

“Algorithmic” does not mean the model must be primitive. Your fair-value engine can eventually contain calibration models, gradient-boosted trees, Bayesian estimators, market microstructure models or other machine-learning components. The distinction is that the live computation is deterministic from its inputs and can be replayed.

### Why the hot path should be algorithmic

| Dimension | Deterministic algorithmic system | LLM/agent deciding trades |
|---|---|---|
| Latency | Microseconds–milliseconds for arithmetic | Usually materially slower and variable |
| Reproducibility | Same state → same decision | Potentially nondeterministic |
| Probability arithmetic | Exact | Unnecessary risk of arithmetic/reasoning error |
| IDs and market mapping | Exact schema validation | Can hallucinate or conflate similar markets |
| Backtesting | Historical stream can be exactly replayed | Harder to reproduce historical decisions |
| Risk controls | Hard limits are straightforward | Natural-language reasoning is inappropriate for hard safety limits |
| API costs | Negligible | Model calls add cost with no obvious alpha |
| Audit trail | Explicit feature/decision record | Requires preserving prompts/context/model version |
| Schema changes | Requires adapters/rules | Agent may help interpret changes |
| Unknown market labels | Requires new mapping rule | Agent can be useful as a *proposal generator* |

The attached report's architectural recommendation is therefore correct: **the LLM should not be in the external-odds → probability → risk → Novig-order critical path.** fileciteturn0file0

The core should look like:

```python
quote = normalize_external_quote(raw_message)

if quote.age_ms > MAX_FEED_AGE_MS:
    return NO_TRADE

mapping = lookup_validated_novig_mapping(quote.canonical_market_key)

if mapping is None or not mapping.validated:
    return NO_TRADE

fair = fair_value_engine.update(quote)

novig_price = local_book.executable_price(
    outcome_id=mapping.novig_outcome_id,
    desired_size=size,
)

edge = fair.probability - novig_price

required_edge = (
    fair.uncertainty_buffer
    + applicable_fee(novig_price)
    + latency_buffer
    + adverse_selection_buffer
)

if edge > required_edge and risk_engine.approve(mapping, size):
    execution_engine.submit(...)
```

That is exactly the kind of operation computers are better suited to perform directly.

### Where an agent is useful

The agentic layer can nevertheless reduce engineering work considerably.

A new provider might suddenly supply:

```text
"K. Durant Pts O/U 26.5"
```

while Novig represents:

```text
player = Kevin Durant
market = POINTS
strike = 26.5
outcomes = Over / Under
```

An agent can propose:

```json
{
  "player": "Kevin Durant",
  "market_type": "POINTS",
  "strike": 26.5,
  "mapping_confidence": 0.98
}
```

but the agent's proposal should then go through deterministic validation:

```text
Does player ID resolve uniquely?
Does the same player belong to this event?
Does strike equal exactly 26.5?
Does market type belong to an allow-list?
Is event start within allowed tolerance?
Do Novig outcome semantics match?
```

Only once the mapping is explicitly accepted should the core system write:

```text
validated = true
```

Useful agent tasks include API-documentation monitoring, proposing unknown market mappings, explaining rejected orders, clustering failure logs, generating daily strategy reports, investigating why a feed went stale, and suggesting hypotheses for offline backtests.

The rule I would adopt is:

> **An agent may propose state; deterministic code must validate state; only deterministic code may change capital exposure.**

Some sports-data companies now expose MCP interfaces—Sportradar, for example, has an MCP server aimed at AI clients—but that is primarily useful for developer/research workflows, not a reason to put an agent in your trading loop. citeturn22search2

## Ranked recommendation and integration checklist

### Best overall initial choice: Owls Insight MVP

**Cost-effectiveness score: 9.2/10**

My score weights the factors that actually matter for *this* project: sharp-reference quality, 30%; freshness, 25%; price, 15%; field/market coverage, 10%; history, 10%; integration quality, 5%; and contractual/reliability transparency, 5%. It is therefore not a generic API ranking.

Owls scores highest because its $49.99 MVP tier is almost tailor-made for your initial hypothesis: **dedicated real-time Pinnacle and PS3838 reference feeds, normalized odds, historical data and Python integration without an enterprise sales contract**. citeturn14search0turn13search1

The strongest reason to buy it is not “more sportsbooks.” It is that it lets you test whether:

\[
\Delta_t
=
p_{\text{sharp},t}
-
p_{\text{Novig},t}
\]

predicts:

\[
p_{\text{Novig},t+\tau}
-
p_{\text{Novig},t}
\]

for \(\tau=1,5,10,30,60\) seconds.

That is the core empirical question underlying your strategy.

**Caveats:** Owls is newer, its uptime is not guaranteed in its terms, upstream coverage can change, and the published sub-second/sharp-feed description is still something you should validate empirically. Its terms also prohibit sharing/reselling/redistributing the API data without prior consent. citeturn15view2

I would therefore treat the first subscription as an experiment rather than a permanent infrastructure decision.

### Best conservative baseline: The Odds API

**Cost-effectiveness score: 8.5/10**

The Odds API is the lowest-risk conventional choice. It is inexpensive, has operated since 2017, documents 100+ sports and bookmakers, includes Pinnacle and Betfair in its current coverage, gives you excellent historical snapshots, has simple JSON and extremely permissive terms for internal analytics and derived models. citeturn18search0turn18search1

Its chief problem is one you cannot engineer around:

\[
\text{sportsbook refresh}=40\text{–}60\ \mathrm{seconds}
\]

for the core live/pregame sportsbook markets. citeturn17search0

Thus I would use it for:

```text
historical research
slow pregame EV signals
secondary price sanity checks
provider-outage fallback
cross-checking Owls mappings
calibration datasets
```

rather than make it the only source for second-scale lead/lag trading.

A particularly inexpensive arrangement is:

```text
Owls MVP             $49.99/mo
The Odds API 20K     $30.00/mo
--------------------------------
Total                $79.99/mo
```

That gives you one fast sharp-focused source and one slower, mature, historically rich independent aggregator for under $80/month before compute.

For early research, you can even keep The Odds API on its 500-credit free tier and pay only for Owls. citeturn18search0

### Best faster alternative: Odds-API.io

**Cost-effectiveness score: 8.2/10**

Odds-API.io is the best third choice when your data prove that latency is more important than historical depth.

Its £49 Solo and £99 Starter plans both provide 5,000 REST requests/hour with advertised approximately one-second updates. Adding WebSocket doubles the relevant plan price; the vendor advertises sub-100-ms WebSocket latency and unlimited pushed realtime events. citeturn19search2turn19search3

I would choose it over The Odds API specifically when the observed signal looks like:

```text
t = 0 s     sharp market moves
t = 2 s     Novig still stale
t = 6 s     Novig starts adjusting
t = 12 s    edge mostly gone
```

A 60-second feed cannot trade that phenomenon.

Current Odds-API.io materials emphasize Betfair Exchange, SingBet and other sharp/exchange prices rather than Pinnacle, so I would first determine empirically whether its selected sharp sources are as predictive of Novig's next price as the Pinnacle feed you can obtain from Owls. citeturn19search1

### Providers I would not buy initially

**SportsGameOdds Pro:** technically attractive and very easy to integrate, but $299/month for sub-minute rather than sub-second updates is an awkward point on the price/performance curve for this particular strategy. Its richer player metadata could become valuable later if player props become the primary opportunity set. citeturn16search5turn16search9

**Sportradar/Betradar:** excellent institutional infrastructure but production pricing remains contract/sales driven. Its self-service trial is only 1,000 calls per rolling 30 days at 1 QPS, while its Odds Comparison Live REST product updates around 15–30 seconds. It is difficult to justify before you can quantify what premium data are worth to you. citeturn22search1turn22search14

**Betfair direct:** excellent underlying market and liquidity data, but Betfair explicitly says a live key may not be used merely for read-only price collection; a user collecting data without intending to place Betfair bets should use the delayed key, whose price snapshots can lag 1–180 seconds and whose Stream API batches delayed updates at three-minute intervals. That makes direct Betfair badly matched to a Novig-only strategy. citeturn20search1turn20search3turn20search4

**API-Football:** fantastic value at $19–$39 if you need sports statistics, injuries, fixtures, or soccer game state, but three-hour pre-match odds refresh makes it inappropriate as the main fair-price source. Its live odds can update much faster, but live odds history disappears after matches, requiring you to record everything yourself. citeturn22search4

**Bet365 direct:** do not architect around it. Use Bet365 through whichever authorized data aggregator you select.

**Direct Pinnacle:** absolutely pursue it, but regard it as an **upgrade path rather than a dependency** until Pinnacle actually approves your use case and gives you a price. Its present API page is unusually encouraging for exactly a prediction-market trading application, so I would apply at the beginning of the project. citeturn21search2

### Integration checklist for Owls Insight

For the initial implementation, I would deliberately constrain scope to **pregame NFL/NBA/NCAAF/NCAAB/NHL/MLB moneylines, spreads and totals** rather than immediately ingest every sport and prop.

**Feed setup.** Subscribe to Owls MVP and use its three-day trial first. Create a Python adapter around the official async SDK. Query only Pinnacle initially, optionally recording PS3838/Circa as additional reference observations. Keep raw payloads alongside normalized rows. Owls documents both Python/TypeScript SDKs and sportsbook filtering. citeturn14search0

**Timestamping.** For every update persist the provider's market/update timestamp, Owls freshness/change metadata where supplied, and your own monotonic receipt timestamp. Reject observations beyond a configurable age limit.

**Normalization.** Convert each source into your attached report's canonical schema:

```python
CanonicalQuote(
    sport="NFL",
    league="NFL",
    scheduled_start=...,
    home_team=...,
    away_team=...,
    market_type="SPREAD",
    period="FULL_GAME",
    participant_id=None,
    strike=-3.5,
    outcome_side="HOME",
    provider="owls:pinnacle",
    provider_event_id=...,
    provider_market_id=...,
    odds_decimal=1.91,
    source_timestamp=...,
    received_timestamp=...,
    is_live=False,
    raw_payload=...
)
```

The rest—`canonical_event_id`, `implied_probability`, `fair_probability`, processing timestamp and normalized mapping key—belongs to your own system. fileciteturn0file0

**Novig discovery.** Authenticate using Novig's client-credentials flow, load events and markets, and build an explicit mapping table. Do not trade a mapping until it has passed deterministic validation. Novig currently documents 30-minute access tokens and production/QA REST infrastructure. citeturn11view0

**Novig market state.** Subscribe to each relevant Novig market-specific WebSocket channel to acquire its initial book, and process incremental changes plus lifecycle messages thereafter. Use the global tape as an incremental feed rather than your sole initialization mechanism. citeturn12view1turn12view2

**Fair-value calculation.** Begin with source-specific proportional de-vigging. Do not immediately construct an elaborate machine-learning model. Record the individual Pinnacle fair probability as well as any consensus value. Treat closely related feeds as correlated rather than pretending every listed bookmaker is an independent vote.

**Signal recording before trading.** For every apparent opportunity store:

```text
reference fair probability
reference source
reference source age
Novig bid/ask
available Novig size
raw edge
expected fee
market type
time until start
signal timestamp
Novig price after 1s
Novig price after 5s
Novig price after 30s
Novig price after 60s
event result
```

This allows you to ask whether the “edge” predicts **future market movement**, which gives you feedback much faster than waiting solely for final game outcomes.

**Shadow-test REST latency.** Keep Owls on MVP REST initially. Measure the distribution of candidate-edge lifetime. The upgrade criterion should be empirical:

```text
If median useful edge lifetime >> REST feed age:
    keep $49.99 MVP

If edges consistently disappear in a few seconds:
    trial MVP + WebSocket

If the system needs broad continuous streaming:
    compare $149.98 MVP+WS with $200 Hall of Fame
```

Because Hall of Fame includes unlimited requests and one WebSocket connection, the extra $50.02 over MVP+WS can become economically sensible once you truly run a high-volume system. citeturn13search1turn14search0

**Paper execution.** Replay the same deterministic signal/risk code against recorded books before sending real orders. Include legal Novig tick rounding, observed latency, actual available quantity, partial fills, stale source rejection and applicable live fees.

**Tiny live execution.** When the data demonstrate positive forward-price movement, use very small real positions to estimate fill quality and adverse selection. A model that predicts Novig's next price but cannot fill before that repricing occurs does not have monetizable EV.

**Vendor-validation checkpoint.** After a few weeks, compare:

\[
\text{Pinnacle age}_{Owls}
\]

against:

\[
\text{Pinnacle age}_{TheOddsAPI}
\]

and compare each source's ability to predict subsequent Novig prices. Do the same with Betfair/SingBet through Odds-API.io if necessary. The winner should be determined by **realized information advantage per dollar**, not by the vendor's advertised latency.

The resulting low-cost starting architecture is therefore:

\[
\boxed{
\text{Owls Pinnacle feed}
\rightarrow
\text{your own de-vigging}
\rightarrow
\text{canonical market mapping}
\rightarrow
\text{Novig realtime book}
\rightarrow
\text{uncertainty-adjusted EV test}
\rightarrow
\text{deterministic execution}
}
\]

with:

\[
\boxed{
\text{The Odds API}
\rightarrow
\text{history + independent sanity check}
}
\]

and, outside the trading path:

\[
\boxed{
\text{optional agent}
\rightarrow
\text{mapping suggestions, anomaly investigation, reporting}
}
\]

That is the configuration I would fund first. It keeps the initial external-data bill around **$49.99/month with one primary source, approximately $79.99/month with a paid secondary baseline, or about $150–$200/month only after the evidence says push-level freshness is worth paying for**. The more expensive institutional providers should not enter the stack until your recorded data can quantify exactly how many basis points of additional executable EV their greater speed or coverage would buy. citeturn13search1turn18search0