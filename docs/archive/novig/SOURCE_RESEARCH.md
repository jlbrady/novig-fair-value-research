# Archived Novig-era context — not current Kalshi guidance

# Building a High-Volume Positive-EV Trading System for Novig

## Executive summary

The opportunity you are describing is better framed as **systematic fair-value trading against Novig**, not arbitrage. The core problem is:

> Estimate the true probability of a Novig outcome more accurately and/or faster than the price currently available on Novig, then repeatedly trade when the expected edge exceeds execution, model-error, and adverse-selection costs.

That distinction materially changes the system design. You do **not** need an LLM continuously hunting for combinations of offsetting bets. You need a low-latency, deterministic market-data and execution system with a well-calibrated probability engine.

Novig is particularly interesting for this approach. Its API exposes REST order placement, real-time WebSocket order-book/lifecycle/private streams, market and event metadata, positions and fills, and public historical trade data. Novig prices contracts as probabilities from 0.001–0.999, with a $1 payout convention, so for a contract bought at price \(x\) and true win probability \(p\), the basic pre-fee expected value is simply \(p-x\) per $1 payout contract. citeturn19view0turn20view0

There is, however, an important correction to the idea that Novig is categorically “no vig.” Under Novig's current fee schedule, **non-live straight trades are not charged the live taker fee, and makers are not charged that taker fee; live takers currently incur a probability-dependent trading fee**. Novig's August 2026 changelog also says makers may receive a portion of the live taker fee under its maker-credit program. Thus a pregame +EV strategy can be close to a pure \(p-x\) exercise, while an in-play taker strategy has a materially higher hurdle. citeturn4view0turn16search1

The highest-value initial strategy is therefore probably **not building a sports prediction model from box scores**. It is:

1. obtain one or more reasonably sharp external market feeds;
2. de-vig and combine them into a calibrated reference probability;
3. map those markets deterministically to Novig contracts;
4. monitor Novig's executable order book in real time;
5. trade only when the difference between reference fair value and executable Novig price exceeds a statistically justified safety threshold;
6. eventually progress from taking stale/dislocated prices to selectively posting maker quotes around your estimated fair value.

The economics favor this progression because betting markets themselves contain enormous amounts of aggregated information. Research on sports-betting models has found that **probability calibration can matter more for wagering profitability than classification accuracy**, while recent work continues to show that market prices are formidable benchmarks for predictive models. citeturn17academia14turn17search6

### The core recommendation

**Use an algorithmic system for anything that touches market data, probabilities, risk, or orders. Use an agent only outside the trading hot path.**

An LLM/agent is poorly matched to the critical loop because the loop requires deterministic arithmetic, state consistency, exact market identification, milliseconds-to-seconds reaction times, and reliable order reconciliation. An agent can instead help classify previously unseen markets, investigate anomalies, summarize daily performance, propose mapping rules, inspect logs, and monitor API documentation. All agent output affecting trading should pass deterministic validation before being used.

That conclusion is reinforced—not proved, but reinforced—by emerging empirical work testing autonomous LLM wagering agents: the recent KellyBench study found that the evaluated frontier-language-model agents lost money on average in its sports-betting environment. citeturn17search11

For a small budget, I would **not** begin with Sportradar/Betradar, an expensive institutional feed, a Kafka-based distributed platform, machine-learning infrastructure, or an autonomous trading agent. A sensible prototype can be built around:

**Python + asyncio + WebSockets + httpx + PostgreSQL/DuckDB + Parquet + one inexpensive external odds API + Novig's native WebSocket/REST API.**

A realistic initial market-data budget is roughly **$0–$100/month**, moving into the low hundreds only if the prototype demonstrates that faster/sharper source data improves realized EV. The Odds API starts free and has paid plans at $30 and $59/month; Odds-API.io advertises faster offerings beginning around £49/month; SportsGameOdds has free/$99 tiers but its inexpensive tiers update too slowly for line-chasing. citeturn22search0turn18view2turn22search1

The most important investment during the first three months is actually **data collection**. Begin recording every external price update, every relevant Novig book update, every signal, and every hypothetical order from day one. Novig publishes useful daily trade/market files, but those do not replace a timestamped historical full order-book and external-feed dataset suitable for realistic execution backtesting. citeturn4view8turn4view9

## Market-data landscape and provider economics

The data vendor decision depends on what type of +EV strategy you intend to run.

For a slower pregame model looking for discrepancies that survive tens of seconds or minutes, a $30–$100/month polling API may suffice. For a strategy whose edge comes from reacting to a Pinnacle/Betfair move before Novig reprices, **source freshness becomes part of the alpha**, and a feed updated every 30 seconds or five minutes is not an adequate production source regardless of how inexpensive it is.

### Provider comparison

