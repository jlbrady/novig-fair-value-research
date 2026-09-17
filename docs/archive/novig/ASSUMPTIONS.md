# Archived Novig-era context — not current Kalshi guidance

# Assumptions register

| ID | Assumption | Status / validation |
| --- | --- | --- |
| A01 | External sharp prices contain information useful against Novig | Untested economic hypothesis; requires joint timestamped observations |
| A02 | NFL moneyline rules agree including overtime and tie/void handling | Unverified live; synthetic fixtures assert agreement explicitly |
| A03 | Pinnacle is available via configured Odds API account | Listed source; free-tier access and per-sport availability require credential check |
| A04 | Provider last_update measures true source freshness | Unsupported; treated only as provider observation time, never source-market event time |
| A05 | Probability uncertainty floor of .02 | Conservative illustrative proxy, not a calibrated standard error or confidence interval |
| A06 | Latency .005, adverse selection .005, model margin .01 per payout | Unmeasured configurable allowances; replace with empirical conditional movement |
| A07 | Pregame straight-contract trading fee is zero | Official fees reviewed 2026-09-17; config review expires in 30 days; live/RFQ unsupported |
| A08 | Dynamic ticks are required | Confirmed documentation; fixture ticks synthetic; production must fetch complete table |
| A09 | WS initial snapshot follows REST BookResponseDto | Not established; only fixture contract implemented, validate actual WS shape before normalizing |
| A10 | OAuth token response uses access_token/expires_in | OAuth-standard boundary tested with mocks; live guide does not specify response schema |
| A11 | Exact team display names identify competitors reliably | Provisional bounded identity convention; no fuzzy matching; reviewed alias/ID table needed for live breadth |
| A12 | .03 live taker coefficient and maker credit economics | Currently documented, but unused because live and maker quoting are out of scope |
| A13 | Displayed liquidity is executable | Not established; candidate sizing is observation only, no simulated fill claim |
| A14 | Local clock agrees with source clock | Live NTP/skew monitoring not implemented; negative/future ages fail closed |
| A15 | Bare tick receipt order establishes uninterrupted sequence | No documented sequence guarantee; invalidate on connection loss or malformed frames; live continuity audit required |

No assumption implies positive EV or authorization to submit orders. More sophisticated consensus and ML are deferred until data proves value.

## Updated focus assumptions

| ID | Assumption | Status / validation |
| --- | --- | --- |
| A16 | Owls Pinnacle feed is fresher and more informative than slower controls | Vendor claim only; requires authenticated age/lifetime/forward-movement benchmark |
| A17 | Owls MVP advertised entitlement and quotas match supplied key | Public plan reviewed; validate granted key; no subscription purchased |
| A18 | NFL main spreads are the best first research target | New category memo ranking is a prior; actual Novig coverage/depth may demote it |
| A19 | Normalized Owls sports responses follow SDK RealtimeResponse.data event list | Official SDK 0.20.0 inspected and mocked offline; live payload can contain extras or differ |
| A20 | Per-quote last_update and provider freshness are truthful source-age measurements | Unverified timestamp meaning; both retained separately, neither treated as source-market event time |
| A21 | Half-point spread de-vig maps to an identical Novig binary | Requires rule and strike anchoring review; integer pushes and quarter lines rejected |
| A22 | 15s maximum reference age, 10% depth participation and two-tick maximum spread | Provisional gates, not optimized thresholds; test against observed liquidity and movement |
| A23 | Date/season claims in category memo determine current coverage | Not encoded; actual provider/Novig discovery and authoritative schedules at rollout govern activation |
| A24 | New bankroll sleeves, Kelly caps and 1.5-cent hurdles are deployment policy | Not adopted: no capital allocation/live sizing in this read-only system; conservative existing buffers retained |

A03 is now optional-control context rather than the primary access requirement. A09/A10 remain open Novig integration questions. Direct Pinnacle availability is now explicitly bespoke/application-gated rather than categorically unavailable; it remains no dependency.
