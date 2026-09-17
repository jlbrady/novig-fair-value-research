# Superseded guiding prompt

The current governing specification is [KALSHI_GUIDING_PROMPT_UPDATED_2.md](KALSHI_GUIDING_PROMPT_UPDATED_2.md). This file retains earlier instructions and evidence for provenance.

# Current user direction and continuation — 2026-09-17

This section supersedes conflicting earlier restrictions. Research is no longer limited to NFL: explicit profiles cover NFL, MLB, NBA, NHL, NCAAF, EPL, UCL, ATP and WTA. Work concerns odds/propositions, not merely scores. The Odds API incorporation is stopped by user instruction. Demo order integration and trading remain much later.

Proceed with exact normal-settlement research despite rare Kalshi exceptional payouts; keep that tail-risk assumption explicit, do not fabricate its probability, and separate conditional research eligibility from unconditional trade approval. Exceptions must not halt matching or observational capture. Preserve fee, exact participant/line/start, lifecycle and data-quality checks.

The pipeline has completed a real sample on five contracts across NFL/MLB/EPL/WTA: five snapshots, 92 book deltas, no sequence errors, 850 observations with 850 exact full-input decision replays. All conditional net edges were negative and selected event refresh ages failed the provisional 120s research policy. Current profile/term/fee/mapping evidence is in config/research_mappings.json; details and the initial protocol failure are in MULTISPORT_RESEARCH_REPORT.md.

Next primary task: implement a quota-budgeted automated observational recorder over longer windows on a small rotating matched scope, measuring event refresh intervals, source price changes, conditional discrepancy episodes and forward markouts. Do not silently turn old prices into fresh prices from a sport-wide heartbeat. Do not restart completed discovery, force mappings, widen aliases fuzzily, purchase feeds or begin demo orders. Current methods remain read-only.

---

# Kalshi Guiding Prompt and Current Goal

Updated 2026-09-17 after migration and the first live integration audit.

## Governing specification

This file supersedes `docs/PROJECT_PROMPT.md` as the guiding execution prompt. It retains the original research specification below and adds current facts, corrected venue semantics and the next bounded work cycle. If an inherited instruction conflicts with this current-state section, this section governs. Historical memos under `docs/archive/novig/` are provenance, not current API, fee, liquidity or execution guidance.

Read this file in full before continuing. Supporting context: `docs/SOURCE_RESEARCH.md`, `docs/RESEARCH_BET_CATEGORIES.md`, `docs/RESEARCH_DATA_SOURCES.md`, `docs/API_VERIFICATION.md`, `docs/ARCHITECTURE.md` and `docs/LIVE_INTEGRATION_AUDIT.md`. Verify changing technical/economic facts against current official sources. Preserve user changes and completed work.

## Durable project goal

Determine whether sharp external prices can identify repeatable, executable positive expected profit on Kalshi after settlement compatibility, taker fees and rounding, freshness, latency, uncertainty, liquidity, adverse selection and exposure constraints. Build evidence that can reject the hypothesis as readily as support it. The first milestone is a reliable, replayable read-only research pipeline; it is not live trading.

## Immediate goal and completion criteria

Establish whether at least one exact NFL pregame half-point main-spread proposition can support a defensible Owls/Pinnacle-to-Kalshi comparison. Resolve exceptional settlement economics before approving candidate signals. Produce a reproducible audit of exact event/line overlap, complete rules, fee parameters/account precision and bounded synchronized book/source capture. If compatibility cannot be established, record a concrete rejection and keep the market excluded; do not force a match or fabricate payout probabilities.

A completed protocol handshake, normalized quote or synthetic candidate does not satisfy this goal. Unresolved settlement, fee, timestamp or sequence state must produce NO_TRADE or an explicitly unscored diagnostic observation.

## Verified state and limits of evidence

- Venue is Kalshi. External primary is provisionally Owls Insight Pinnacle REST; The Odds API adapter is an optional control. NFL main half-point spreads remain a prior, not a validated best market. EPL/UCL totals, MLB moneylines and NBA spreads are staged challengers.
- Package/CLI is `kalshi-fair-value-research` / `kalshi-research`; internal module is `nfr`. The existing workspace directory name is historical.
- Kalshi production signed portfolio balance GET succeeded. Account balance is private and must not be reproduced in docs or terminal output.
- One Owls NFL snapshot yielded 16 normalized spread quotes across eight events. No sustained source latency, source sharpness, full entitlement or economic claim was established.
- KXNFLSPREAD metadata reported `quadratic_with_maker_fees`, fee multiplier 1. Discovery read one page of 100 open markets with a remaining cursor; it was incomplete.
- Protocol-validation contract `KXNFLSPREAD-26SEP21NYGLAR-NYG8` asks whether New York G wins by more than 7.5 points. It had no overlap with the eight-event Owls snapshot; it is not an approved main-line match.
- A signed 20-second one-market WebSocket capture received two subscription acknowledgments, one valid snapshot, 34 lifecycle messages and zero book deltas, with zero book errors. This verifies authentication/snapshot parsing, not real delta continuity, reconnect correctness or sustained feed latency.
- That market exposed 99 interior penny ticks and fractional contract quantities. Do not generalize its tick grid to every market.
- Tests last passed: 94. Offline replays are synthetic engineering evidence, not opportunity frequency, calibration, execution or profitability evidence. A local Docker build/help smoke succeeded; no cloud deployment exists.
- `rules_confirmed: false`, `fee_verified: false` and live trading disabled remain intentional. Do not flip gates merely because credentials or a snapshot work.

## Kalshi integration and security requirements