| Provider | Indicative current cost | Latency / refresh | Coverage relevant to this project | Historical data | Auth / limits | Assessment |
|---|---:|---|---|---|---|---|
| **Novig NBX** | No public API-data price listed; credentials must be obtained from Novig | WebSocket described as sub-second | Native Novig events, markets, books, trades, orders, fills | Daily public executed-trade and market files; not a historical full-book replay | OAuth 2.0; placement 64 req/s, cancels 512/s, most reads 256/s | Essential execution + destination feed. citeturn19view0turn20view3turn4view8 |
| **The Odds API** | Free 500 credits; $30/20K; $59/100K; $119/5M; $249/15M per month | Polling API; not a low-latency streaming product | 100+ sports/books; includes Pinnacle and Betfair among listed sources | Historical snapshots back to 2020; 5-min intervals from Sep. 2022 | API key; published frequency limit about 30 calls/s; usage charged by markets/regions | **Best low-cost prototype choice**, especially pregame. Too coarse for true sub-second reaction strategies. citeturn22search0turn5search7 |
| **Odds-API.io** | Free access constrained/paused for new keys on current page; paid roughly £49 Solo, £99 Starter, £179 Growth, £229 Pro | Vendor advertises ~1-sec REST updates; WebSocket add-on advertises sub-100-ms latency | 265+ bookmaker sources advertised; sharp/exchange sources require paid plans | Public pricing material does not make historical depth as clear as The Odds API | API key; paid plans advertise ~5K requests/hour; WS add-on doubles plan price | Interesting next step if reaction speed proves valuable; validate observed timestamps/latency before paying. citeturn18view2turn10search6 |
| **SportsGameOdds** | Free; $99 Rookie; $299 Pro; custom | Free 10-min; Rookie 3-min; Pro sub-minute; custom streaming | 85+ books advertised; Pinnacle appears in Pro | Historical data on Pro; expanded history custom | 10/min free; 50/min Rookie; 300/min Pro | Excellent prototyping/schema breadth; low-cost tiers are **too stale for fast reference-price trading**. citeturn22search1 |
| **Betfair Exchange API** | Development/delayed access free; official developer page lists £499 activation for live betting API access | Exchange Stream API is designed for low-latency updates | Deep exchange market data where Betfair has liquid markets | Historical exchange data service, with data going back to roughly 2015 | App key/session auth; weighted read limits; transactional protections | Potentially very strong sharp-price signal, particularly where markets are liquid. Up-front API activation makes it less attractive for the first prototype. citeturn6search3turn7search1turn7search5 |
| **Pinnacle direct API** | Not generally available to public customers | Historically attractive as a sharp reference | Strong bookmaker reference | Depends on access | Pinnacle currently states Betting API access is not offered to the general public | Do **not** design around obtaining a direct Pinnacle key. Get Pinnacle through an authorized aggregator instead. citeturn10search3turn10search1 |
| **Sportradar / Betradar** | Production pricing is sales/contract based; trial available | Live products advertise sub-second delivery | Institutional sportsbook, prematch, props, live odds and probabilities | Product/contract dependent | Trial documented at 1,000 requests/30 days and 1 QPS; production limits contractual | Technically strong but **poor small-budget fit** unless economics later justify enterprise data. citeturn11search0turn11search2turn11search5 |
| **OpticOdds / similar institutional aggregators** | Generally sales/custom pricing publicly | Vendors advertise sub-second/push feeds | Broad sportsbook coverage | Vendor/product dependent | Contract dependent | Worth evaluating only after you can quantify the dollar value of feed speed; otherwise likely overkill. citeturn0search2 |
| **Betstamp / similar aggregators** | Public enterprise-style material; transparent low-end pricing limited | Vendor advertises fast aggregated data | Broad book coverage; Novig/prediction-market coverage may be available | Product dependent | Contract dependent | Useful potential consolidation provider, but not my first choice for a bootstrap system without transparent economics. citeturn0search7 |

The pricing above should be treated as **September 17, 2026 public pricing**, not a permanent fact; vendor plan structures change frequently.

### Why Pinnacle still matters without a Pinnacle API

There is an important separation between **sportsbook inventory** and **API-provider inventory**. You may want Pinnacle as an input even though Pinnacle itself is no longer a practical retail API provider.

Pinnacle's official support material says its Betting API is not currently offered to the general public, whereas multiple data aggregators include Pinnacle in their feeds. citeturn10search3turn22search0turn22search1

For the first system I would favor a reference basket such as:

\[
\{\text{Pinnacle},\text{Betfair},\text{Circa},\text{other liquid books}\}
\]

rather than blindly averaging DraftKings, FanDuel, Caesars, BetMGM, and every recreational book equally.

The question is not “which sportsbook has the best odds?” It is:

> Which source tends to incorporate new information first, and how predictive is each source's current price of the eventual efficient market price and outcome?

Those weights should ultimately be learned from your own data.

### Recommended purchasing sequence

For a small bankroll, the economic priority should be:

| Stage | Data spend | Recommendation |
|---|---:|---|
| Research / ingestion | $0 | Novig + free odds API + record data |
| Initial live paper trading | ~$30–$60/mo | The Odds API 20K/100K plan, depending polling breadth |
| Serious pregame prototype | ~$50–$150/mo | Add or test a faster source containing Pinnacle |
| Proven latency-sensitive strategy | ~$100–$500/mo | Trial fast WebSocket/push providers against actual realized edge |
| Only after demonstrated scale | Enterprise | Sportradar/OpticOdds/custom direct feeds |

The governing rule should be **incremental data cost versus incremental realized EV**, not “buy the fastest feed available.”

If a $200/month feed makes your reference probability 1–2 seconds fresher but your bankroll generates only $80/month of additional expected return from that speed, it is economically irrational even if technically superior.

## Novig API, market structure, and compliance surface

Novig's current developer stack is unusually appropriate for an automated trading implementation. Official documentation describes separate REST, WebSocket, and GraphQL interfaces, with REST intended for order/account operations and WebSockets for real-time books and events. The docs explicitly advertise sub-second WebSocket delivery. citeturn19view0

### Data model

Novig's hierarchy is:

```text
Event
  └── Market
        ├── Outcome 0
        └── Outcome 1
```

Each market has exactly two mutually exclusive/exhaustive outcomes, and **orders are submitted against `outcomeId`, not `marketId`**. Prices are probability-like contract prices from 0.001 through 0.999 and represent the stake for a $1 payout. citeturn20view0

Crucially, do not infer outcome meaning from array position. Novig explicitly says to use the outcome's `index`: for MONEY/SPREAD, index 0 is home and index 1 away; for TOTAL and similar markets, index 0 is Over/Yes and index 1 Under/No. This is precisely the sort of mapping mistake that can turn an otherwise correct +EV strategy into a systematic losing strategy. citeturn20view1

Three-way soccer markets deserve special care: Novig models possible results as separate binary Yes/No markets rather than assuming that the No side of “home wins” means “away wins.” citeturn20view1

### Authentication and infrastructure

Novig documents OAuth 2.0 client-credentials authentication. You request a client ID/secret from Novig, exchange them for a JWT access token at its token endpoint, and use that token as a Bearer credential. The documented token lifetime is 30 minutes. Novig's documentation says its production and QA infrastructure are hosted in AWS `us-east-1`. citeturn2view1

Relevant current addresses include:

```text
REST production:
https://api.novig.com/nbx/v2

REST QA:
https://api-qa.novig.us/nbx/v2

Token:
https://api.novig.com/nbx/v1/auth/emm-token

WebSocket production:
wss://api.novig.com/tape

GraphQL:
https://gql.novig.com/v1/graphql
```

Novig documents GraphQL as public/no-auth for its query interface but has also explicitly marked that API for deprecation and says users should migrate toward NBX. **Do not build a new production trading system around GraphQL.** citeturn4view6

### Important API capabilities

