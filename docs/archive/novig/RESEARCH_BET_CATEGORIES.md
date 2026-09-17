# Archived Novig-era context — not current Kalshi guidance

# Best Initial Sport and Bet Categories for a Novig Fair-Value Strategy

## Executive summary

The most important finding is a data-quality one: **the attached research report is not actually a sport-by-sport market-data report containing measured liquidity distributions, odds-return standard deviations, bookmaker holds, depth snapshots, or seasonal volume curves.** It is primarily a system-design and market-microstructure report for building a positive-EV trading system around Novig. It identifies the data fields and infrastructure needed to calculate those metrics, but it does not report the requested empirical values. fileciteturn0file0 Official Novig documentation confirms that its public files contain daily trade and market records from which sport/market volume, prices, OHLC ranges, and open interest can be computed; full order-book depth, however, must be captured from the live WebSocket feed. citeturn28view0turn31view0

Accordingly, I do **not** invent average daily handles, standard deviations, or depth figures. The ranking below is a conditional targeting recommendation combining what the report actually establishes, the current September 17, 2026 sports calendar, Novig's current fee structure, market-definition complexity, capital turnover, and explicit liquidity gates that must be passed using live data.

**The recommended starting order is:**

| Rank | Initial target | Why it leads now | Principal caveat |
|---|---|---|---|
| **First** | **NFL pregame main point spreads** | NFL is in Week 2 now; the main spread is a standardized, two-sided, near-even market; pregame straight Novig trades are currently fee-free; there is a long season runway for accumulating observations. citeturn17search8turn31view1 | Weekly rather than daily event cadence; actual Novig depth must be verified. |
| **Second** | **Premier League / Champions League pregame main totals** | European club football is fully active; the Premier League started August 21 and runs through May 2027, while the Champions League league phase began September 8. Totals avoid the extra mapping complexity of three-way soccer results while retaining frequent events. citeturn23search12turn22search3 | Do not assume Novig soccer totals are as deep as NFL mains until the book proves it. |
| **Third** | **MLB pregame moneylines** | Extremely useful high-frequency test bed: MLB is still playing daily, moneyline mapping is simple, and results turn over quickly. The regular season runs through September 27. citeturn17search10turn17search3 | The regular-season window is short; postseason has fewer simultaneous games. |

**NBA pregame spreads should be the first rotation target after MLB's high-volume regular-season window ends.** The 2026–27 NBA regular season begins October 20, while the NHL begins September 29. citeturn22search0turn23search0

For an initial strategy, I would **not** lead with futures, props, or aggressive in-play taking. Novig currently charges no fee on pregame straight maker or taker fills, whereas live takers pay \(0.03P(1-P)\) per contract and futures takers generally face a \(0.06P(1-P)\) schedule under the current fee rules. At 50¢, the live fee reaches 0.75¢ per $1-payout contract. Makers pay no trading fee and qualifying live makers can receive credits, which makes passive in-play market making an attractive *later* strategy but does not remove adverse-selection risk. citeturn19search1turn19search0turn31view1

There is **not enough evidence in the attachment to estimate a historical risk-adjusted expected return** for any sport/category combination. The appropriate initial standard is therefore a *minimum modeled entry hurdle*, not a forecast. As an illustrative deployment rule, a 1.50-cent gross fair-value discrepancy on a $1 contract, after conservative model/execution buffers of 0.70–0.85 cents, would leave a minimum modeled EV of approximately **0.65–0.80 cents per $1 payout**, or roughly **1.3%–1.6% expected ROI on cash at risk when the contract is near 50¢**. These are deliberately stated as assumptions and trading thresholds, **not observed historical returns**.

For bankroll control, I would retain at least **50% as undeployed reserve**, place only the remaining half into the active strategy sleeve, and initially split that sleeve approximately **45% NFL spreads / 35% soccer totals / 20% MLB moneylines**. Individual positions should be the smaller of **0.10–0.25 Kelly** and a hard **0.25%–0.50% of total-bankroll risk cap** until several thousand signals and a meaningful number of real fills establish calibration, adverse selection, and actual realized edge. The attachment itself recommends fractional Kelly because fair probabilities are estimated, rather than known. fileciteturn0file0

## What the attached report actually supports

The report's strongest contribution is its framing: the relevant strategy is **fair-value trading rather than conventional sportsbook arbitrage**. Its proposed pipeline is to derive a calibrated probability from sharper external markets, compare that with an executable Novig price, and trade only when the difference exceeds model uncertainty, spread/slippage, latency, fees, and adverse-selection costs. fileciteturn0file0 That is the right conceptual framework for choosing an initial market: the best market is not necessarily the sport with the largest fan audience, but the one offering the best combination of **repeatable reference pricing, sufficient executable size, low friction, simple contract mapping, and rapid capital recycling**.

### What can and cannot be extracted

