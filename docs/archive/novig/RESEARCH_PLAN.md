# Archived Novig-era context — not current Kalshi guidance

# Research plan — updated focus

`PROJECT_PROMPT.md` governs execution. `SOURCE_RESEARCH.md`, `RESEARCH_BET_CATEGORIES.md` and `RESEARCH_DATA_SOURCES.md` support research choices. Their rankings, cost-effectiveness scores, bankroll suggestions and modeled entry hurdles are unmeasured priors; no live trading or purchase is authorized by adopting them.

| Stage | Universe | Entry condition |
| --- | --- | --- |
| Primary now | NFL pregame main full-game spreads | Confirm coverage, home-handicap convention, overtime/void rules and actual executable depth; compare half-point lines only |
| Second strategic target | EPL/UCL pregame main totals | Explicit competition identity, goals versus corners, regulation versus extra time, Over/Under indices and half-point settlement; audit Novig depth |
| Early validation challenger | MLB pregame moneyline | Confirm extra innings, listed pitchers/action, shortened-game/void treatment; useful daily sampling if current slate and depth justify it |
| Rotation challenger | NBA pregame main spreads | Verify active events and observed depth at rollout; no calendar-based automatic activation |
| Watchlist only | NHL/tennis/cricket | Confirm Novig availability, source quality, settlement rules and destination liquidity before coding support |

One sport and primary market first. Soccer/MLB/NBA support is **not enabled** by watchlist placement. Props, futures, three-way soccer, alternate lines and in-play taker signals remain outside this cycle. Exact name/time/period/strike matching continues to fail closed.

Primary source: Owls Insight Pinnacle realtime REST, official async SDK, existing user-provided account. PS3838/Circa and Owls WebSocket are later experiments. The Odds API remains an optional slower control/historical boundary; two providers serving Pinnacle are a latency comparison, not two independent sharp sources. Direct Pinnacle is application-gated with variable pricing and remains an optional upgrade path, not a dependency or an application sent on the user's behalf.

1. Provision credentials locally, then run one Owls request and read-only Novig discovery/ticks/book capture. Validate response shape, source timestamps, freshness semantics, outcome IDs/indices and full-game resolution rules. Default live rules remain UNVERIFIED until reviewed.
2. Conduct one scheduled short joint recording window. Suggested initial Owls cadence: 10s, five requests; 15s freshness cutoff is provisional. The single-request CLI does not loop. A future coordinator must enforce request budgets and preserve lifecycle/bootstrap ordering. Continuous 10s polling of one endpoint is ~259,200 monthly requests; avoid broad sports polling and automatic paid upgrades.
3. Audit missing/future timestamps, per-event age versus top-level freshness, market suspension, disconnections, ambiguous main lines, duplicate source observations, and exact mapping failures before analyzing edge.
4. Measure best-level and one/two-tick depth, spread ticks, candidate lifetime and external/Novig forward movement. Use min research quantity <=10% of displayed depth and <=2 legal ticks of spread as conservative candidate gates. Record trailing 15m volume/daily-volume deployability as unknown until trade history is available, rather than inventing it. Broader volume/seasonality analysis should use Novig public trade/market files without mistaking daily volume for instantaneous depth.
5. Collect multi-week timestamped data. Analyze unique opportunity episodes with event/day clustering and time-based walk-forward splits. Evaluate forward reference/Novig moves at +1s/+5s/+30s/+1m/+5m/close when actual cadence resolves them; REST observations every 10s cannot prove sub-second lead/lag. Preserve outages/missingness and remove outlier dependence. Calibration/Brier/log loss need resolved outcomes and explicit push/void treatment.
6. Trial a faster feed only if measured useful-edge lifetime is too short relative to observed feed age and incremental information value justifies its cost. Pessimistic fill replay/paper execution follows reliable collection and positive forward evidence, with explicit execution latency, displayed size, legal ticks and correlated exposure.

Next highest-value experiment: a short authenticated **Owls Pinnacle + Novig NFL spread** recording and settlement/continuity audit. It can invalidate the new provider choice before any infrastructure or capital commitment.