| Function | Interface / route | Relevant operational detail |
|---|---|---|
| Authentication | `POST /nbx/v1/auth/emm-token` | OAuth client credentials; JWT lifetime documented at 30 min. citeturn2view1 |
| Place one order | `POST /emm/orders/place` | 64 placement requests/s shared with batch endpoint. citeturn3view0turn20view3 |
| Batch orders | `POST /emm/orders/batch` | Current endpoint documentation allows **up to 256 orders/request**. citeturn3view1 |
| Cancel orders | `DELETE /emm/orders/...` | Shared cancellation budget 512 requests/s. citeturn20view3 |
| Kill switch | `emm/kill` | One invocation per 30 seconds. citeturn20view3 |
| Open markets / event markets | EMM market/event routes | Event-screening routes permit up to 1,024 requests/s. citeturn20view3 |
| Tick table | `GET /emm/ticks` | Must be fetched dynamically; invalid ticks are rejected. citeturn20view2 |
| Global book tape | WS channel `tape` | Subsequent book events for all markets, **no initial snapshot**. citeturn20view4 |
| Per-market order book | WS `{marketId}` | Sends initial `book` state followed by updates. citeturn20view4 |
| Market lifecycle | WS `lifecycle` | Needed to track live/closed/suspended lifecycle transitions. citeturn2view3turn16search1 |
| Own order/fill updates | WS `private` | Real-time private placements/fills/cancels after authentication. citeturn4view4 |
| Historical public exchange data | `data.novig.com` daily files | Executed trades + market snapshots/OHLC; published daily. citeturn4view8turn4view9 |

Novig's rate limits are actually generous enough that your early constraint is much more likely to be **data quality, capital, or signal quality than API capacity**. Order placement is currently 64 requests per second, cancellation 512/s, event reads 1,024/s, and ordinary reads 256/s. The docs make clear that these are shared budgets by endpoint class. A subtle integration trap is that `Retry-After` and rate-reset values are expressed in **milliseconds**, despite many generic HTTP libraries expecting `Retry-After` in seconds. citeturn20view3

### Orders and execution semantics

The order-placement API accepts:

```json
{
  "outcomeId": "OUTCOME_UUID",
  "price": 0.525,
  "qty": 100,
  "currency": "CASH",
  "tif": "PO",
  "flags": "EV001"
}
```

The important concepts are:

- `price`: contract probability/price;
- `qty`: minimal currency units; for CASH, 100 corresponds to one $1-payout contract;
- `GTC`: good until cancelled;
- `GTT`: good until a specified TTL;
- `IOC`: immediate or cancel;
- `FOK`: fill or kill;
- `PO`: post-only, rejecting rather than immediately taking liquidity. citeturn3view0

For market making, `PO` is particularly useful because it gives you a deterministic guarantee against unintentionally crossing the book.

An important architectural detail from Novig's documentation is that a successful REST response means the order was **accepted/queued for processing**, not necessarily that it executed. The authoritative state should therefore come from private WebSocket updates and periodic REST reconciliation rather than treating the POST response as a fill. citeturn3view0turn4view4

Novig uses a dynamic non-uniform tick table. The current table has very fine increments near probability extremes and wider increments through much of the center, but Novig explicitly says not to hardcode it: fetch `/emm/ticks` and snap intended prices to a legal tick. citeturn20view2

### Streaming design

The correct bootstrap procedure is not simply:

```text
subscribe global tape
→ build order book
```

because the global `tape` channel sends subsequent changes but **not an initial order-book state**. For markets you intend to trade, subscribe to their market-specific channels to obtain initial books, then apply incremental updates. citeturn20view4

A robust state machine should therefore look like:

```text
discover market
     ↓
fetch/subscribe market
     ↓
receive initial book
     ↓
mark local state READY
     ↓
apply PLACE/CANCEL updates
     ↓
listen simultaneously to lifecycle
     ↓
invalidate/resync on lifecycle transition or sequence uncertainty
```

Novig has recently changed some live-market behavior. Its August 2026 changelog says the previous five-second taker speed bump was removed, meaning incoming eligible orders can match immediately. It also documents event lifecycle transitions that may drain resting orders when an event goes live. That makes lifecycle handling—not just order-book handling—mandatory for production execution. citeturn16search1

### Fees change the live strategy

For one $1 payout straight contract, Novig currently defines the live taker fee as:

\[
F(x)=x(1-x)\times 0.03
\]

where \(x\) is the fill probability/price. citeturn4view0turn16search1

At 50¢:

\[
F(0.50)=0.5(0.5)(0.03)=0.0075
\]

or **0.75 cents per $1 contract**.

That sounds tiny, but a 1% theoretical edge becomes only about 0.25% after a 0.75% live taker fee before accounting for adverse selection or model uncertainty.

For example:

\[
p_{\text{fair}}=0.510,\quad x=0.500
\]

Raw EV:

\[
0.510-0.500 = +0.010
\]

After live taker fee:

\[
0.010-0.0075=+0.0025
\]

The theoretical edge falls by 75%.

This is why I would start **pregame**, then investigate live market making, and make aggressive live taking the last strategy category.

Novig's current changelog states that makers are not charged the live taker fee and that eligible live makers receive a maker credit equal to 50% of the taker fee. One documentation page appears to contain inconsistent historical percentages, so production code should not hardcode the rebate: treat the current fee endpoint/changelog as authoritative and make fees configurable. citeturn4view1turn16search1

### Historical data

Novig's public-data service publishes anonymized daily exchange files. Its trade files include timestamps, market/outcome IDs, league, market type, maker/taker side, quantity and trade cost; market files contain market-level statistics such as volume/open interest and OHLC-style information. citeturn4view8turn4view9

This is useful for:

- liquidity studies;
- spread/volume studies;
- trade-arrival modeling;
- maker/taker behavior;
- event-level profitability validation.

It is **not enough for a faithful microstructure backtest**, because executed trades and daily snapshots cannot reproduce every quote, cancellation, queue position, or external-market update.

Start creating your own event log immediately.

### Legal and Terms-of-Service constraints

Novig operates its exchange through Ludlow Exchange, LLC, which is registered with the CFTC as a designated contract market. citeturn15search1

That does **not** mean every person in every jurisdiction may automatically use every Novig feature. Novig's own program terms require applicable eligibility, location and account verification, and its promotional rules impose additional restrictions. citeturn16search8

There are two especially relevant automation details:

- Novig's points-program terms say trades executed programmatically/automatically are not eligible to accrue promotional points. citeturn16search6
- Its deposit-program terms say promotional Trade Credits may not be deployed through programmatic/automated trading. citeturn16search8