| Requested metric | What the attachment provides | What is actually missing | Correct measurement method |
|---|---|---|---|
| **Liquidity by sport / market** | Identifies Novig public trade/market files as the source. fileciteturn0file0 | No actual NFL/MLB/NBA/soccer volume totals or average daily handles. | Novig defines notional volume as the sum of `qty` over `TAKER` trade rows; `contractSeries` and `reportTicker` identify sport/product families, and `dailyVolume` gives contracts traded that day. citeturn28view0 |
| **Odds variance** | Discusses model uncertainty and probability calibration. fileciteturn0file0 | No observed standard deviations by sport/category. | Derive trade price as `cost/qty`; compute fixed-interval probability or log-odds changes from timestamped trades. Daily OHLC gives only a coarse range, not a valid high-frequency SD. citeturn28view0 |
| **Typical hold** | Explains Novig's fee economics. fileciteturn0file0 | No sportsbook overround dataset. | For external two-way books, \(h=1/O_1+1/O_2-1\); for three-way soccer add all three implied probabilities. On Novig, use spread + slippage + applicable fee rather than calling it bookmaker “hold.” |
| **Market depth** | Recommends monitoring the executable Novig book. fileciteturn0file0 | No historical depth ladders by sport or market. | Subscribe to each market's WebSocket channel; Novig sends an initial book for market-specific subscriptions and subsequent placements/cancellations. citeturn31view0 |
| **Seasonal volume patterns** | Says historical data should be collected. fileciteturn0file0 | No weekly/monthly sport-volume series. | Aggregate `dailyVolume` or TAKER notional by sport/product and week/month, then normalize against each product's median active-season volume. citeturn28view0 |
| **Settlement / capital turnover** | Treats capital allocation and event-level risk conceptually. fileciteturn0file0 | No measured average time-to-settlement by product. | Record trade time and finalization time by contract; compare straight event markets with long-dated futures. |

This distinction matters because **volume is measurable from Novig's public data, but historical depth is not**. Novig publishes two anonymized files for every trading day: executed trades and market snapshots. The trades file includes sport/product grouping, league, market type, cost, quantity, and maker/taker side; the markets file includes daily volume, open interest, and open/high/low/close. Novig explicitly instructs researchers to sum TAKER `qty` for notional volume and to group by `contractSeries` or `reportTicker` for product-level totals. citeturn28view0

Depth is a different object. Novig's WebSocket order-book channel contains prices and remaining quantities, and a market-specific subscription supplies the initial book state; the global tape provides only subsequent changes. Consequently, a serious liquidity study should define, for example,

\[
D_{1,t}=\sum_{\text{orders within 1 tick of best},t} Q_i
\]

and

\[
D_{3,t}=\sum_{\text{orders within 3 ticks of best},t} Q_i,
\]

then measure medians, lower quartiles, and depth immediately before the strategy would have traded. citeturn31view0 Average daily volume alone can be misleading: a market can trade substantial volume over an entire day while still being shallow at the exact moment a signal arrives.

For external benchmarking, Betfair's official historical-data service contains timestamped Exchange market, price, and settlement data going back to April 2015 and is expressly intended for strategy backtesting. Its historical files use the same format as the Exchange Stream API. citeturn20search3turn20search7 Betfair's live API can expose executable price ladders at configurable depth, but access constraints are important: the delayed key is intended for development and can deliver delayed snapshots, while Betfair explicitly prohibits using a Live App Key solely for read-only price collection; the current one-off live activation fee for betting use is £499. citeturn20search5turn20search0turn20search1

The attachment is also slightly stale on one provider point. It says direct Pinnacle API access is generally unavailable to public customers. Pinnacle's current September 2026 official material instead describes a **bespoke API available by application to both individual customers and business partners**, with cost, latency, sports coverage, and call rates tailored to the use case—including prediction-market trading. Access is still discretionary rather than an instant self-service retail key, but it is no longer accurate to characterize it as categorically unavailable. citeturn21search0turn21search1

For a low-cost first reference feed, The Odds API remains reasonable: its current plans start with 500 free monthly credits, then $30 for 20,000 credits and $59 for 100,000, and its listed coverage includes Pinnacle and Betfair alongside major sportsbooks. Its historical featured-market data are snapshots at five-minute intervals from September 2022 onward, which is useful for slower pregame work but **too coarse to prove a seconds-level lead/lag strategy**. citeturn21search3turn21search5

## Seasonal liquidity regime on September 17, 2026

September 17, 2026 is unusually favorable for an initial multi-sport study because several major markets are either fully active or about to begin, while the calendar naturally creates a handoff from baseball into hockey and basketball.

The NFL is currently in **Week 2**, with Detroit at Buffalo scheduled tonight, September 17, and a full Week 2 slate continuing on September 20–21. citeturn17search8turn17search0 That makes this a strong point to begin recording NFL main-market books: most of the regular season remains ahead, so a data-collection system launched now can observe many comparable weekly cycles, including opening prices, midweek injury/news repricing, and game-day liquidity.

