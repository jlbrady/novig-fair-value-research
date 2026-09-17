# Multisport real-sample report — 2026-09-17

The read-only research pipeline now runs from Owls odds through exact participant/line and milestone-start verification, de-vig, conditional fee-adjusted pricing, sequenced Kalshi books, persistent observations and deterministic decision replay. Normal-settlement assumptions are explicit; execution approval is separate. No order methods, demo trades or purchases were added.

## Scope and matching

User direction broadened the universe and accepted proceeding with normal-settlement research despite rare exceptional payouts. Nine reusable profiles cover NFL, MLB, NBA, NHL, NCAAF, EPL, UCL, ATP and WTA. Profiles are supported routes/semantics, not proof of current quotes or validated mappings in every league.

Discovery actually queried NFL, MLB, soccer Premier League, ATP, WTA, NBA, NHL and NCAAF source scopes. NBA/NHL returned no current odds; ATP Kalshi match discovery returned zero open contracts. NCAAF needs further exact alias coverage. UCL has a configured profile/observed Kalshi series but was not source-sampled this cycle. EPL substring discovery returned other countries and U21 competition; exact league filtering excludes those rows. Soccer three-way winners and integer/quarter lines remain excluded; main half-point totals are supported. Tennis live/suspended rows and doubles lacking exact participants are excluded.

The successful sample selected five contracts across four leagues. Every selected event used exact participant aliases/sets, exact line where relevant, current active/rules checks and an exactly equal Kalshi milestone UTC start. Other dates and schedule mismatches were rejected. Home/away labels come from Owls; YES explicitly identifies the reviewed participant/proposition. Alias coverage is deliberately finite; unseen names require deterministic additions rather than fuzzy approval.

| League | Source participants | Market | YES side | API fee multiplier |
| --- | --- | --- | --- | ---: |
| WTA | Marta Kostyuk / Liudmila Samsonova | MONEY | HOME | 1 |
| MLB | New York Mets / Philadelphia Phillies | MONEY | HOME | 0.5 |
| MLB | Chicago White Sox / Detroit Tigers | MONEY | HOME | 0.5 |
| NFL | Buffalo Bills / Detroit Lions | SPREAD | HOME | 1 |
| EPL | Tottenham Hotspur / Aston Villa | TOTAL | OVER | 1 |

Mappings, profile settings, terms hashes and fee evidence are saved in `config/research_mappings.json`. They are dated research records, not permanent active/trade-approved mappings. Refresh source, metadata and lifecycle before reuse. Full term PDFs are retained in ignored `data/reference/`.

## Fee confirmation and assumptions

Selected series reported quadratic_with_maker_fees except EPL quadratic. MLB multiplier was 0.5; NFL/EPL/WTA were 1. The general taker model uses 0.07 × multiplier × quantity × price × (1-price), followed by configured conservative rounding. Selected-event fee-change endpoints returned complete histories with no applicable overrides. A subsequent series fee-change audit returned an empty series_fee_change_arr. This is point-in-time API evidence, not a permanent exemption or account clearing-precision confirmation.