The existence of a documented order API clearly anticipates programmatic users, but **API availability is not itself a blanket legal or contractual authorization for every account type, jurisdiction, strategy, or promotional balance**. Before live deployment, obtain API credentials directly from Novig and verify the current Member Agreement, Rulebook/API conditions, location eligibility, automated-trading restrictions, and whether your account falls under any market-maker/entity provisions. Novig maintains its current legal-policy collection separately from the developer documentation. citeturn16search10

## Positive-EV strategy and statistical methodology

The central object should be a **fair-value engine**.

Suppose Novig offers a Yes outcome at an executable price \(x\). If your information set implies fair probability \(p\), then for one $1-payout contract:

\[
EV_{\text{gross}}=p-x
\]

For a pregame straight contract with no applicable transaction fee:

\[
EV_{\text{net}}\approx p-x-C_{\text{slippage}}-C_{\text{model}}
\]

For a live taker:

\[
EV_{\text{net}}
=
p-x-x(1-x)c
-C_{\text{slippage}}
-C_{\text{latency}}
-C_{\text{model}}
\]

where the documented current live fee coefficient is \(c=0.03\). citeturn4view0

The critical issue is therefore **how accurately you estimate \(p\)**.

### Reference-market fair value

For an initial system, let sharp external markets supply most of the information.

For decimal odds \(O_i\), raw implied probability is:

\[
q_i=\frac{1}{O_i}
\]

For a simple two-way market with quoted probabilities \(q_A,q_B\), a first-pass proportional de-vig is:

\[
p_A=\frac{q_A}{q_A+q_B},
\qquad
p_B=\frac{q_B}{q_A+q_B}
\]

This is not necessarily the statistically optimal de-vigging model, but it is much better than comparing Novig prices directly against vig-loaded sportsbook implied probabilities.

Next combine sources. A useful formulation is a weighted average in log-odds space:

\[
\operatorname{logit}(p^*)
=
\frac{
\sum_j w_j(t)\operatorname{logit}(p_j)
}{
\sum_j w_j(t)
}
\]

with:

\[
w_j(t)=
w_{j,\text{quality}}\,
w_{j,\text{liquidity}}\,
e^{-\lambda \Delta t_j}
\]

so stale observations decay automatically.

The weights should eventually depend on:

- historical predictive quality of the provider/book;
- market type and sport;
- observed liquidity;
- whether the quote actually changed recently;
- age of the feed observation;
- disagreement with other sharp sources;
- time until start;
- live/pregame state.

Do **not** hardcode “Pinnacle = 70%, everyone else = 30%” without testing it.

### A better decision rule than “edge > 1%”

A naive system would place a trade whenever:

\[
p^*-x>0.01
\]

A much stronger system treats fair value as an estimate with uncertainty:

\[
\hat{p}\pm \sigma_{\hat p}
\]

Then require:

\[
\hat p-x >
k\sigma_{\hat p}
+
C_{\text{fee}}
+
C_{\text{latency}}
+
C_{\text{adverse selection}}
+
M
\]

where \(M\) is an additional model-risk margin.

For example, an estimated 1.5% edge is not compelling if historical error for that market class is ±3%. A 0.8% edge may be much more compelling when three sharp, fresh and independent sources agree within 10 basis points.

This is one reason **probability calibration** matters. A model that is “60% accurate” is not automatically useful. If its 60% probabilities resolve only 53% of the time, expected-value calculations built on those probabilities are systematically wrong. Empirical sports-betting research has found calibration-based model selection can outperform accuracy-based selection for wagering applications. citeturn17academia14

Track at minimum:

\[
\text{Brier}=\frac1N\sum_i(p_i-y_i)^2
\]

and log loss:

\[
-\frac1N\sum_i
[y_i\ln p_i+(1-y_i)\ln(1-p_i)]
\]

plus reliability diagrams such as:

```text
Predicted probability    Actual frequency
0.50–0.52                ?
0.52–0.54                ?
0.54–0.56                ?
...
```

### Strategy families worth testing

| Strategy | Basic signal | Needed speed | Data requirement | Main risk | Priority |
|---|---|---|---|---|---|
| **External fair-value discrepancy** | Novig executable price differs from sharp de-vigged consensus | Seconds can be enough pregame | Sharp sportsbook/exchange prices + Novig book | Incorrect mapping/reference calibration | **Highest** |
| **Reference-market lead/lag** | Sharp source moves and Novig has not yet repriced | Sub-second to few seconds | Timestamped source changes + Novig WS | Feed latency makes apparent edge stale | **High after baseline** |
| **Passive market making** | Quote around estimated fair value and earn spread/credits | Sub-second book reaction desirable | Full Novig book + fair-value stream | Adverse selection / inventory | **High later** |
| **Cross-market consistency** | Related Novig markets imply inconsistent probabilities | Seconds | moneyline/spread/total/props + structural model | Correlation/model misspecification | Medium |
| **Order-book microstructure** | imbalance, trade intensity, cancellations predict near-term fair value | Milliseconds–seconds | Full locally captured tape | Overfitting, spoof-like transient signals | Medium/later |
| **Independent sports model** | Your statistical model disagrees with market | Minutes or longer | historical stats, injuries, lineups | Beating mature market consensus is difficult | Later |
| **Pure arbitrage** | guaranteed cross-platform payoff | Variable | executable quotes everywhere | operational/capital constraints | **Not the target strategy** |

That final row is deliberately included only to distinguish it from what you actually want.

### Lead/lag as a likely source of edge

A particularly plausible signal is:

```text
Pinnacle/Betfair fair probability
            moves 51.0% → 53.0%

                  ↓

Novig best available Yes still = 51.5%

                  ↓

Estimated transient edge ≈ 1.5%
```

The question is whether that apparent 1.5% is **real at the moment your order reaches Novig**.

That requires measuring four separate timestamps:

\[
t_0=\text{source event time}
\]

\[
t_1=\text{your receipt time}
\]

\[
t_2=\text{decision time}
\]

\[
t_3=\text{Novig acknowledgement/fill time}
\]

Then:

\[
L_{\text{feed}}=t_1-t_0
\]

\[
L_{\text{compute}}=t_2-t_1
\]

\[
L_{\text{execution}}=t_3-t_2
\]

A vendor saying “100 ms API latency” is much less important than **source-to-decision staleness**. If the vendor itself learned about the Pinnacle move 1.8 seconds late, a 50-ms HTTP response does not make it a 50-ms market-data feed.