MLB is at the opposite end of its seasonal cycle. The final day of the 2026 regular season is September 27, just ten days from the date of this analysis. citeturn17search10 That reduces its long-run runway but makes it particularly attractive for **rapid experimental validation**: games occur daily, so a moneyline strategy can produce many independent-ish observations quickly before shifting into a lower-volume postseason environment.

European football has the longest uninterrupted runway among the currently active candidates. The 2026–27 Premier League campaign began August 21 and ends May 30, 2027, with 33 weekends and five midweek rounds; the Champions League league phase began September 8 and runs through January 27. citeturn23search12turn22search3 For a system that needs repeated pregame price comparisons over many months, this is valuable seasonally even though **actual Novig soccer depth still has to be measured rather than assumed**.

Tennis is also active: the ATP calendar lists Davis Cup qualifiers from September 17–20, Chengdu and Hangzhou from September 23–29, Beijing and Tokyo beginning September 30, and the Shanghai Masters from October 7–18. citeturn23search16 Tennis therefore offers high event frequency, but I would initially restrict attention to match-winner markets rather than make it a top-three target because fragmented tournaments, player retirements/settlement rules, and potentially uneven destination-platform depth add operational complexity.

International cricket is active around the same window. India and Afghanistan conclude a T20I series on September 17; England–Sri Lanka T20Is run September 15, 17 and 19 followed by ODIs on September 22, 24 and 27; India–West Indies begins September 27. citeturn24search0turn24search4turn24search7 This makes cricket globally relevant from a seasonal perspective, but the attachment provides no evidence about Novig cricket coverage or depth. I therefore treat it as a **research/watchlist market rather than an initial capital target**.

The NHL is only twelve days from its September 29 opening night; its new 84-game-per-team schedule provides 1,344 regular-season games. citeturn23search0turn23search1 The NBA, by contrast, does not tip off until October 20. citeturn22search0 Both should be recorded from opening night, but neither should displace an already-active market on September 17 before real destination-liquidity data exist.

```mermaid
gantt
    title Seasonal trading window from September 17, 2026
    dateFormat  YYYY-MM-DD
    axisFormat  %b %d

    section Active now
    NFL Week 2 onward              :active, nfl, 2026-09-17, 35d
    MLB regular-season stretch run :active, mlb, 2026-09-17, 11d
    Premier League active          :active, epl, 2026-09-17, 35d
    Champions League phase active  :active, ucl, 2026-09-17, 35d
    ATP / Davis Cup / Asian swing  :active, atp, 2026-09-17, 32d
    International cricket window   :active, cricket, 2026-09-17, 31d

    section Incoming
    NHL regular season begins      :milestone, nhl, 2026-09-29, 0d
    NBA regular season begins      :milestone, nba, 2026-10-20, 0d
```

The dates in the chart are schedule markers, not assertions that liquidity is constant throughout each bar. Official league/tour schedules establish the active windows; liquidity must still be measured from Novig and reference-market data. citeturn17search8turn17search10turn23search12turn22search3turn23search16turn23search0turn22search0

The following comparison therefore separates **known calendar facts** from **analytical priors**. The “current suitability” score is my 1–5 targeting score, not observed handle.

| Sport / competition | September 17 state | Actual Novig average daily handle in attachment | Actual depth in attachment | Opportunity cadence | Current suitability |
|---|---|---:|---:|---|---:|
| **NFL** | Week 2; season fully underway. citeturn17search8 | **Not supplied** | **Not supplied** | Weekly slate | **5.0 / 5** for main spreads |
| **Soccer — EPL/UCL** | EPL active since Aug. 21; UCL league phase active since Sept. 8. citeturn23search12turn22search3 | **Not supplied** | **Not supplied** | Multiple days/week across competitions | **4.7 / 5** for main totals, conditional on depth |
| **MLB** | Late regular season; final day Sept. 27. citeturn17search10 | **Not supplied** | **Not supplied** | Daily | **4.6 / 5** for moneyline now; seasonal score falls after Sept. 27 |
| **Tennis — ATP** | Davis Cup now; Asian swing follows. citeturn23search16 | **Not supplied** | **Not supplied** | Many matches/day during events | **3.4 / 5** for match winner |
| **Cricket — major internationals** | Several T20I/ODI series active. citeturn24search4turn24search7 | **Not supplied** | **Not supplied** | Event-driven | **2.8 / 5**, because Novig coverage/depth is unverified |
| **NHL** | Regular season begins Sept. 29. citeturn23search0 | **Not supplied** | **Not supplied** | Near-zero regular-season cadence today; daily soon | **2.5 now / ~4 in-season** as a research prior |
| **NBA** | Regular season begins Oct. 20. citeturn22search0 | **Not supplied** | **Not supplied** | No regular-season games today | **2.0 now / ~5 in-season** for main spreads as a research prior |