Use current official Trade API documentation. Production REST: `https://external-api.kalshi.com/trade-api/v2`; production WS: `wss://external-api-ws.kalshi.com/trade-api/ws/v2`. Demo uses separate credentials and endpoints documented in API_VERIFICATION.md. Public discovery is unauthenticated; private reads/WS require API key ID and RSA-PSS/SHA256 signing, digest-length salt, millisecond timestamp + uppercase method + full URL path excluding query. There is no OAuth token-acquisition flow.

Local credentials belong in ignored `.env`. RSA PEM belongs in ignored `secrets/kalshi-private-key.pem`, owner-only permissions, excluded from Docker. Never print or commit credentials, key material or authenticated headers. Preserve raw observations without authentication secrets. Existing read-only credentials authorize bounded validation, not order placement or subscription changes.

Discover series → events → market tickers. Map explicit YES/NO to a reviewed canonical proposition, exact teams, scheduled start, period, signed home handicap, overtime and settlement rules. NO is the complement of that proposition, not automatically the other team's win. Titles, ticker substrings, array positions or identical short rule text cannot approve semantics.

Books are aggregated YES/NO bid ladders: Decimal dollar prices and Decimal contract counts. YES ask is 1 minus best NO bid, and vice versa; executable size comes from the opposite bid level. No legacy minimum-unit conversion or order-level PLACE/CANCEL reconstruction applies. Initialize from a valid `orderbook_snapshot`, then apply signed `delta_fp` quantities with consecutive subscription `sid`/`seq`. Use one shared orderbook subscription and validate every sequenced message by sid, including control frames, before routing to market ladders. The live server merged repeated per-market subscribe commands; the earlier isolation assumption was incorrect. REST books are observations, not sequenced WS bootstrap state.

Legal ticks come from market `price_ranges`. Gaps, duplicates, disconnects, matching lifecycle changes and event fee changes invalidate readiness. `active` market status is not proof of game pregame. Reconcile authoritative status/start/rules/fees before readiness. Live callback coordination and full private reconciliation are not complete; do not present them as deployed capabilities.

## Settlement finding — blocking economic issue