Account balance precision was not independently confirmed; estimates use conservative .01 dollar debit alignment without rebate credits. Fees are evaluated at one research contract; different quantities/fill fragmentation need recomputation. [Official schedule](https://kalshi.com/docs/kalshi-fee-schedule.pdf), [fee rounding](https://docs.kalshi.com/getting_started/fee_rounding) and [event fee-change endpoint](https://docs.kalshi.com/api-reference/events/get-event-fee-changes) remain the references. API multipliers are retained explicitly; historical PDF tables cannot override observed current series/event metadata silently.

## Protocol failure and correction

The first five-market attempt received snapshots and one real delta, then stopped: separate subscribe commands were merged by the server into one sid, including sequenced control acknowledgments. Treating each ladder as its own sequence scope falsely rejected the delta. The failed sample is preserved, not discarded.

The corrected client subscribes once with all market tickers. SubscriptionBooks consumes every sequenced message by sid, including control messages, then routes snapshots/deltas to market-local ladders. Any duplicate/gap/unexpected book invalidates the affected shared state; disconnect clears sequence state. Market/fee lifecycle still invalidates readiness. [Official orderbook documentation](https://docs.kalshi.com/websockets/orderbook-updates) supports multi-market tickers and sequenced snapshots/deltas.

## Successful sample and replay

Capture interval: 2026-09-17T21:36:57.808004+00:00 to 2026-09-17T21:37:44.517635+00:00 (about 47 seconds). Five snapshots, 92 orderbook deltas, two subscription acknowledgments, zero book/sequence errors. One initial, one middle and one final Owls snapshot per selected league: 12 source requests.

850 receipt-timed opportunity observations were persisted with full inputs. All 850 recomputed byte-for-byte identically via replay_decision, including decision IDs. This is decision-input replay, not an independent raw-frame or fill replay. Observations share five contracts and repeated quotes; 850 is not an independent sample size or opportunity episode count.

All conditional net-edge estimates were negative after configured fees, .02 uncertainty and execution/model allowances: approximately -0.052 to -0.078 dollars per $1 payout. Zero conditional research candidates and zero trading candidates. No forward-markout, fill, calibration or profitability inference follows from a short sample.

## Source freshness

Price-change timestamps and event re-observation timestamps are now retained separately. Research profiles explicitly use provider event freshness.refreshedAt; missing evidence fails closed rather than falling back to aggregate feed age. A provisional 120-second event-refresh policy and 60-second book-age policy are recorded in every sampled decision. These are research settings, not calibrated production limits; the default NFL config was not silently relaxed.

Selected quote refresh age ranges during the sample: {"EPL": {"max": 563.136511, "min": 518.465365}, "MLB": {"max": 1330.096511, "min": 162.840365}, "NFL": {"max": 280.242511, "min": 235.571365}, "WTA": {"max": 3715.270511, "min": 3670.599365}} seconds. All observations failed the 120-second reference policy. A recent sport-wide heartbeat is insufficient to certify each event. Long price-change age by itself is no longer equated with stale price availability in opted-in profiles. The [Owls reference](https://www.owlsinsight.com/docs) describes feed-level activity; provider event-field semantics still require confirmation beyond observed behavior.

## Settlement treatment

Rare exceptional payouts do not block matching, live capture or conditional discrepancy research. semantics_validated records the exact normal-market identity; validated remains false for trading. research_normal_settlement enables a separate conditional research classification subject to the same timing/book/liquidity/fee gates. No probability of rare settlement was fabricated, and no unconditional EV was claimed. Economic payout bounds remain available if defensible evidence is later supplied.

## Validation

94 tests passed. Coverage includes multisport totals, regulation soccer, exact competition fencing, provider refresh versus price-change age, live flags, shared subscription/control-message sequences, gaps/duplicates, exact milestone start, decision-input replay and stale-source rejection despite conditional research mode. Lint and formatting passed.

## Next highest-value step

Run an automated, quota-budgeted observational recorder on a small rotating set of matched active events over longer windows. Measure actual per-event refresh intervals, source price changes and conditional discrepancies with forward markouts; cluster repeated observations into episodes. Start with MLB/NFL while including available EPL/WTA overlap. This resolves whether source lag is structural and whether useful discrepancies ever survive costs. Keep quiet/old observations as diagnostic data, not candidates. Do not buy faster data until measured opportunity evidence justifies it.

Before demo orders: reliable sustained raw-event replay/reconnect/reconciliation, calibrated freshness and risk settings, pessimistic paper fills, and explicit demo-phase authorization. Demo remains deferred. No human action is currently needed for continued read-only research.

## Costs and limitations

This cycle retained 59 Kalshi REST responses and 29 Owls responses, including discovery, the failed protocol attempt and justified corrected capture. No The Odds API requests, subscription changes, cloud deployment, purchases or trades. Owls calls may consume existing quota; incremental billing cannot be inferred. Capture was bounded, not a continuing service.