This calendar produces a sensible portfolio rotation: **NFL remains a core market; soccer remains continuously active; MLB supplies immediate high-frequency observations; NHL becomes investable only after September 29 depth is observed; NBA becomes a major spread candidate from October 20.**

## Bet-category economics, variance, and liquidity

A rigorous comparison needs to separate **outcome variance** from **strategy variance**.

For a $1-payout binary contract bought at price \(x\), assuming the true win probability is \(p\), profit per contract is

\[
X=
\begin{cases}
1-x,&\text{with probability }p\\
-x,&\text{with probability }1-p.
\end{cases}
\]

Therefore,

\[
E[X]=p-x
\]

and

\[
\operatorname{Var}(X)=p(1-p),
\qquad
\sigma_X=\sqrt{p(1-p)}.
\]

At \(p=0.50\),

\[
\sigma_X=0.50
\]

per $1-payout contract. On cash staked \(x\),

\[
\sigma_{\mathrm{ROI}}
=\frac{\sqrt{p(1-p)}}{x}.
\]

At \(x=0.50\), that is approximately **100% single-bet return standard deviation**. This is why a one-percent edge is tiny relative to the result noise of an individual bet and only becomes statistically meaningful through repetition, good calibration, and controlled sizing.

This also means that spreads and totals are **not inherently low-variance bets** just because they are operationally attractive. Since their main lines are often structured near an even-probability outcome, the binary payoff itself is near its maximum dollar standard deviation. Their advantage is instead that they tend to be simpler two-way markets with good reference-price comparability and fast event-level turnover. The attachment does not contain enough empirical price-distribution data to calculate actual standard deviations by category. fileciteturn0file0

For sportsbook “hold,” the correct external-market quantity is overround. For a two-way market with decimal prices \(O_1,O_2\),

\[
\text{overround}=
\frac{1}{O_1}+\frac{1}{O_2}-1.
\]

For a three-way soccer result, add all three inverse decimal odds. **That is not the appropriate cost model for Novig.** Novig is peer-to-peer; its relevant execution wedge is bid/ask spread, slippage, applicable taker fees, and adverse selection. Its current fee schedule sets pregame straight maker and taker fees to zero, live straight taker fees to \(0.03P(1-P)\), and futures taker fees generally to \(0.06P(1-P)\); maker fills have no trading fee. citeturn19search1

At 50¢, the live-taker charge is

\[
0.03(0.5)(0.5)=0.0075
\]

or **0.75¢ per $1-payout contract**. A raw one-cent live edge would therefore lose 75% of its theoretical value to the fee before spread, latency, adverse selection, or model error. Novig's official developer documentation likewise states that the current live coefficient is 0.03 and that the maximum fee occurs at 50¢. citeturn31view1 This is the strongest quantitative reason to start pregame rather than in-play.

### Category comparison

“Liquidity tier” and “edge-frequency tier” below are **research priors**, not measured Novig statistics. Numeric average daily handle and depth are unavailable from the attachment.

| Bet category | Return variance | Liquidity / depth prior | Edge-opportunity frequency | Novig transaction cost | Economic settlement horizon | Initial assessment |
|---|---|---|---|---|---|---|
| **Moneyline / match winner** | \(\sigma=\sqrt{p(1-p)}\); below 0.50 in dollar terms when far from even money | **High for major-event mains** as a prior; actual depth must be measured | High in daily sports; medium in NFL | Pregame straight: currently **0 fee**; spread/slippage remain. citeturn19search1 | Event result; usually short horizon relative to futures | **Excellent**. Simplest initial contract family. |
| **Spread / point / handicap** | Main line often near \(p=.5\), so dollar SD is near the binary maximum of 0.50 | **Very high prior** for major US-sport main lines | Medium/high | Pregame straight: **0 fee**. citeturn19search1 | Event result | **Best NFL/NBA starting category** because of standardization and reference-market comparability. |
| **Totals / over-under** | Main total similarly often near \(p=.5\); high per-bet outcome SD | **High prior** for primary totals | High across soccer, football, baseball, basketball | Pregame straight: **0 fee**. citeturn19search1 | Event result | **Excellent**, especially where result markets have mapping complexity. |
| **Futures** | Dollar SD may be low for longshots, but ROI SD can be enormous because \(x\) is small; model uncertainty compounds over long horizon | **Lower / more fragmented prior** | Low to medium | Current futures taker schedule generally \(0.06P(1-P)\); special maker-credit arrangements apply to qualifying futures. citeturn19search1turn19search0 | Weeks to months | **Poor initial target**: slow capital turnover, higher model drift, and explicit taker friction. |
| **Props** | Wide range of \(p\), plus more player/rule/model uncertainty | **Low-to-medium prior** versus main markets | **Very high market count** | Pregame straight fills are fee-free where treated as straight markets; spread/slippage can dominate. citeturn19search1 | Event or official-stat resolution | **Second-phase target**, after mapping and settlement-rule testing. |
| **In-play** | Outcome variance varies with \(p\), but **strategy** variance adds latency, price jumps and adverse selection | Potentially active, but depth is highly time-dependent | Continuous during events | Live takers: \(0.03P(1-P)\); maker fee zero, with qualifying maker credits. citeturn31view1turn31view2 | Remaining event duration | **Do not lead as taker**. Later investigate reference-price-driven making. |

