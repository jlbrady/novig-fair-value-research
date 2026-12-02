# Architecture

> Paper-only venues (2026-12-01): `nfr.venues` (Novig public reads, ProphetX fixtures),
> `research.venue_census` (matching and rows on the same Pinnacle quotes) and `nfr.paper_best`
> (the $1 best-venue paper strategy) run only behind runner flags; see
> `docs/VENUE_VERIFICATION_NOVIG_PROPHETX.md`.
>
> v1.0.0 adds a third process, the real-money executor (`nfr.live`, `executor` container): it mirrors fresh paper trades into Kalshi immediate-or-cancel orders behind the gates in `docs/LIVE_TRADING.md`. The research pipeline below is unchanged.

One Python asyncio process, typed Pydantic models, deterministic Decimal arithmetic and single-writer fsynced JSONL. No infrastructure is provisioned.

Owls raw HTTP → SDK envelope validation → American odds conversion → canonical NFL home-handicap line → reviewed Kalshi proposition → per-source de-vig/age → synchronized YES/NO book → series/account fee estimate → deterministic candidate/rejection record → receipt-ordered replay.

`kalshi.py` replaces the previous destination integration: public GET discovery, signed private GETs, RSA WS handshake, explicit subscriptions, fixed-point price-level snapshots/deltas, legal-price ranges and conservative fee estimates. The research client has no trading POST/DELETE methods; real-money orders live only in `nfr.live.venue` (one create-order call, v1.0.0; see `docs/LIVE_TRADING.md`). `mapping.py` accepts only reviewed semantic metadata with matching market/event tickers and contract-rules hash. Unknown or changed rules fail closed. Kalshi YES/NO semantics replace outcome indices and IDs.

Book state is INITIALIZING until a valid sequenced snapshot. Signed deltas add/subtract decimal contracts from aggregate levels; quantities are not divided by 100. YES ask = 1 - best NO bid, and vice versa. Subscription sid/seq must be continuous; duplicate or missing messages invalidate state. WS uses one orderbook subscription per market to make subscription sequence checks sound. Empty ladders are valid empty books, not liquidity.

Disconnect/lifecycle change clears the book and event knowledge; resnapshot plus authoritative status/start/rules reconciliation are required. Market status active alone cannot establish pregame. REST books are recorded but cannot initialize sequenced WS deltas. Raw trade/private frames can be captured later through explicit subscriptions; no fill simulation or complete account reconciliation exists yet.

Opportunity evaluation records explicit Kalshi contract side, canonical side, reviewed mapping, full book levels, risk/strategy/ticks, source provenance and rejected reasons. Fees are evaluated at minimum research quantity using reviewed selected-series parameters and conservative balance alignment. Unknown fee model or unverified schedule refuses candidates; no maker credits or zero-pregame-fee assumption survives the pivot. Candidate liquidity gates remain 10% displayed participation and two legal ticks; trailing volume is unknown.

Optional Dockerfile builds the CLI on Python 3.13; .dockerignore excludes local data, env files, PEM/key files, git and caches. PostgreSQL/Parquet remain deferred volume-driven choices. Archive documents preserve historical evidence, but active config/code/schema/fixtures exclusively target Kalshi.