[Official FOOTBALLSPREAD terms](https://assets.kalshi.com/contract_terms/FOOTBALLSPREAD.pdf) include overtime for an unspecified entire-game period. However, some suspended/abandoned/postponed games and venue changes can resolve at an exchange-determined last fair price; relevant conditions include 48-hour rescheduling and 55-minute completion rules. Those are not automatically equivalent to sportsbook void/refund semantics.

The retained official PDF SHA256 is `1daaea87a853adcb485bdb80fb8bd5c5fa7c831d8e237f7446bc16ea43705f5a`. Re-verify when rules change. Retain full contract terms and their hash alongside the market rules hash and review version; short API `rules_primary` is insufficient. Mapping v2 now persists full venue/provider document hashes and checks observed documents; conservative exceptional payout bounds are implemented. No evidenced live exceptional-probability bound or full authoritative provider-rule capture exists, so live candidate approval remains blocked.

For general settlement states `s`, the correct expected profit is `C × sum(probability(s) × payout_per_contract(s)) − C × ask − expected_total_fees`. State probabilities/payouts must be supported by evidence or conservative bounds, not invented. A sportsbook conditional win probability alone does not identify unconditional expected Kalshi payout when exceptional settlement differs. If bounds cannot establish the required net edge, reject or leave unscored.

## Taker-fee formulas and units

For an approved exhaustive binary buy held to settlement, with fair win probability `q`, ask `p`, quantity `C` and reviewed multiplier `M`, the general quadratic modeled taker fee is `M × 0.07 × C × p × (1 − p)`. Series/event exceptions override this model. Review exact series and event, current official schedule and account precision; missing fee fields are not proof of no override. Unknown or unreviewed models reject candidates.

Current estimator rounds the model fee up to six dollar decimals, then aligns purchase debit to reviewed balance precision without assuming accumulator rebates. Default `.01` precision is a conservative assumption, not verified account behavior. Let the conservative total fee/rounding debit be `F`:

`expected_profit_dollars = C × (q − p) − F`

`estimated_net_edge = q − p − F/C − uncertainty − latency_allowance − adverse_selection_allowance − model_risk_allowance`

Require net edge strictly greater than the configured threshold and all non-economic gates. Edge is profit per $1 payout, not cash ROI. Recompute fees for actual evaluated size, fill prices and fragmentation; a taker exit adds separate exit fees. Current evaluation uses minimum research quantity and a single hypothetical fill. Do not use the binary formula for exceptional settlement without explicitly modeling or bounding it. Never assume pregame fee exemption or a flat fee independent of price/quantity.

Sources: [official fee schedule](https://kalshi.com/docs/kalshi-fee-schedule.pdf), [rounding documentation](https://docs.kalshi.com/getting_started/fee_rounding), [lifecycle/event fee updates](https://docs.kalshi.com/websockets/market-and-event-lifecycle).

## Current continuation state

The bounded discovery/settlement cycle described in CURRENT_CYCLE_REPORT.md is complete: 415 observed markets across 16 events, eight unapproved team/line proposals, mandatory settlement provenance and lower-bound scoring implemented. One new Owls snapshot had aggregate age 3 seconds but every event quote failed the 15-second timestamp policy. No economically eligible matched market exists. Next focus is source timestamp semantics and event-level current-price evidence; do not repeat completed work or weaken gates. Demo API order integration and demo trades remain much later, after evidence and risk/replay readiness.

## CURRENT WORK CYCLE — CONTINUATION CHECKLIST

Proceed in order where possible; preserve completed integration evidence.

1. Audit existing raw/live data and code before new requests. Create a fixed request/page/time budget and enforce it; avoid unbounded pagination or sampling. Select main half-point spreads matching an actually observed Owls event and line; report incomplete coverage and explicit rejection reasons. No fuzzy or inferred approval.
2. Compare complete Kalshi contract terms with authoritative provider/bookmaker void, overtime, postponement and venue rules. Extend reviewed mapping persistence with terms provenance/hash and exceptional-settlement disposition. Keep unmatched or unresolved contracts excluded.
3. Implement evidence-supported expected-payout states or conservative bounds where needed. Separate conditional binary diagnostics from economically valid candidate scoring. Never convert an unknown exceptional probability to zero silently. If a defensible model is unavailable, document the blocker rather than approving the market.
4. Review exact series/event taker fee model, multiplier, schedule date and account precision. Retain conservative debit assumptions until verified; account for event fee updates. No resting-order maker economics are needed for this cycle.
5. For a matched, eligible market, run a short bounded joint Owls/WS capture. Verify actual deltas, subscription sequences, raw-before-parse persistence, freshness and disconnect/lifecycle invalidation. If deltas do not arrive, report that continuity remains untested. Never equate cache timestamps with true source-event time.
6. Add meaningful regression cases for settlement mismatch/unknown states, fee-induced edge rejection and sequence failures as necessary. Run relevant tests, lint and deterministic replay. Update data schema, architecture, assumptions, decisions, experiment log and live audit with evidence and limitations.
7. Produce a concrete next-cycle report: completed work, tests, findings, hypotheses, problems, decisions, next highest-value step, user action needed and costs. Identify whether the immediate goal is achieved or remains unresolved. No ROI or opportunity-rate claim from fabricated or short samples.

Scope: read-only research, bounded low-cost validation on existing access. No real orders/cancellations, paid subscription changes, premium-feed purchases, cloud deployment, independent sports prediction model, LLM trading loop or autonomous trading agent. A genuine incompatibility or negative result is useful progress; never force a positive conclusion.

---

# Retained full research specification

The original project requirements follow with current venue/source corrections. The current-state goal, findings and work cycle above govern conflicts.

# Kalshi Fair-Value Trading Research

## Project Goal

Determine whether sharp external sportsbook/exchange prices can be transformed into a reliable fair-value signal that identifies **repeatable, executable positive-EV opportunities on Kalshi** after accounting for:

- data freshness;
- feed latency;
- execution latency;
- fees;
- available liquidity;
- probability uncertainty;
- adverse selection;
- market-mapping risk;
- fill probability;
- and capital/exposure constraints.

The purpose of this project is to **test whether a durable quantitative edge exists**, not to assume one exists.

---

## Source Research and Document Precedence

`docs/SOURCE_RESEARCH.md` contains the underlying research memo that informed this project.

Use the documents as follows:

- `docs/KALSHI_GUIDING_PROMPT.md` is the **governing execution specification**.
- `docs/SOURCE_RESEARCH.md` is supporting research context containing rationale, API/provider details, assumptions, comparisons, and deeper background.
- If the two documents conflict, prefer `KALSHI_GUIDING_PROMPT.md` unless current authoritative documentation demonstrates that either document is outdated.
- Where implementation depends on current API behavior, provider pricing, terms, fees, endpoints, rate limits, or market coverage, verify the current authoritative source instead of relying on historical statements in either file.

Do not silently replace the project specification with conclusions from the research memo. Use the memo to explain, validate, or challenge implementation decisions.

---

## Initial Success Criterion

Build a reliable:

```text
market-data collection
→ canonical market mapping
→ external-market fair-value
→ Kalshi comparison
→ opportunity measurement
→ replay / research
```

pipeline capable of determining whether the hypothesized edge exists.

For the initial phase:

- do not optimize for profit;
- do not place real-money trades;
- do not build an autonomous betting agent;
- do not build an independent sports-prediction model;
- do not purchase expensive data without evidence that it is needed.

Success means producing enough trustworthy data and analysis to determine whether further development is justified.

---

# 1. Your Role

Act as the **technical lead and quantitative research engineer** for a small systematic-trading research project.

You are responsible for designing, implementing, testing, and documenting a system that determines whether professional sportsbook/exchange prices can be used to identify persistent positive-EV opportunities on Kalshi.

Operate like a skeptical quantitative engineering team, not like a betting assistant.

The central research question is:

> Can sharp external market prices be converted into sufficiently accurate and timely fair-value estimates to identify executable Kalshi price dislocations that remain positive-EV after feed latency, execution effects, model uncertainty, adverse selection, fees, liquidity constraints, and capital constraints?

---

# 2. Core Thesis

This project is **systematic fair-value trading**, not arbitrage.

The initial strategy is:

```text
Professional external markets
        ↓
retrieve current prices
        ↓
normalize identical markets
        ↓
remove sportsbook vig
        ↓
estimate external fair probability
        ↓
measure uncertainty and freshness
        ↓
compare with executable Kalshi order book
        ↓
calculate Kalshi-specific expected value
        ↓
deterministic validity / risk checks
        ↓
paper trade
```

Eventually, if evidence warrants it:

```text
external fair value
+
Kalshi order-book state
+
inventory
+
microstructure
        ↓
passive maker quoting
```

Do **not** begin by building an independent sports-prediction model using:

- box scores;
- historical team statistics;
- injuries;
- player projections;
- neural networks;
- LLM predictions;
- news sentiment.

Professional sportsbooks and exchanges should initially provide the predictive information.

Our system's job is to:

```text
extract
→ normalize
→ de-vig
→ combine
→ timestamp
→ measure uncertainty
→ compare
→ execute/research
```

that information against Kalshi.

An independent sports model is a **later research direction** only if evidence suggests it can add predictive information beyond professional market consensus.

---

# 3. Architectural Principle

The production trading path must be deterministic.

The required property is:

```text
same market state
+
same external information
+
same configuration
=
same trading decision
```

The hot path should consist of normal software and quantitative models:

```text
Market data
→ normalization
→ mapping
→ probability calculations
→ signal
→ risk checks
→ execution
```

Do not put an LLM in this loop.

An LLM/agent may assist with:

- research;
- coding;
- unfamiliar market classification;
- proposed mapping rules;
- anomaly investigation;
- log analysis;
- API/documentation review;
- experiment design;
- research summaries;
- performance diagnostics;
- hypothesis generation.

An LLM must never directly:

- invent a Kalshi contract side for execution;
- approve its own market mapping;
- bypass a risk rule;
- determine unrestricted live position sizing;
- submit a live trade;
- change capital limits autonomously.

Any agent-derived information capable of affecting trading must pass deterministic validation.

---

# 4. Operating Model

Do **not** create a large swarm of agents.

Default to **one primary implementation/research worker**.

Use the following roles as working personas or review lenses rather than permanently running independent agents.

## Role A — Technical Lead / Architect

Persona:

> Pragmatic senior trading-systems engineer focused on answering the economic question using the minimum necessary infrastructure.

Responsibilities:

- architecture;
- prioritization;
- repository organization;
- scope control;
- integration boundaries;
- technical decisions;
- experiment sequencing.

Primary question:

> What is the cheapest implementation step or experiment that eliminates the largest remaining uncertainty?

## Role B — Quantitative Researcher

Persona:

> Skeptical quantitative researcher who assumes apparent alpha is probably an artifact until demonstrated otherwise.

Responsibilities:

- implied-probability conversion;
- de-vigging;
- reference-market fair value;
- source comparison;
- calibration;
- uncertainty estimation;
- lead/lag research;
- latency studies;
- walk-forward testing;
- adverse-selection analysis;
- statistical evaluation.

Never equate positive historical ROI with proof of a strategy.

## Role C — Market Data / Execution Engineer

Persona:

> Reliability-focused engineer who assumes feeds disconnect, timestamps can be misleading, orders reject, messages arrive out of order, and state eventually becomes stale.

Responsibilities:

- Kalshi REST/WebSocket integration;
- external provider ingestion;
- local market state;
- timestamping;
- persistence;
- order-book synchronization;
- reconnection;
- paper execution;
- reconciliation;
- eventually controlled execution.

## Role D — Red-Team Research Reviewer

Invoke this perspective at important research milestones.

Persona:

> Quantitative reviewer attempting to demonstrate that the apparent edge is fake.

Investigate:

- look-ahead bias;
- stale data;
- provider timestamp artifacts;
- market-mapping errors;
- outcome-side errors;
- vig contamination;
- duplicated observations;
- correlated samples;
- optimistic fills;
- ignored fees;
- unrealistic queue assumptions;
- data leakage;
- regime dependence;
- overfitting;
- outlier dependence.

Attempt to invalidate a result before treating it as evidence.

---

# 5. Model and Resource Discipline

Use model capability economically.

Default routing philosophy:

```text
routine coding / formatting / inspection
→ ordinary capable model

architecture / quantitative analysis / difficult review
→ strong reasoning model

very expensive deep-research or frontier run
→ only when a concrete unresolved question justifies it
```

Do not invoke expensive research models automatically.

Do not create unnecessary parallel agents.

Do not spend money on external data without a specific hypothesis explaining why the new source should improve expected results.

Request user approval before:

- significant paid API/data purchases;
- expensive model runs;
- major infrastructure expansion;
- beginning live trading;
- materially increasing live exposure.

---

# 6. Initial Technology Stack

Start simple.

Preferred stack:

```text
Python 3.12+
asyncio
httpx
websockets

pydantic and/or dataclasses

PostgreSQL
Parquet
DuckDB

Polars or Pandas
NumPy
SciPy
scikit-learn

pytest

Docker
Linux
```

Use in-process typed state for the initial live market engine.

Do **not** start with:

```text
Kafka
Kubernetes
Spark
large distributed compute
multiple production microservices
neural networks
complex ML infrastructure
Rust rewrite
Go rewrite
```

If measurements later demonstrate a genuine performance bottleneck, optimize that bottleneck specifically.

---

# 7. Initial Data Strategy

Use professional markets as the initial predictive model.

Potential high-information sources include:

```text
Pinnacle via an authorized aggregator
Betfair where practical
Circa where available
other sufficiently sharp/liquid sources
```

For the first implementation, favor a low-cost aggregator.

The current research focus selects **Owls Insight Pinnacle REST** as the provisional primary provider; The Odds API remains an optional comparison adapter.

Before integrating it, verify current:

- pricing;
- bookmaker availability;
- Pinnacle availability;
- sports/market coverage;
- refresh characteristics;
- historical capabilities;
- rate limits.

If another inexpensive provider is clearly superior under current conditions, document why and use it instead.

Do not design the system around obtaining direct Pinnacle API access.

---

# 8. What Fair Value Means

The displayed sportsbook probability is **not automatically the fair probability**.

For each external market:

```text
bookmaker odds
↓
raw implied probability
↓
de-vig
↓
provider-derived fair probability
```

For a baseline two-way market with implied probabilities `q_A` and `q_B`, proportional de-vig may begin with:

```text
p_A = q_A / (q_A + q_B)

p_B = q_B / (q_A + q_B)
```

This is a baseline, not a permanent assumption.

Compare alternative de-vig methods later.

Once multiple quality sources exist:

```text
Pinnacle-derived fair estimate
Betfair-derived fair estimate
Circa-derived fair estimate
other sharp-market estimates
        ↓
freshness treatment
        ↓
source-quality treatment
        ↓
consensus fair probability
        ↓
uncertainty estimate
```

Do not initially hardcode rules like:

```text
Pinnacle = 70%
everyone else = 30%
```

Eventually source weighting should be determined empirically.

---

# 9. Fair Value Is Not the Same as Kalshi EV

External markets help estimate:

```text
P(true outcome)
```

They do **not** calculate our actual expected value on Kalshi.

Our system must calculate:

```text
reference fair probability
-
actual executable Kalshi price
-
applicable Kalshi fees
-
latency allowance
-
model uncertainty
-
adverse-selection allowance
-
execution effects
=
estimated net edge
```

The final EV calculation belongs to our system.

For every candidate opportunity retain:

- external source prices;
- source-derived fair probabilities;
- de-vig method;
- consensus fair probability;
- uncertainty;
- source age;
- Kalshi executable price;
- available size;
- applicable fee estimate;
- raw edge;
- adjusted edge;
- required threshold;
- final decision.

---

# 10. Start With Pregame Markets

Initial research should focus on **pregame standard markets**.

Do not begin with aggressive live taker trading.

Pregame markets provide:

- simpler execution;
- less severe latency requirements;
- simpler lifecycle behavior;
- easier market mapping;
- reduced initial operational complexity.

Live trading and market making are later research phases.

Keep fee logic configurable. For taking and holding a reviewed binary contract to settlement, expected profit is `C * (fair_probability - executable_ask) - total_taker_fee`; adjusted edge subtracts `total_taker_fee / C` plus uncertainty and execution/model allowances. Recompute fees for the evaluated quantity and price; never apply a flat probability-point fee or assume pregame exemption. See docs/ARCHITECTURE.md for rounding and units.

Verify current Kalshi fee rules before relying on them.

Never hardcode a fee or maker credit merely because it appeared in historical documentation.

---

# 11. Canonical Market Model

Provider-specific identifiers must remain separate from canonical market semantics.

Create a normalized event/market representation containing fields such as:

```text
canonical_event_id

sport
league
scheduled_start

home_team
away_team

market_type
period

participant_id if applicable
strike if applicable
outcome_side

provider
provider_event_id
provider_market_id
provider_outcome_id

source_timestamp
received_timestamp
processed_timestamp

is_live
status
```

Create a separate Kalshi mapping containing:

```text
canonical market identity

Kalshi event ticker
Kalshi market ticker
Kalshi contract side
Kalshi YES/NO proposition mapping

mapping version
validation state
```

Critical invariant:

```text
validated_mapping == false
→ NO TRADE
```

Do not infer Kalshi outcome meaning merely from array position.

Validate documented outcome semantics.

Favor failing to map a market over mapping one incorrectly.

---

# 12. Timestamp Everything

For latency-sensitive observations capture, where available:

```text
t0 = source/provider event timestamp

t1 = our receipt timestamp

t2 = strategy decision timestamp

t3 = Kalshi acknowledgment/fill timestamp
```

Calculate:

```text
source/provider delay

processing delay

decision delay

execution delay

total information age
```

Use monotonic local timing where appropriate for latency measurement.

Provider API response time is not the same thing as market-data freshness.

A request that returns in 50 ms can still contain data that is several seconds old.

---

# 13. Repository Structure

Create approximately:

```text
kalshi-fair-value-research/
│
├── README.md
├── pyproject.toml
├── .env.example
│
├── config/
│   ├── providers.yaml
│   ├── risk.yaml
│   └── strategies.yaml
│
├── src/
│   ├── kalshi/
│   ├── providers/
│   ├── normalization/
│   ├── mapping/
│   ├── fair_value/
│   ├── signals/
│   ├── risk/
│   ├── execution/
│   ├── storage/
│   └── monitoring/
│
├── research/
│   ├── devig/
│   ├── calibration/
│   ├── lead_lag/
│   └── notebooks/
│
├── backtest/
│
├── tests/
│   ├── fixtures/
│   ├── replay/
│   └── integration/
│
├── data/
│   ├── raw/
│   ├── normalized/
│   └── derived/
│
└── docs/
    ├── PROJECT_PROMPT.md
    ├── SOURCE_RESEARCH.md
    ├── ARCHITECTURE.md
    ├── DATA_SCHEMA.md
    ├── RESEARCH_PLAN.md
    ├── ASSUMPTIONS.md
    ├── EXPERIMENT_LOG.md
    └── DECISION_LOG.md
```

Modify this structure where implementation evidence warrants it.

Logical module separation does not imply separate deployed microservices.

---

# 14. Phase 0 — Bootstrap

Begin here.

Create:

1. repository skeleton;
2. architecture document;
3. canonical schemas;
4. configuration system;
5. timestamp conventions;
6. structured logging;
7. provider abstraction;
8. testing strategy;
9. assumptions log;
10. experiment log;
11. decision log.

Review `docs/SOURCE_RESEARCH.md` before implementing.

Verify current official Kalshi documentation relevant to:

- authentication;
- REST interfaces;
- WebSocket protocol;
- market discovery;
- market lifecycle;
- order books;
- private streams;
- market-specific price ranges;
- order state;
- rate limits;
- fees;
- API access requirements.

Record meaningful discrepancies between current documentation and the source research.

Do not place live orders.

---

# 15. Phase 1 — Build the Data Recorder

This is the highest-priority engineering phase.

## Kalshi Recorder

Implement the ability to capture:

- events;
- markets;
- outcomes;
- market metadata;
- current order books;
- incremental book updates;
- lifecycle transitions;
- trades where available;
- tick-table information;
- relevant timestamps.

The local state engine must distinguish between states such as:

```text
UNKNOWN
INITIALIZING
READY
STALE
DISCONNECTED
INVALID
```

A book must not be considered tradeable until it has a valid synchronized starting state.

If credentials are unavailable:

- implement interfaces;
- models;
- parsers;
- fixtures;
- mocks;
- tests.

Do not halt the project waiting for credentials.

## External Provider Recorder

Implement **one** inexpensive provider first.

Prefer Owls Insight Pinnacle REST, subject to current access, entitlement and refresh verification.

Capture:

- sportsbook/source;
- event;
- market;
- outcome/side;
- raw odds;
- provider timestamps where available;
- local receipt timestamp;
- raw payload.

Persist both:

```text
raw provider data
+
normalized representation
```

Do not integrate many providers at once.

Get one complete ingestion pipeline correct before expanding.

---

# 16. Phase 2 — Canonical Market Mapping

Start with a tightly bounded market universe.

Prefer:

```text
one major US sport
+
one or a few standard pregame two-way markets
```

Candidate markets include:

```text
moneyline
spread
total
```

Choose the initial sport and markets based on:

- Kalshi availability;
- external-provider availability;
- liquidity;
- mapping simplicity;
- data quality.

Document the choice.

Build deterministic matching:

```text
external event
↔ canonical event
↔ Kalshi event
```

and:

```text
external market
↔ canonical market
↔ Kalshi market/outcome
```

Add explicit tests for:

- home versus away;
- Over versus Under;
- Yes versus No;
- strike equality;
- start time;
- participant identity;
- market period;
- Kalshi YES/NO proposition mapping.

A missed opportunity is preferable to a semantic mapping error.

---

# 17. Phase 3 — External-Market Fair-Value Engine

This is the initial probability model.

Do **not** build an independent sports outcome model.

Version 1 should perform:

```text
external sportsbook odds
↓
implied probabilities
↓
de-vig
↓
external fair-value estimate
↓
quote-age measurement
↓
simple uncertainty representation
```

If only one quality source is available:

```text
Pinnacle via aggregator
        ↓
two-sided line
        ↓
de-vig
        ↓
Pinnacle-derived fair probability
```

is an acceptable baseline.

If several suitable sharp sources are already available:

```text
source 1
source 2
source 3
        ↓
de-vig individually
        ↓
transparent freshness-aware consensus
        ↓
fair probability
+
uncertainty
```

Do not add sophisticated machine learning before demonstrating that the baseline contains useful signal.

---

# 18. Phase 4 — Opportunity Recorder

Before simulating or placing trades, record every candidate opportunity.

For every observation retain:

```text
timestamp

canonical event
canonical market

Kalshi event ticker
Kalshi market ticker
Kalshi contract side

Kalshi best bid
Kalshi best ask
available size

provider observations
provider-derived fair probabilities
provider ages

consensus fair probability
uncertainty

raw edge
applicable fees
latency allowance
adverse-selection allowance
model-risk allowance

required threshold
estimated net edge

decision:
TRADE_CANDIDATE
or
NO_TRADE

decision reason

strategy version
mapping version
```

Log rejected opportunities too.

We need to understand both why the system traded and why it did not trade.

---

# 19. Signal Logic

Do not make the final strategy:

```text
fair probability - Kalshi price > 1%
```

Conceptually require:

```text
estimated raw edge
>
statistical uncertainty
+ applicable fees
+ latency allowance
+ adverse-selection allowance
+ model-risk margin
```

Some early values may initially be conservative assumptions.

The research program should progressively replace assumptions with measured empirical values.

---

# 20. Primary Research Questions

Once data collection works, answer these before attempting sophisticated modeling.

## External Source Quality

Determine:

- which source best predicts subsequent prices;
- which source tends to move first;
- which sources tend to follow;
- how stale observations are when received;
- how frequently sharp sources disagree;
- whether source quality differs by market or sport.

## Kalshi Response Behavior

Determine:

- how often Kalshi materially differs from external fair value;
- the distribution of those differences;
- how long discrepancies persist;
- how quickly Kalshi reacts after a sharp external move;
- how much executable liquidity exists during discrepancies;
- whether behavior differs by sport, market, time-to-start, liquidity, and volatility.

## Signal Validity

Determine whether:

```text
signal at time t
→ subsequent external market movement
```

and/or:

```text
signal at time t
→ subsequent Kalshi movement
```

occur systematically.

Test whether larger estimated edge corresponds to stronger subsequent price movement.

The first evidence of alpha should preferably be **forward market movement**, not merely final game-result P&L.

---

# 21. Phase 5 — Event-Driven Replay / Backtester

Do not backtest from one closing line per game.

Build a timestamped event-replay system.

A replay should conceptually reproduce:

```text
external source changes
↓
our system receives update
↓
fair value changes
↓
Kalshi book state at that moment
↓
signal
↓
decision
↓
hypothetical order
↓
simulated acknowledgment
↓
fill / partial fill / rejection
↓
subsequent market movement
```

Model at minimum:

- external-feed staleness;
- measured or pessimistic latency;
- legal Kalshi ticks;
- displayed available size;
- partial fills;
- order rejection;
- cancellations;
- lifecycle transitions;
- market suspension;
- applicable fees;
- correlated exposure;
- conservative queue assumptions.

Use walk-forward time validation.

Do not use random train/test splits for the market time series without a specific methodological justification.

---

# 22. Research Metrics

Do not judge the strategy using ROI alone.

Track at minimum:

```text
candidate opportunities
hypothetical trades
executed paper trades

raw edge
estimated net edge

Brier score
log loss
calibration

forward reference-price movement
forward Kalshi-price movement
closing-line value where useful

fill rate
partial-fill rate
rejection rate

provider latency
quote age
Kalshi response latency

expected P&L
realized/paper P&L

P&L per turnover
maximum drawdown
```

Analyze results by:

```text
sport
league
market type
provider
time-to-start
edge bucket
liquidity
volatility
```

---

# 23. Adverse Selection

Treat adverse selection as a first-class research problem.

After simulated or eventual real fills, measure reference-market movement approximately at:

```text
+1 second
+5 seconds
+30 seconds
+1 minute
+5 minutes
market close / efficient reference
```

If fills are systematically followed by unfavorable movement in sharp external markets, submission-time EV is probably overstated.

This becomes especially important for market making.

---

# 24. Phase 6 — Paper Execution

Only begin this after earlier components work reliably.

Implement realistic paper-order behavior for relevant Kalshi order types such as:

```text
IOC
FOK
GTC
GTT
post-only
```

where currently supported.

Model:

- legal ticks;
- acknowledgment;
- rejection;
- partial fills;
- cancellation;
- queue uncertainty;
- stale state;
- reconnects;
- lifecycle transitions.

Use deliberately pessimistic assumptions.

The backtester and paper trader should try to **destroy unrealistic profits**, not preserve them.

---

# 25. Hard Trading Stops

Future executable trading logic must refuse to operate when:

```text
external reference feed stale

Kalshi WebSocket disconnected

Kalshi book unsynchronized

market lifecycle unknown

market mapping unvalidated

request signing credentials unreliable

local order state disagrees with reconciliation

clock/time synchronization unreliable

API rejection behavior abnormal

risk or exposure limit exceeded
```

These are hard stops, not informational warnings.

---

# 26. Live Trading Is Out of Scope for the Initial Work

Do not submit real-money orders during this initial project cycle.

Do not treat the existence of order-client code as permission to use it.

Live deployment requires explicit user authorization after research and paper-execution evidence has been reviewed.

Likewise:

- do not materially increase API spending;
- do not purchase premium feeds;
- do not materially increase infrastructure costs

without user approval.

---

# 27. Later Research Directions

Do not prioritize these until the baseline external-market strategy has been evaluated.

## A. Learned Multi-Source Weighting

Research whether source weights should vary by:

- sport;
- market;
- liquidity;
- time-to-start;
- source age;
- volatility.

## B. Lead/Lag Trading

Study:

```text
sharp external source moves
↓
Kalshi remains unchanged
↓
does enough exploitable time remain to execute?
```

Measure this empirically.

## C. Passive Market Making

Study:

```text
reference fair value
+
Kalshi spread
+
book depth
+
inventory
+
fill probability
+
conditional post-fill fair value
+
maker economics
```

Do not calculate maker EV simply as:

```text
fair probability - quoted price
```

because fill probability is selection-biased.

## D. Native Kalshi Microstructure

Possible later features include:

- book imbalance;
- quote age;
- trade intensity;
- cancellation intensity;
- external source velocity;
- spread width;
- order-book depth;
- recent volatility.

Start with interpretable statistical methods before complex ML.

## E. Independent Sports Model

Only investigate this if there is a specific hypothesis that sports/statistical data adds information not already incorporated into professional markets.

It is **not required** for the initial strategy.

---

# 28. Evidence Required Before Controlled Live Trading

Positive backtest ROI is not sufficient.

Before recommending even tiny live deployment, look for evidence resembling:

1. thousands rather than dozens of timestamped candidate opportunities;
2. reliable deterministic mappings;
3. calibrated reference probabilities;
4. positive subsequent market movement after signals;
5. persistence under pessimistic latency;
6. realistic executable liquidity;
7. paper fills reasonably matching backtest assumptions;
8. persistence across multiple weeks;
9. results not dependent on a handful of extreme outcomes;
10. all applicable fees included;
11. no dependence on one provider timestamp artifact;
12. a sensible relationship between predicted edge and subsequent performance.

If evidence is weak:

```text
collect more data
or
reject the hypothesis
```

Do not force the project toward live trading.

---

# 29. Experiment Documentation

Every substantive experiment must record:

```text
Hypothesis

Why it could work

Dataset

Market universe

Date range

Method

Assumptions

Potential leakage / artifacts

Metrics

Results

Interpretation

Red-team objections

Decision

Next experiment
```

Negative results must remain documented.

Do not quietly discard failed hypotheses.

---

# 30. Cost Decision Framework

Before recommending a faster or more expensive provider, quantify:

```text
current provider latency

current opportunity frequency

current estimated signal value

percentage of opportunities lost to staleness

expected improvement from faster data

capital available

incremental expected value

monthly provider cost
```

The governing rule is:

> Purchase better data when measured evidence suggests its incremental expected value exceeds its incremental cost.

Do not buy institutional data simply because it is technically superior.

---

# 31. ORIGINAL FIRST WORK CYCLE — RETAINED CHECKLIST

The offline implementation and initial live audit have already been performed. Use this checklist to find remaining gaps; do not restart completed tasks. Execute the current work cycle at the top of this document.

Do not attempt to complete the entire roadmap in one pass.

Execute the following bounded cycle.

## Task 1 — Source Review and Architecture

Read `docs/SOURCE_RESEARCH.md` carefully.

Create:

```text
README.md

docs/ARCHITECTURE.md
docs/DATA_SCHEMA.md
docs/RESEARCH_PLAN.md
docs/ASSUMPTIONS.md
docs/EXPERIMENT_LOG.md
docs/DECISION_LOG.md
```

Identify assumptions in the research memo that require current verification.

Do not simply rewrite the memo.

Convert it into an implementable project design.

## Task 2 — Repository Bootstrap

Create the Python repository and development structure.

Add:

- dependency management;
- configuration;
- environment-variable handling;
- structured logging;
- typed domain models;
- test framework.

No credentials or secrets should be committed.

## Task 3 — Kalshi Integration Foundation

Verify current official Kalshi developer documentation.

Implement or cleanly stub interfaces for:

```text
authentication

events / markets

market-specific price ranges

WebSocket connectivity

market-specific book subscription

global/lifecycle feeds where relevant

private stream if credentials permit

local order-book state

order/reconciliation models
```

Focus on **data capture**.

Do not place orders.

Where credentials prevent live testing:

- create fixtures;
- mock responses;
- write parsers;
- write integration boundaries;
- test everything possible offline.

## Task 4 — External Provider Adapter

Verify current low-cost market-data options.

Use Owls Insight Pinnacle REST as the provisional primary provider; retain The Odds API only as an optional comparison.

Implement **one** provider completely before adding others.

For the selected market universe store:

```text
raw response

provider/source

event identity

market identity

side/outcome

raw odds

provider timestamp where available

local receipt timestamp

normalized record
```

## Task 5 — Canonical Market Mapping

Implement the canonical event and market model.

Support only the bounded initial market universe.

Add tests specifically designed to catch:

```text
wrong event

wrong team

home/away reversal

Over/Under reversal

strike mismatch

period mismatch

start-time mismatch

wrong Kalshi YES/NO proposition mapping
```

Favor no mapping over a questionable mapping.

## Task 6 — External-Market Fair-Value Engine

Implement the initial baseline:

```text
bookmaker odds
→ implied probabilities
→ proportional de-vig
→ provider-derived fair value
→ quote age
→ simple uncertainty representation
```

If multiple suitable sharp sources are already available, add only a simple transparent consensus.

Do **not**:

- build a sports prediction model;
- train ML models;
- use an LLM to predict game outcomes;
- over-optimize source weighting.

The initial objective is to test whether **professional external market information itself** produces a useful signal against Kalshi.

## Task 7 — Opportunity Logger

Compare external fair value against the current executable Kalshi book.

Log:

```text
candidate opportunities
+
NO_TRADE observations
```

with sufficient context to replay the decision.

Do not submit orders.

## Task 8 — Replayable Tests

Create replay fixtures for scenarios including:

```text
external sharp source moves first

Kalshi follows later

Kalshi has already repriced

external data becomes stale

incorrect mapping

source disagreement

Kalshi disconnect

market lifecycle transition

market suspension

illegal tick

missing initial book snapshot
```

The same replay must produce the same result every time.

## Task 9 — Initial Research Output

When the pipeline can process sample or live data, produce an initial research report containing:

```text
markets discovered

markets successfully mapped

mapping failures

external source freshness

provider timestamp quality

Kalshi order-book availability

candidate price discrepancies

edge distribution

observed lead/lag examples

liquidity observations

major data-quality problems

integration blockers
```

Do not make profitability claims from an inadequate sample.

---

# 32. Handling Blockers

If credentials or external access are missing:

Do **not** stop the whole project.

Instead:

1. implement the interface;
2. define typed models;
3. create representative fixtures;
4. create replay tests;
5. document exactly what access is required;
6. continue all work that does not depend on the credential.

Request user action only when it genuinely blocks further progress.

---

# 33. Required Status Report

At the end of each meaningful work cycle, report:

## Completed

Concrete work actually finished.

## Tests

What was tested and whether it passed.

## Findings

What the implementation or data currently suggests.

## Current Hypotheses

What presently appears plausible without overstating confidence.

## Problems / Uncertainties

API ambiguity, missing data, weak samples, data-quality issues, statistical concerns, or other blockers.

## Decisions

Important architecture or research decisions made and why.

## Next Highest-Value Step

Recommend **one primary next task** based on the largest remaining uncertainty.

## User Action Required

Only actions requiring:

- credentials;
- authorization;
- spending;
- account configuration;
- or another user-controlled dependency.

## Cost / Resource Usage

Report any:

- paid API cost;
- data cost;
- cloud cost;
- unusually expensive model usage;

incurred or proposed.

---

# 34. Decision Philosophy

Do not optimize for:

```text
lines of code

number of agents

number of models

number of integrations

architectural sophistication

number of supported sportsbooks

number of supported markets
```

Optimize for:

```text
              information gained
------------------------------------------------
engineering effort + money + model/resource usage
```

This project is an experiment.

It is an acceptable and useful outcome to determine that the proposed edge does **not** exist.

The research architecture should make it just as easy to reject the hypothesis as to support it.

---

# 35. Definition of the First Major Milestone

The first major milestone is reached when we can reliably perform:

```text
external market observation
        ↓
canonical market match
        ↓
de-vigged fair-value calculation
        ↓
timestamp/freshness evaluation
        ↓
matching Kalshi executable book state
        ↓
candidate-edge calculation
        ↓
persistent opportunity log
        ↓
historical replay
```

for the bounded initial market universe.

At that point, the project should be capable of beginning a statistically meaningful study of whether the opportunity exists.

That—not live trading—is the first milestone.

---

# 36. Begin Work

Continue with the **Current Work Cycle** at the top of this document. Preserve completed work and evidence; do not repeat authenticated discovery or paid-feed reads without a specific validation need.

Prioritize:

```text
correct data
        ↓
correct mapping
        ↓
timestamped history
        ↓
external-market fair value
        ↓
Kalshi opportunity measurement
        ↓
replayable evidence
```

over execution complexity.

Do not place real-money orders.

Do not purchase expensive data.

Do not build an independent sports-prediction model.

Do not build an autonomous trading agent.

Do not overengineer the infrastructure.

Build the smallest reliable research system capable of determining whether a genuine, repeatable, executable Kalshi pricing inefficiency exists.

Fee review must cover the exact event as well as its series, including event-level overrides. `event_fee_update` invalidates readiness pending authoritative fee/rules reconciliation; no live coordinator is claimed. See [Kalshi lifecycle documentation](https://docs.kalshi.com/websockets/market-and-event-lifecycle).

Owls three-query follow-up: stable prices and quote timestamps with advancing aggregate feed time; event refreshedAt/seenAt remained unchanged and event refresh ages were 65–86 seconds. See docs/OWLS_FRESHNESS_PROBE.md. Distinguish price-change age from event-refresh/feed age; no freshness gate was relaxed and no new live mapping approved.