Record both provider timestamps and local monotonic timestamps wherever possible.

### Market-making version

Eventually, the most interesting Novig-specific strategy may be **reference-price-driven market making**, particularly given no maker taker-fee burden and the current maker-credit program. citeturn16search1

If your fair probability is 0.527 and the book is:

```text
Best bid: 0.515
Best ask: 0.535
```

instead of paying 0.535, you might post:

```text
bid 0.520 or 0.525
```

subject to the legal tick table.

But the expected value of a maker order is not simply:

\[
p-q
\]

because you do not get filled randomly. You disproportionately get filled when somebody else knows or reacts to information that makes your quote bad.

A useful conceptual model is:

\[
EV_{\text{maker}}
=
P(\text{fill})
\times
[
p_{\text{post-fill}}-q
+
\text{maker credit}
]
-
C_{\text{adverse}}
-
C_{\text{inventory}}
\]

The relevant \(p\) is therefore closer to **expected fair value conditional on getting filled**, not fair value at the moment you submit the order.

This is the classic adverse-selection problem.

Measure after every maker fill:

\[
\Delta_{1s}=p_{\text{ref},t+1s}-q
\]

\[
\Delta_{5s}=p_{\text{ref},t+5s}-q
\]

\[
\Delta_{30s}=p_{\text{ref},t+30s}-q
\]

If these are systematically negative, you are being picked off even if your theoretical submission-time model says the trades were +EV.

### Line movement and market-making signals

Useful features for a later model include:

\[
\text{reference divergence}=p_\text{ref}-p_\text{Novig}
\]

\[
\text{source dispersion}=\operatorname{std}(p_1,\ldots,p_n)
\]

\[
\text{book imbalance}
=
\frac{Q_\text{bid}-Q_\text{ask}}
{Q_\text{bid}+Q_\text{ask}}
\]

along with:

- source price velocity;
- source that initiated the move;
- number of independent sources subsequently confirming it;
- Novig spread width;
- depth at each tick;
- trade-arrival intensity;
- cancellations immediately before trades;
- last-trade direction;
- quote age;
- event time-to-start;
- pregame versus live status;
- recent volatility;
- league/market type;
- your current inventory.

The first model for these features does **not** need to be a neural network. Logistic regression, isotonic calibration, gradient-boosted trees or even empirically derived lookup tables can provide considerably better interpretability and reduce the probability that you discover a phantom historical pattern.

### Capital allocation

Do not interpret “high volume” as “bet the largest possible number of contracts.”

For a binary contract bought at price \(x\) with true probability \(p\), full Kelly can be derived from the binary payoff structure, but in practice **fractional Kelly plus hard exposure caps** is far safer because \(p\) is estimated rather than known.

A robust implementation might use:

\[
f=\alpha f_{\text{Kelly}},
\qquad
\alpha \in [0.1,0.25]
\]

and then further cap exposure by:

```text
per trade
per market
per game
per team/player
per league
simultaneous correlated cluster
daily loss
```

Ten allegedly independent +EV bets on alternate lines from the same NFL game may actually represent one highly concentrated bet.

### Backtesting correctly

Sports trading strategies are exceptionally easy to overstate through backtesting mistakes. Published betting research has repeatedly demonstrated how data errors, methodological choices, and out-of-sample deterioration can erase apparently profitable anomalies. citeturn17academia15

Your backtest needs to be **event driven**, not based on one closing line per event.

A single training record should conceptually be:

```text
10:14:21.126  Pinnacle fair 0.518 → 0.526
10:14:21.341  aggregator receives update
10:14:21.355  model fair = 0.524
10:14:21.357  Novig ask = 0.510
10:14:21.359  strategy signal = +1.4%
10:14:21.365  send order
10:14:21.412  Novig ack
10:14:21.415  partial fill
10:14:21.440  external fair = 0.528
...
```

Simulate at minimum:

- external-feed staleness;
- your measured network latency;
- legal Novig tick rounding;
- partial fills;
- quantities actually available;
- order queue assumptions;
- cancellations;
- rejected post-only orders;
- lifecycle suspensions;
- live fees;
- maker credits only where actually eligible;
- stale data;
- correlated positions.

Use **walk-forward time splits**, not random train/test samples:

```text
train weeks 1–8 → validate week 9
train weeks 1–9 → validate week 10
train weeks 1–10 → validate week 11
...
```

Random splitting leaks market regimes and temporal structure.

Evaluate more than ROI:

| Metric | Why it matters |
|---|---|
| realized P&L | Ultimately necessary |
| EV at entry | Did the system act according to model? |
| closing-line value | Useful intermediate diagnostic |
| reference-price change after execution | Measures adverse selection |
| calibration / Brier / log loss | Validates probabilities |
| fill rate | Determines whether theoretical maker EV is monetizable |
| P&L per unit turnover | Detects fake “high-volume” success |
| max drawdown | Capital survivability |
| source latency by provider | Determines whether paying for faster data is justified |
| edge by market/league/time bucket | Detects where the strategy actually works |

## Architecture: algorithmic core with a constrained agentic layer

The correct architecture is a **streaming/event-driven algorithmic trading engine**, with optional LLM assistance outside the execution path.

```mermaid
flowchart LR
    A[Pinnacle via aggregator] --> N[Normalizer]
    B[Betfair / other sharp feeds] --> N
    C[Other sportsbook feeds] --> N

    VWS[Novig WebSocket<br/>book / lifecycle / private] --> S[Market State Engine]
    VREST[Novig REST<br/>markets / positions / orders] --> S

    N --> M[Canonical Market Mapper]
    M --> F[Fair Value Engine]
    S --> F

    F --> Q[Signal Engine]
    Q --> R[Deterministic Risk Engine]
    R --> E[Execution Engine]
    E --> VREST

    VWS --> DB[(Event Log / PostgreSQL)]
    N --> DB
    F --> DB
    Q --> DB
    E --> DB

    DB --> BT[Replay / Backtester]
    DB --> MON[Monitoring & Alerts]

    AG[Optional LLM Agent] -. anomaly triage .-> MON
    AG -. proposes mappings .-> M
    AG -. research / reports .-> BT

    AG -. no direct order authority .-> X[Deterministic validation boundary]
```

### Why not make the core agentic?

An LLM adds almost no desirable property to:

```python
if fair_probability - executable_price > threshold:
    if risk_check():
        submit_order()
```

but adds several undesirable ones:

- nondeterministic output;
- variable response time;
- external model/API dependency;
- harder reproducibility;
- greater operational surface;
- possibility of hallucinating identifiers or market semantics;
- materially harder audit trails.

A trading system should be able to replay a historical event stream and obtain the same decision every time.

That requirement strongly favors:

```text
same state + same input
          ↓
same order decision
```

over an autonomous language-model decision maker.

The recent KellyBench results, in which tested frontier-model betting agents lost on average, provide additional reason not to delegate probability/risk decisions to a general-purpose LLM without rigorous evidence. citeturn17search11

### Where an agent actually helps

A constrained agent can add real value in slower tasks.

For example:

```text
New external market:
"Patrick Mahomes Passing Yards O/U 273.5"

                 ↓
Agent proposes:
sport=NFL
market_type=PASSING_YARDS
player=Patrick Mahomes
strike=273.5
side semantics=OVER/UNDER

                 ↓
Deterministic validator:
✓ player identity exact
✓ event exact
✓ scheduled start tolerance
✓ market type allow-listed
✓ strike exact
✓ outcome index verified

                 ↓
mapping accepted
```

Useful agent tasks include:

- proposing mappings for unknown naming conventions;
- identifying suspicious unmapped markets;
- explaining why a trading halt triggered;
- summarizing API/rejection errors;
- generating daily P&L/edge diagnostics;
- classifying anomalous logs;
- monitoring provider documentation/changelogs;
- producing research hypotheses from stored results.

The agent should **never be allowed to invent an outcome ID and pass it directly to the execution API**.

### Minimal tech stack

You do not need distributed infrastructure initially.

| Component | Recommendation | Why |
|---|---|---|
| Language | **Python 3.12+** | Excellent async/API/data ecosystem; fast enough at this scale |
| Async networking | `asyncio`, `httpx`, `websockets` | REST + concurrent streaming |
| Models/validation | `pydantic` / dataclasses | Explicit schemas and type checking |
| Live state | In-process typed objects | Avoid unnecessary network hop |
| Operational DB | PostgreSQL | Orders, fills, mappings, system state |
| High-volume history | Parquet + DuckDB | Cheap, extremely convenient analytical replay |
| Analysis | Polars/Pandas, NumPy, SciPy, scikit-learn | More than enough initially |
| Deployment | Docker + one Linux VPS/EC2 instance | Low complexity |
| Monitoring | structured JSON logs + Prometheus/Grafana later | Begin simple |
| CI/tests | pytest + replay fixtures | Deterministic execution testing |

**Do not start with Kafka. Do not start with Kubernetes. Do not start with five microservices.**

A single well-designed asynchronous process plus a database can easily cope with an early-stage personal system.

If latency later becomes measurable alpha, migrate only the actual hot loop to Go/Rust or separate processes. Python is unlikely to be your first bottleneck; feed freshness, market mapping, network path and strategy quality will dominate initially.

Because Novig says its infrastructure is hosted in AWS `us-east-1`, hosting the execution service in the same AWS region is a rational low-cost deployment experiment. Measure it rather than assuming the improvement is important. citeturn2view1

### Canonical data schema

The most important architectural decision is separating provider-specific identifiers from canonical market semantics.

A practical normalized odds record is:

```sql
CREATE TABLE market_quotes (
    quote_id            BIGSERIAL PRIMARY KEY,

    -- canonical event
    canonical_event_id  UUID NOT NULL,
    sport               TEXT NOT NULL,
    league              TEXT NOT NULL,
    scheduled_start     TIMESTAMPTZ NOT NULL,
    home_team            TEXT,
    away_team            TEXT,

    -- canonical market
    market_type          TEXT NOT NULL,
    period               TEXT NOT NULL DEFAULT 'FULL_GAME',
    participant_id       TEXT,
    strike               NUMERIC,
    outcome_side         TEXT NOT NULL,

    -- provider identity
    provider             TEXT NOT NULL,
    provider_event_id    TEXT,
    provider_market_id   TEXT,
    provider_outcome_id  TEXT,

    -- price
    odds_decimal         NUMERIC,
    implied_probability NUMERIC,
    fair_probability     NUMERIC,
    available_size       NUMERIC,

    -- timestamps
    source_timestamp     TIMESTAMPTZ,
    received_timestamp   TIMESTAMPTZ NOT NULL,
    processed_timestamp  TIMESTAMPTZ NOT NULL,

    -- market condition
    is_live              BOOLEAN NOT NULL,
    status               TEXT,
    raw_payload          JSONB
);
```

Keep a separate Novig mapping table:

```sql
CREATE TABLE novig_market_map (
    canonical_event_id UUID NOT NULL,
    canonical_market_key TEXT NOT NULL,

    novig_event_id UUID NOT NULL,
    novig_market_id UUID NOT NULL,
    novig_outcome_id UUID NOT NULL,
    novig_outcome_index SMALLINT NOT NULL,

    mapping_version INTEGER NOT NULL,
    confidence NUMERIC NOT NULL,
    validated BOOLEAN NOT NULL,

    PRIMARY KEY (canonical_market_key, novig_outcome_id)
);
```

And **never trade unless `validated = true`**.

Your decision log should preserve enough state to replay every trade:

```sql
CREATE TABLE trade_decisions (
    decision_id UUID PRIMARY KEY,
    ts TIMESTAMPTZ NOT NULL,

    novig_outcome_id UUID NOT NULL,
    novig_price NUMERIC NOT NULL,
    reference_fair NUMERIC NOT NULL,
    reference_uncertainty NUMERIC NOT NULL,

    raw_edge NUMERIC NOT NULL,
    fee_estimate NUMERIC NOT NULL,
    adverse_selection_buffer NUMERIC NOT NULL,
    net_edge NUMERIC NOT NULL,

    intended_qty INTEGER NOT NULL,
    action TEXT NOT NULL,
    strategy_version TEXT NOT NULL,

    feature_snapshot JSONB NOT NULL
);
```

This becomes invaluable when a live system behaves differently from a backtest.

### Example Novig integration

A minimal deterministic REST client can follow the documented OAuth and order workflow:

```python
from __future__ import annotations

import time
from dataclasses import dataclass

import httpx


AUTH_URL = "https://api.novig.com/nbx/v1/auth/emm-token"
API_BASE = "https://api.novig.com/nbx/v2"


@dataclass
class NovigClient:
    client_id: str
    client_secret: str

    def __post_init__(self) -> None:
        self._token: str | None = None
        self._token_expiry: float = 0.0
        self.http = httpx.Client(timeout=5.0)

    def _refresh_token(self) -> None:
        # Confirm the precise credential-body format against the current
        # Novig authentication/OpenAPI documentation when provisioning.
        response = self.http.post(
            AUTH_URL,
            json={
                "clientId": self.client_id,
                "clientSecret": self.client_secret,
            },
        )
        response.raise_for_status()

        data = response.json()
        self._token = data["accessToken"]

        # Docs currently describe a 30-minute token.
        # Refresh early rather than racing expiration.
        self._token_expiry = time.time() + 25 * 60

    def headers(self) -> dict[str, str]:
        if self._token is None or time.time() >= self._token_expiry:
            self._refresh_token()

        return {
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
        }

    def place_order(
        self,
        *,
        outcome_id: str,
        price: float,
        qty: int,
        tif: str = "PO",
    ) -> dict:
        payload = {
            "outcomeId": outcome_id,
            "price": price,
            "qty": qty,
            "currency": "CASH",
            "tif": tif,
            "flags": "EVSYS001",
        }

        response = self.http.post(
            f"{API_BASE}/emm/orders/place",
            headers=self.headers(),
            json=payload,
        )

        if response.status_code == 429:
            # Novig documents Retry-After in milliseconds.
            retry_ms = int(response.headers.get("Retry-After", "100"))
            raise RuntimeError(f"Novig rate limited; retry after {retry_ms} ms")

        response.raise_for_status()

        # Do NOT interpret this response as proof of a fill.
        # Private WebSocket/reconciliation is authoritative.
        return response.json()
```

The exact credential field names and generated response models should be taken from Novig's current OpenAPI schema when credentials are provisioned rather than hardcoded from an example; the stable architectural facts are OAuth client credentials, Bearer authentication, 30-minute tokens, and queued-order semantics. citeturn2view1turn3view0

A WebSocket consumer should maintain the state rather than calculate EV from sporadic REST polling:

```python
import asyncio
import json
import websockets


async def consume_market(
    token: str,
    market_id: str,
    on_message,
) -> None:
    uri = "wss://api.novig.com/tape"

    while True:
        try:
            async with websockets.connect(
                uri,
                additional_headers={
                    "Authorization": f"Bearer {token}"
                },
                ping_interval=None,
            ) as ws:
                await ws.send(
                    json.dumps({
                        "event": "subscribe",
                        "data": market_id,
                    })
                )

                async for raw in ws:
                    message = json.loads(raw)
                    await on_message(message)

        except Exception as exc:
            log_exception(exc)
            await asyncio.sleep(1.0)
```

Novig's official WebSocket example similarly uses Bearer authentication and channel subscription, while its protocol sends regular heartbeat/Ping traffic that production clients need to handle. citeturn4view5turn2view3

### Example inexpensive reference feed

For The Odds API, ingestion can remain entirely separate:

```python
import httpx


async def fetch_reference_odds(
    api_key: str,
    sport: str = "americanfootball_nfl",
) -> list[dict]:
    url = (
        f"https://api.the-odds-api.com/v4/sports/"
        f"{sport}/odds"
    )

    params = {
        "apiKey": api_key,
        "regions": "us,eu",
        "markets": "h2h,spreads,totals",
        "oddsFormat": "decimal",
    }

    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        return response.json()
```

The Odds API's current plans, bookmaker coverage and historical snapshot availability make this a strong bootstrap source, although it should not be mistaken for institutional low-latency market data. citeturn22search0

### Signal pseudocode

The hot path should be much closer to this than to an LLM prompt:

```python
def evaluate(
    *,
    fair_p: float,
    fair_p_sigma: float,
    executable_price: float,
    is_live: bool,
    is_taker: bool,
    adverse_selection_buffer: float,
) -> TradeSignal | None:

    fee = 0.0

    if is_live and is_taker:
        fee = (
            executable_price
            * (1.0 - executable_price)
            * 0.03
        )

    raw_edge = fair_p - executable_price

    # Example: require two standard errors plus explicit cost buffers.
    required_edge = (
        2.0 * fair_p_sigma
        + fee
        + adverse_selection_buffer
    )

    net_edge = raw_edge - fee - adverse_selection_buffer

    if raw_edge <= required_edge:
        return None

    return TradeSignal(
        fair_probability=fair_p,
        price=executable_price,
        raw_edge=raw_edge,
        expected_net_edge=net_edge,
    )
```

And the order path:

```text
fresh reference data?
        │ no
        └── HALT
        │ yes
        ▼
Novig book synchronized?
        │ no
        └── HALT
        │ yes
        ▼
market mapping exact?
        │ no
        └── HALT
        │ yes
        ▼
edge exceeds uncertainty + costs?
        │ no
        └── NO TRADE
        │ yes
        ▼
position/correlation limits pass?
        │ no
        └── NO TRADE
        │ yes
        ▼
tick-valid price
        ↓
place order
        ↓
private WS reconciliation
```

### Failure handling and monitoring

A profitable model with unsafe execution plumbing is still a bad trading system.

The following should be **hard trading stops**, not merely warnings:

- external reference feed stale beyond threshold;
- Novig WebSocket disconnected;
- local order book lacking synchronized initial snapshot;
- unknown lifecycle state;
- market mapping not deterministically verified;
- token refresh repeatedly failing;
- own-order reconciliation disagreement;
- daily loss or exposure limit breached;
- excessive API rejection rate;
- system clock/time synchronization failure.

Monitor at least:

```text
feed_age_ms{provider}
source_to_receive_latency_ms
novig_ws_last_message_age_ms
decision_latency_ms
order_ack_latency_ms
fill_latency_ms

reference_probability
novig_best_bid
novig_best_ask
model_edge
edge_after_costs

orders_submitted
orders_rejected
fills
maker_fill_rate
cancel_rate

gross_pnl
expected_pnl
realized_pnl
drawdown
exposure_by_event

mapping_failures
websocket_reconnects
rate_limit_remaining
```

The system should also periodically query open orders, fills and positions over REST and reconcile those values against its WebSocket-derived local state.

## Economics, implementation priorities, and roadmap

The major uncertainty is not whether the APIs can technically support this. They can. The unknown is:

> **Does a sufficiently persistent price inefficiency exist after feed latency, execution probability, adverse selection, model uncertainty and capital constraints?**

