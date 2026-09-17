# Archived Novig-era context — not current Kalshi guidance

# Authoritative source review — 2026-09-17

Sources were retrieved during this work cycle; they establish documented behavior, not authenticated empirical behavior. Research memo pricing is broadly consistent with the selected vendor's site, but several integration examples require correction.

| Area | Verified documentation and implementation consequence |
| --- | --- |
| Access/auth | [Authentication](https://docs.novig.com/api-reference/authentication): request client ID/secret from Novig; production emm-token JSON uses grant_type/client_id/client_secret, not memo camelCase. Guide says 30-minute tokens. Token response shape is unspecified and remains a mock-tested boundary. |
| Auth discrepancy | Embedded OpenAPI examples still mention auth.novig.us/oauth/token plus audience; [WS auth](https://docs.novig.com/api-reference/WSS/authentication) gives QA auth-qa.novig.us/oauth/token. URL/audience configurable; confirm granted environment before use. |
| REST/rate limits | [REST](https://docs.novig.com/api-reference/rest-api): nbx/v2 production/QA; 5s timeout; normal reads 256/s, event screener 1024/s, user history 32/s burst and 512/min sustained. Retry-After/reset are milliseconds. Lifecycle page separately says event reads 512/s: inconsistent, so this prototype never approaches either limit. |
| Discovery | [Events](https://docs.novig.com/api-reference/events/get-events), [markets by event](https://docs.novig.com/api-reference/markets/get-markets-by-event): currency required for books; event.game has teams/start; outcomes have index and competitor. Period and settlement agreement are not established by generic DTO alone. |
| Binary semantics | [Outcome IDs](https://docs.novig.com/api-reference/outcome-ids): MONEY index 0 home/1 away; TOTAL 0 over/1 under; three-way results are separate Yes/No binaries. Never infer semantics from array order. |
| Tick rules | [Ticks](https://docs.novig.com/api-reference/markets/get-ticks): array of legal prices; published example truncated; fetch full set dynamically. |
| Streaming | [Book channel](https://docs.novig.com/api-reference/WSS/orderbook-channel): per-market initial book, global tape has no snapshot; PLACE/CANCEL bare ticks; qty is remaining minimum units. Actual initial WS snapshot DTO still needs a captured example. REST book uses outcomeLadders containing bids, so ask derives from opposite bid. |
| Lifecycle | [Lifecycle](https://docs.novig.com/api-reference/WSS/lifecycle-channel): OPEN/START/END/CLOSE plus repeatable EVENT_GOLIVE/EVENT_UNLIVE; live edges drain orders; bootstrap event status via REST after reconnect. Tick's nested event join can be stale. |
| Private/order state | [Private](https://docs.novig.com/api-reference/WSS/private-channel): automatic subscription when authenticated, enveloped place/fill/cancel; fees only in fill history. [Order acceptance](https://docs.novig.com/api-reference/orders/place-order) is queued, not proof of fill. No submission client built. |
| Keepalive | [Heartbeat](https://docs.novig.com/api-reference/WSS/heartbeat): protocol Ping every 15s; automatic Pong, no JSON ping/pong. Reconnect resubscribes and invalidates book state. |
| Fees | [Fees](https://docs.novig.com/fees): straight pregame fills uncharged; current live taker fee coefficient .03, per $1 contract; 100 qty=1 contract. No live fee or maker-credit strategy included. |
| GraphQL | [Overview](https://docs.novig.com/api-reference/graphql/overview): deprecated; new integration uses NBX. |
| Odds API pricing | [Official plans](https://the-odds-api.com/): free 500 monthly credits, paid plans start $30/20K and $59/100K; historical excluded on free. Pinnacle listed, but most (not all) books on free. No paid plan selected. |
| Coverage/quotas | [Bookmakers](https://the-odds-api.com/sports-odds-data/bookmaker-apis.html), [v4 docs](https://the-odds-api.com/liveapi/guides/v4/): NFL/h2h supported; bookmakers parameter can select Pinnacle; quota cost depends on requested markets and bookmaker groups; capture actual usage headers. Historical data begins 2020, five-minute snapshots from September 2022 on paid access. |
| Refresh | [Update intervals](https://the-odds-api.com/sports-odds-data/update-intervals.html): featured pregame 60s/in-play 40s, exchange 20s/10s; cadence tightens near start. Polling faster does not create fresher source data. |

The v4 rate-limit section describes 429 handling. The memo’s numeric request-frequency limit was not confirmed in the retrieved page; do not treat it as a guaranteed account allowance. The adapter makes one manual request without retries. Terms/access remain account-dependent and should be checked at provisioning. No credentials were read or authenticated requests issued during this cycle. Alternate vendors were not integrated or purchased: no measured latency/edge evidence warrants expansion.

Important memo discrepancies: auth request camelCase corrected to snake_case; private channel requires no explicit subscription; protocol heartbeat replaces ambiguous application ping wording; partial-fill PLACE is an absolute quantity; user-history limits are tighter than generic read limits. Documentation also disagrees internally on some rate/auth examples and the batch-size index summary (1024) versus endpoint details (256); batch trading is unused.

## Owls focus revision

[Owls docs](https://www.owlsinsight.com/docs) describe Bearer authentication, dedicated Pinnacle `/api/v1/{sport}/realtime` and `meta.freshness.ageSeconds/stale`. Normalized main-market examples use American odds, with signed spread points and optional suspension/alternate fields. SDK 0.20.0 from [official PyPI package](https://pypi.org/project/owls-insight/0.20.0/) was inspected: async get_realtime(sport, league), RealtimeResponse.data event list, permissive extra fields and opt-in retries. Implementation pins that SDK, captures raw HTTP before parsing and disables retries.

[Official plans](https://www.owlsinsight.com/) list MVP at $49.99/month with 300K monthly requests and 400/min; no plan purchased. [Terms](https://www.owlsinsight.com/terms) and account entitlement need review at provisioning; vendor uptime/freshness claims remain unmeasured. Direct requests for structured docs metadata received HTTP 403 in this environment; no key was supplied, and web-readable documentation plus official SDK remain the offline sources.

[Current Pinnacle API page](https://www.pinnacle.com/en/api) permits applications from individuals/businesses and prediction-market users with variable pricing, correcting the original memo's blanket public-access assumption. No application sent and no direct adapter added.