The distinction between props and mains is operationally important. A hundred prop markets can generate more apparent “opportunities” than one main spread, yet each prop can have weaker price discovery, smaller executable size, more complex identity mapping, and sport-specific grading rules. More signals therefore do not necessarily produce more deployable EV.

Futures are even less attractive for an initial system. In addition to tying up capital for weeks or months, the current Novig fee schedule imposes a futures taker fee in most leagues; its maker-credit program gives qualifying makers a share of collected fees, including a 70% credit under the special NFL/NCAAF futures schedule described by Novig. citeturn19search0turn31view2 That can eventually support a specialist passive-liquidity strategy, but it is a fundamentally different problem from taking a clearly stale pregame main-market price.

In-play is similarly a later-stage market. Passive making can be economically attractive because makers pay no trading fee and qualifying in-game straight fills currently receive a credit equal to 50% of the taker fee collected from the counterparty. citeturn31view2 But a rebate does not make a quote profitable: getting filled is itself informative. If reference fair value moves against your resting quote immediately after almost every fill, the rebate is simply compensating you for being adversely selected.

The chart below is therefore an **ordinal strategic map**, not an empirical scatter plot. Its coordinates are priors that should be replaced by observed Novig depth and realized-return SD as data accumulate.

```mermaid
quadrantChart
    title Initial Strategy Map — Replace Ordinal Priors with Measured Data
    x-axis Lower executable liquidity --> Higher executable liquidity
    y-axis Lower strategy risk --> Higher strategy risk
    quadrant-1 High liquidity / high risk
    quadrant-2 Low liquidity / high risk
    quadrant-3 Lower priority
    quadrant-4 Initial target zone
    NFL pregame spread: [0.92, 0.44]
    EPL/UCL pregame total: [0.78, 0.46]
    MLB pregame moneyline: [0.83, 0.50]
    Tennis match winner: [0.58, 0.61]
    Pregame props: [0.43, 0.74]
    Futures taker: [0.35, 0.82]
    In-play taker: [0.80, 0.90]
```

### Cross-sport targeting matrix

Scores below are **current September 17 targeting suitability from 1 to 5**, integrating season status, fee treatment, contract simplicity, expected opportunity cadence, and the need for unverified depth. They are not measured liquidity scores.

| Sport | Moneyline | Spread / handicap | Totals | Futures | Props | In-play |
|---|---:|---:|---:|---:|---:|---:|
| **NFL** | 4.2 | **5.0** | 4.5 | 2.0 | 3.0 | 2.3 |
| **Premier League / UCL** | 4.0 | 3.2 | **4.7** | 1.8 | 2.2 | 2.8 |
| **MLB** | **4.8** | 3.0 | 4.0 | 1.8 | 3.0 | 2.4 |
| **Tennis** | **3.8** | 2.5 | 2.2 | 1.5 | 1.5 | 2.3 |
| **Cricket** | **3.2** | 1.5 | 2.5 | 1.5 | 2.1 | 2.4 |
| **NBA** | 2.0 now / **5.0 in season** | 2.2 now / **5.0 in season** | 2.2 now / 4.6 in season | 1.8 | 1.7 now | 1.7 now |
| **NHL** | 2.4 now / 4.2 in season | 2.0 now / 3.3 in season | 2.3 now / 3.8 in season | 1.5 | 1.5 | 1.7 |

The current-season adjustments follow the official schedules: NFL Week 2 and MLB are active; EPL/UCL and ATP are active; the NHL starts September 29 and NBA October 20. citeturn17search8turn17search10turn23search12turn22search3turn23search16turn23search0turn22search0

## Ranked initial targets and capital plan

### NFL pregame main spreads

**NFL main spreads are the best first live-capital target, conditional on observed Novig depth.** The timing is unusually favorable: the league is only in Week 2, leaving almost an entire season for repeated observation. citeturn17search8 The category is operationally clean: one principal full-game spread, two opposing sides, a widely quoted external reference market, no multi-month settlement horizon, and currently no Novig pregame straight-trade fee. citeturn19search1

The key tradeoff is that main spreads cluster near even probabilities, so individual-bet outcome variance is high:

\[
\sigma\approx0.50
\]