Your first quarter should be designed to answer that question as cheaply as possible.

### A sensible small-budget configuration

An initial production-like research machine might cost approximately:

| Item | Initial target |
|---|---:|
| Novig API | Verify access terms directly; no public developer-feed fee identified |
| External odds source | $0 initially; then ~$30–$100/mo |
| Compute | One small `us-east-1` VM |
| Database | Local PostgreSQL initially |
| Historical storage | Parquet files; effectively negligible cost |
| Monitoring | Open-source / basic alerts |
| LLM agent | Optional and low usage; **$0 required for trading core** |
| Total data/software goal | **well under a few hundred dollars/month** |

The single largest avoidable mistake would be paying $500–$2,000+/month for premium feeds **before proving that faster data converts into additional fills and realized edge**.

### What would constitute evidence of an actual strategy?

Before increasing capital or infrastructure spending, I would want to see something like:

1. Thousands—not dozens—of timestamped candidate opportunities.
2. Reference probabilities that are demonstrably calibrated.
3. Positive forward price movement after signals, not merely positive eventual outcome ROI.
4. Positive results under pessimistic simulated latency.
5. Live/paper fills that broadly resemble backtest assumptions.
6. Edge persistent across multiple weeks and preferably multiple sports/regimes.
7. Profitability that survives removal of the best few events.
8. Profitability after all applicable Novig fees and conservative execution costs.
9. No dependence on one data-provider timestamp artifact.
10. A sensible relationship between predicted edge and subsequent performance.

The goal should first be to establish:

\[
E[p_{\text{future market}}-p_{\text{Novig at signal}}] > 0
\]

rather than immediately waiting for game results. A strategy may need hundreds or thousands of resolved bets before outcome P&L becomes statistically convincing, whereas subsequent sharp-market movement can give much faster diagnostic feedback.

### Roadmap for the first quarter

```mermaid
gantt
    title Novig +EV System — First Twelve Weeks
    dateFormat  YYYY-MM-DD
    axisFormat  %b %d

    section Foundation
    Obtain Novig API access / review terms       :a1, 2026-09-17, 7d
    Build Novig market + WS recorder             :a2, 2026-09-18, 14d
    Integrate inexpensive reference feed         :a3, 2026-09-22, 12d
    Canonical event / market mapping             :a4, 2026-09-25, 14d

    section Research
    De-vig + consensus fair-value engine         :b1, 2026-10-02, 14d
    Build opportunity recorder                   :b2, 2026-10-04, 10d
    Calibration / lead-lag analysis              :b3, 2026-10-12, 18d
    Event-driven backtester                      :b4, 2026-10-15, 21d

    section Paper execution
    Deterministic risk engine                    :c1, 2026-10-29, 10d
    Paper order / fill simulator                 :c2, 2026-10-29, 16d
    Latency and adverse-selection study          :c3, 2026-11-05, 18d

    section Controlled production
    Tiny-size live deployment                    :d1, 2026-11-20, 14d
    Compare theoretical vs realized EV           :d2, 2026-11-22, 18d
    Evaluate faster data provider                :d3, 2026-11-27, 12d
    Go / no-go strategy review                   :milestone, d4, 2026-12-10, 0d
```

During the **foundation phase**, do not optimize trading. Build the recorder. Ingest Novig events/markets, establish exact outcome mappings, maintain synchronized order books, store lifecycle events, capture the private stream in QA if available, and begin recording external prices.

During the **research phase**, build the simple market-derived probability estimator before doing anything exotic. Compare several de-vig methods; calculate source age; test equal-weight versus sharp-source weighting; measure whether deviations from Novig predict subsequent Novig prices and final outcomes.

During **paper execution**, simulate the actual API. Add artificial execution latency, available-size constraints, legal tick rounding, partial fills, feed outages and lifecycle transitions. The purpose is to destroy unrealistic backtest profits before real money can.

During **controlled production**, trade extremely small quantities. Measure execution rather than maximize profit. Every fill should answer:

```text
What did I think fair value was?
What information generated that estimate?
How old was that information?
What was the Novig order book?
Why did I trade?
How quickly did I fill?
What did the reference market do afterward?
Was I maker or taker?
What would the same trade look like with a faster feed?
```

Only then decide whether a £49/$99/$200+ faster feed is justified.

### Decision framework after the first quarter

There are four likely outcomes.

**The best case:** reference-market dislocations survive long enough to execute profitably. Then improve feed quality, mapping coverage, sizing and execution, and expand market types.

**The second-best case:** signals predict price movement but taker fills are too late. Then the strategy should shift toward **anticipatory maker quoting** rather than buying stale asks.

**A useful negative result:** faster data eliminates the apparent historical edge. Then do not spend thousands trying to rescue it; the cheap-data backtest was measuring feed latency rather than a tradable market inefficiency.

**Another useful result:** external market discrepancies have no persistent value, but Novig order-book dynamics are predictive. Then the research program becomes a native Novig microstructure strategy rather than a sportsbook-reference strategy.

### Recommended final system shape

The most promising design is therefore:

\[
\boxed{
\text{Sharp Market Feed}
\rightarrow
\text{Calibrated Fair Probability}
\rightarrow
\text{Novig Dislocation}
\rightarrow
\text{Risk-Adjusted Threshold}
\rightarrow
\text{Deterministic Execution}
}
\]

with the eventual extension:

\[
\boxed{
\text{Reference Fair Value}
+
\text{Novig Order-Book State}
+
\text{Inventory}
\rightarrow
\text{Maker Quote}
}
\]

rather than:

\[
\boxed{
\text{LLM Agent}
\rightarrow
\text{“find me a good bet”}
\rightarrow
\text{order}
}
\]

The potential edge is fundamentally **quantitative and microstructural**, not linguistic. An agent can make the research and operations layer easier, but the actual trading advantage—if it exists—will come from probability calibration, market normalization, fresher information, disciplined execution, careful uncertainty estimation, and the ability to measure exactly how Novig responds to information arriving elsewhere.

The cheapest credible path is consequently to spend the first month building a **high-quality historical dataset**, not purchasing a premium feed or training a large prediction model. Novig's current APIs already expose enough order-book and execution functionality for a sophisticated systematic strategy; the unanswered economic question is whether an externally derived fair price can identify Novig dislocations that persist long enough, and with enough available size, to monetize. citeturn19view0turn20view3turn20view4

That hypothesis can be tested rigorously on a budget of tens rather than thousands of dollars per month.