Fee review must cover the exact event as well as its series, including event-level overrides. `event_fee_update` invalidates readiness pending authoritative fee/rules reconciliation; no live coordinator is claimed. See [Kalshi lifecycle documentation](https://docs.kalshi.com/websockets/market-and-event-lifecycle).

For a buy held to binary settlement, with fair win probability `q`, executable ask `p` and quantity `C`, the modeled taker fee is `F_model = M × 0.07 × C × p × (1 − p)` for an approved general quadratic schedule. The implementation rounds the modeled fee upward to six dollar decimals, then aligns the purchase debit to reviewed account balance precision, without crediting accumulator rebates. Let this conservative total fee/rounding debit be `F`.

`expected_profit_dollars = C × (q − p) − F`

_Research candidate gate (`nfr.signals`, strict capture path). The automated paper strategy
`ssd-paper-ev` instead uses robust fair − ask − fee > 0 with no allowances; see
[PAPER_DEMO_CONTRACT.md](PAPER_DEMO_CONTRACT.md)._

`estimated_net_edge = q − p − F/C − uncertainty − latency_allowance − adverse_selection_allowance − model_risk_allowance`

A candidate requires `estimated_net_edge > required_net_edge` and every mapping, fee, freshness and liquidity gate. This is profit per $1 payout, not return on invested cash; cash ROI before risk buffers would divide expected profit by `C × p + F`. Evaluation currently uses the minimum research quantity and one hypothetical fill; larger sweeps must recompute fees by actual price/quantity and rounding, and a taker exit would require a separate exit-fee model. This settlement formula assumes the reviewed exhaustive binary contract, not a push/void/split payout.

Sources: [Kalshi fee schedule](https://kalshi.com/docs/kalshi-fee-schedule.pdf) and [fee rounding](https://docs.kalshi.com/getting_started/fee_rounding).

SettlementReview is now mandatory for validated mapping and economically scored candidates. Full venue/provider rule documents must match the retained reviewed hashes. Unknown exceptional probability or missing evidence leaves economic edges unscored; conditional binary edges remain explicitly diagnostic.

For an evidenced upper bound e covering all mismatched settlement/conditioning states, conditional probability q on matching states, and exceptional payout in [0,1], expected payout lies in [(1-e)q, q+e(1-q)]. Evaluate each canonical side separately using its conditional q. Signals use the lower bound before fees/risk buffers. This requires evidence for both e and the conditional probability interpretation; the code does not manufacture that evidence. No current live review qualifies.

research/overlap_audit.py enforces at most five discovery page reads and 90 seconds, with no new Owls read unless --refresh-source is supplied (one snapshot maximum). Recorded pages are reused as historical observations; cursor exhaustion does not imply an atomic current market census. Explicit aliases and rule text generate proposals only; they do not validate start times or semantic mappings.

## Multisport and shared sequences

Sport profiles and exact proposal checks live in src/nfr/sports.py. Owls now supports
NFL/MLB/NBA/NCAAB/NHL/NCAAF/soccer/tennis routes; exact EPL competition filtering prevents
U21/country leakage. Full-game moneyline and half-point spread/TOTAL markets are normalized
where the provider exposes them; soccer totals are REGULATION_ONLY, MLB includes extra innings,
NHL includes overtime/shootout, NBA/NCAAB/NCAAF/NFL include overtime, and tennis is match
winner. Three-way soccer, unsupported units, integer/quarter lines and live markets fail
normalization.

One shared orderbook subscription covers all selected markets. SubscriptionBooks validates every sequenced message by sid, including control messages, before routing to individual ladders. This replaces the earlier incorrect one-subscribe-per-market assumption: the live server merged those requests. Gaps/duplicates invalidate state.

Opt-in research profiles distinguish observed_refresh_timestamp/freshness_basis from source_timestamp. A provisional research-only 120s event-refresh/60s book policy applies to the captured sample; default live policy remains unchanged. Conditional research pricing/classification proceeds under normal-settlement assumptions while preserving NO_TRADE for unapproved unconditional economics. replay_decision verifies full recorded decision inputs, not raw continuity or fills. See MULTISPORT_RESEARCH_REPORT.md.

## Offline observation analysis

nfr.observations deduplicates decision IDs, groups consecutive economic states per ticker/contract side and counts contiguous conditional candidate episodes. It measures receipt-time as-of forward bid/reference diagnostics, excluding stale/invalid endpoints and censoring targets beyond capture end. research/analyze_multisport_sample.py checks capture scope/count and full-input decision replay before writing derived/multisport_observation_analysis.json. No future backfill, execution or independence claim. See OBSERVATION_ANALYSIS_REPORT.md.