per $1 payout when \(p\approx0.5\). That is acceptable because the strategy is not supposed to derive its risk advantage from a low-variance payoff; it derives it from **better fair-price estimation, tight execution filters, and repetition across games**.

The preferred reference hierarchy is Pinnacle if bespoke access is granted, supplemented by a multi-book consensus feed. Pinnacle now explicitly accepts applications from individuals and prediction-market users and asks applicants to specify the exchanges, sports, latency requirement, and expected turnover. citeturn21search1 For a low-cost prototype, The Odds API includes Pinnacle and major US books and supports NFL moneyline, spread and total history, though its five-minute historical snapshot granularity cannot validate fast lead/lag behavior. citeturn21search3turn21search5

I would restrict the initial universe to the **main full-game spread**, excluding alternate spreads and most props. That produces far fewer mapping and liquidity states and makes cross-provider line normalization straightforward.

### Premier League and Champions League pregame main totals

**Soccer main totals are the second choice**, and could become first if real Novig soccer depth proves comparable to NFL mains. The Premier League season has more than eight months remaining and the Champions League is already in its league phase, so the strategy gets a long sampling window and many weekly events. citeturn23search12turn22search3

Totals are preferable initially to three-way match-result markets because they retain a simple Over/Under structure. That reduces the risk of incorrectly comparing a binary contract with a three-way bookmaker price. The external 1X2 soccer market requires explicitly preserving the draw probability when removing vig; treating “not home win” as “away win” is mathematically wrong. The attached report itself highlights soccer outcome-mapping complexity in the Novig context. fileciteturn0file0

The main weakness is uncertainty about destination-platform liquidity. Soccer may have enormous global wagering interest without necessarily having the deepest order book on the particular exchange you are targeting. Therefore the recommendation is conditional: **do not deploy merely because the sport is globally liquid; deploy only if Novig's executable book passes the same depth gates as NFL.**

Betfair historical data are especially useful for soccer research because the Exchange offers timestamped market data suitable for backtesting. citeturn20search3turn20search16 For live reference use, however, observe Betfair's API terms: a Live App Key is for betting use, and Betfair says a live key may not be used merely for read-only price collection. citeturn20search0turn20search1 For a system trading only on Novig, a licensed data aggregator can therefore be operationally cleaner than treating Betfair's personal live API as a free institutional market-data feed.

### MLB pregame moneylines

**MLB pregame moneyline is the best immediate high-frequency validation market.** The regular season continues through September 27, and the official September 27 schedule has all 30 teams playing. citeturn17search3turn17search10 Because baseball plays virtually every day during the regular season, the system can accumulate far more pricing observations per calendar week than NFL.

Moneyline is preferable to run line initially because the core event mapping is extremely simple: which team wins. The Odds API, for example, supports MLB moneylines, spreads, totals, first-five-inning markets and player props across multiple bookmaker regions. citeturn21search6 That makes the main moneyline especially easy to normalize across providers.

The downside is season runway. Only ten days of regular season remain from September 17, and postseason series produce substantially fewer simultaneous events than a full regular-season slate. Therefore MLB is the **third long-run strategic choice but arguably the first data-validation market for the next ten days**.

After the MLB regular-season slate contracts, its active risk budget should begin rotating into NHL observations from September 29 and—more importantly—NBA main spreads from October 20. citeturn23search0turn22search0

### Risk-adjusted entry economics

Because there is no historical strategy P&L in the attachment, quoting “expected return = X%” as though it were observed would be false precision. The defensible approach is to specify the minimum EV your execution policy will accept.

For illustration, suppose all three strategies require a gross discrepancy of at least **1.50 cents per $1 payout contract**. Assume the following conservative deductions for fair-value error, latency, adverse selection, and expected slippage. Because these are pregame straight trades, I assume **zero Novig trading fee under the current schedule**. citeturn19search1

| Strategy | Gross edge required | Assumed model + execution buffer | Minimum modeled net EV | Approx. net ROI if entry \(x=0.50\) | Net-EV / single-bet SD at \(p=.50\) |
|---|---:|---:|---:|---:|---:|
| **NFL main spread** | 1.50¢ | 0.70¢ | **0.80¢ / contract** | **1.60%** | **0.016** |
| **EPL/UCL main total** | 1.50¢ | 0.80¢ | **0.70¢ / contract** | **1.40%** | **0.014** |
| **MLB moneyline** | 1.50¢ | 0.85¢ | **0.65¢ / contract** | **1.30%** | **0.013** |

These values are **hurdle scenarios, not forecasts**. The buffer assumptions must eventually be replaced by the 90th or 95th percentile of actual model error plus measured execution costs for each sport/category. At prices away from 50¢, use

\[
\text{expected ROI}
=
\frac{p-x-C}{x}
\]

and

\[
\text{risk-adjusted edge ratio}
=
\frac{p-x-C}{\sqrt{p(1-p)}}.
\]

The ratios in the last column are intentionally small. A 0.8-cent edge is only 0.016 single-trade outcome standard deviations at \(p=.5\). This is a **high-repetition statistical edge**, not a low-risk individual wager.

### Bankroll allocation and bet sizing

A prudent initial deployment would divide the bankroll into reserve and active capital:

| Capital bucket | Suggested share of total bankroll | Purpose |
|---|---:|---|
| **Undeployed reserve** | **50%** | Protects against model misspecification, correlated drawdowns and new opportunities. |
| NFL spread sleeve | **22.5%** | 45% of the active half. |
| Soccer totals sleeve | **17.5%** | 35% of the active half. |
| MLB moneyline sleeve | **10%** | 20% of the active half; gradually rotate after late September. |

These are maximum sleeve allocations, **not instructions to have that fraction simultaneously exposed**.

For a binary contract, full Kelly based on estimated fair probability \(p\) and purchase price \(x\) is

\[
f_{\text{Kelly}}
=
\frac{p-x}{1-x}.
\]

At \(p=0.515\) and \(x=0.500\), full Kelly would be 3% of bankroll. That is far too aggressive when \(p\) is an estimate subject to calibration error. The attached report recommends fractional Kelly for precisely this reason. fileciteturn0file0

I would use

\[
f_{\text{trade}}
=
\min\left(
0.10\text{–}0.25\times f_{\text{Kelly}},
\ 0.25\%\text{–}0.50\%\text{ of total bankroll}
\right)
\]

during the validation stage. A full-event cap of roughly **1.5% of bankroll**, a correlated cluster cap around **3%–5%**, and an aggregate simultaneous open-risk limit around **10%–15%** would prevent a group of superficially separate markets from becoming one large hidden directional position. Those caps are conservative pilot assumptions, not mathematically optimized values.

## Measurement framework and implementation controls

The ranking should be considered **provisional until actual Novig liquidity data pass predefined gates**. A disciplined system should be capable of demoting even the NFL spread if its real executable depth is worse than another sport's.

### Liquidity thresholds

For an initial live strategy, I would impose these operating rules:

| Control | Initial threshold | Why |
|---|---:|---|
| **Displayed executable depth** | Intended taker quantity ≤ **10%** of displayed size available through the worst acceptable price | Reduces visible market impact and partial-fill dependence. |
| **Near-touch depth** | Aggregate depth within approximately 1–2 legal ticks ≥ **10× intended trade size** | Avoids trading markets whose apparent best price is a tiny isolated quote. |
| **Trailing volume** | Intended trade ≤ **5% of trailing 15-minute matched volume** where enough history exists | Prevents a strategy from becoming the market. |
| **Daily-volume scale** | Trailing average daily notional ≥ roughly **100× intended per-trade notional** | Conservative deployability screen. |
| **Spread** | Prefer ≤ **2 legal ticks**; otherwise require sufficiently large fair-value edge to absorb crossing cost | Exchange cost is often spread, not explicit fee. |
| **Reference freshness** | No trade when the sharp reference exceeds the strategy's measured staleness limit | Prevents a delayed quote from masquerading as positive EV. |
| **Book synchronization** | No trade without an initial market snapshot and synchronized incremental updates | Required because Novig's global tape does not provide an initial book. citeturn31view0 |

The numerical thresholds above are conservative engineering assumptions. They should be optimized only after real fill data show how price impact, fill probability, and subsequent fair-value movement behave.

A proper sport/market liquidity statistic should report more than mean daily volume. At minimum, calculate

\[
\text{ADNV}_{s,m}
=
\frac{1}{D}
\sum_{d=1}^{D}
\sum_{\substack{i\in(s,m,d)\\side_i=\text{TAKER}}}
qty_i,
\]

where Novig's documentation defines the sum of TAKER quantities as notional volume in dollars because each contract pays $1. citeturn28view0

Then add:

\[
\text{MedianDepth}_{k}
=
\operatorname{median}_{t}
\left[
\sum_{\text{orders within }k\text{ ticks}}qty_{i,t}
\right],
\]

\[
\text{Spread}_{t}
=
ask_t-bid_t,
\]

and a seasonality index such as

\[
S_{s,w}
=
\frac{\text{weekly volume}_{s,w}}
{\operatorname{median}(\text{active-season weekly volume}_{s})}.
\]

This would answer the user's requested “liquidity by sport/market,” “market depth,” and “seasonal volume patterns” directly once the raw daily files and recorded WebSocket books are available.

### Odds variance and edge validation

Do not use daily OHLC alone as the volatility estimate. Novig's market file records daily open/high/low/close, but an intraday range cannot tell whether the market moved smoothly from 48% to 52%, oscillated fifty times, or jumped once on breaking news. citeturn28view0

For each sport and bet category, record a regular interval series—perhaps 1, 5, 30 and 300 seconds—and calculate probability changes or log-odds changes:

\[
r_t
=
\operatorname{logit}(p_t)
-
\operatorname{logit}(p_{t-\Delta}),
\]

\[
\sigma_{s,m,\Delta}
=
SD(r_t).
\]

More importantly, distinguish **market-price variance** from **strategy-return variance**. For every signal, store the fair probability at entry and then again at \(+1s,+5s,+30s,+5m\). A theoretically positive edge that is followed almost immediately by adverse reference-price movement is likely a stale-data or adverse-selection artifact.

The relevant execution diagnostic is

\[
\Delta_{5s}
=
p_{\text{ref},t+5s}-x_{\text{fill}},
\]

conditioned on whether the system was maker or taker. If maker fills have strongly negative post-fill \(\Delta\), apparent spread capture may be illusory.

### Data-source priorities

For the **destination/execution venue**, use Novig's market-specific WebSocket order books plus the public daily trade and market datasets. The WebSocket provides actual price/quantity states; the public data provide immutable daily trade and volume records for validation. citeturn31view0turn28view0

For **sharp reference pricing**, the priority order should be:

**Pinnacle directly if approved**, because its current API program explicitly supports customized pre-match/in-play feeds and prediction-market use cases; otherwise access Pinnacle through a properly licensed aggregator. citeturn21search1

**A broad multi-book odds feed such as The Odds API** is sufficient for the first pregame research system, particularly for NFL, MLB and NBA mains. It currently lists more than 100 sports/books and Pinnacle/Betfair among its covered sources, with low-cost plans beginning at $30/month. citeturn21search3 Treat its five-minute historical snapshots as a pregame calibration dataset rather than proof of sub-second alpha. citeturn21search5

**Betfair Historical Data** is useful for independent exchange-market research and backtesting because it provides timestamped Exchange market and price history from April 2015. citeturn20search3turn20search7 Do not build the production reference architecture around unauthorized Betfair live read-only collection: Betfair's current policy specifically says a Live App Key is not permitted for read-only data collection, while a delayed key can supply data delayed by 1–180 seconds for development. citeturn20search0turn20search5

### Decision flow

```mermaid
flowchart TD
    A[Current sport is in-season] --> B{Exact market mapping verified?}
    B -- No --> X[Do not trade]
    B -- Yes --> C{Reference prices fresh?}
    C -- No --> X
    C -- Yes --> D{Novig book synchronized?}
    D -- No --> X
    D -- Yes --> E[Estimate fair probability and uncertainty]
    E --> F[Read executable price and depth]
    F --> G[Subtract spread, slippage, fees and model-risk buffer]
    G --> H{Net edge exceeds hurdle?}
    H -- No --> X
    H -- Yes --> I{Liquidity thresholds pass?}
    I -- No --> X
    I -- Yes --> J[Compute fractional-Kelly size]
    J --> K[Apply trade / event / correlation caps]
    K --> L[Place order]
    L --> M[Record fill, reference movement, settlement and P&L]
    M --> N[Recalibrate sport-category model]
```

The most consequential rule is that **sport choice cannot override the liquidity gate**. NFL spreads are the recommended starting market because their overall combination of timing, simplicity, reference-price availability, cost structure, and season runway is best today—not because the supplied report proves they have the highest Novig handle. It does not. fileciteturn0file0

The operational launch order should therefore be:

**NFL main spreads first**, provided the order book displays adequate size; **EPL/UCL main totals second**, but only if their observed depth is competitive; **MLB moneylines third**, exploiting the remaining September daily schedule for rapid validation. NHL should be monitored from its September 29 opener, and **NBA main spreads should become the most important new-market challenger from October 20**. citeturn23search0turn22search0

Futures should remain out of the initial taker strategy because they combine slow capital turnover with a current futures fee schedule; props should wait until contract mapping, settlement rules, and actual depth are quantified; and aggressive in-play taking should wait until the system has demonstrated that its information advantage comfortably exceeds the live taker fee and measured adverse selection. citeturn19search1turn31view1

The resulting initial strategy is therefore not “bet NFL because NFL is popular.” It is a testable quantitative proposition:

\[
\boxed{
\text{Active main market}
+
\text{fresh sharp reference}
+
\text{verified Novig depth}
+
\text{pregame zero-fee execution}
+
\text{edge above uncertainty}
\rightarrow
\text{small fractional-Kelly trade}
}
\]

Under the evidence currently available, **NFL pregame spreads are the strongest first implementation, soccer pregame totals provide the best long-run global complement, and MLB pregame moneylines provide the best immediate high-frequency validation laboratory**. The first priority after deployment should be to replace every ordinal liquidity assumption in this report with measured Novig daily notional volume, median near-touch depth, spreads, fill rates, and post-fill reference-price movement.