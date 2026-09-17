# First live integration audit

Recorded: 2026-09-17T20:49:55.525248+00:00. Read-only bounded validation; no orders or subscription changes.

- Signed Kalshi portfolio balance GET succeeded. Balance values are withheld here.
- One Owls NFL request returned 16 normalized spread quotes across eight events. Normalization does not approve rules.
- KXNFLSPREAD metadata: quadratic_with_maker_fees, multiplier 1. First page: 100 open markets with a remaining cursor; discovery is incomplete.
- Selected protocol-validation contract: `KXNFLSPREAD-26SEP21NYGLAR-NYG8`. New York G winning by more than 7.5 points was not in the eight-event Owls snapshot. This is not an approved main-line match.
- Signed WS capture stopped after 20 seconds: two subscription acknowledgments, one snapshot, 34 market lifecycle messages, zero book deltas and zero book errors. Fractional quantities parsed successfully. This validates handshake/snapshot parsing, not delta continuity or sustained latency.
- price_ranges produced 99 interior penny ticks. Event metadata returned no fee fields; that does not establish absence of overrides or account precision.

## Settlement blocker

The [official FOOTBALLSPREAD terms](https://assets.kalshi.com/contract_terms/FOOTBALLSPREAD.pdf) include overtime for an unspecified entire-game period, but disrupted games and some venue changes can settle at an exchange-determined last fair price. The terms include 48-hour rescheduling and 55-minute completion conditions. These are not automatically equivalent to sportsbook void/refund rules. The current binary expected-payout formula does not model these exceptional settlements.

Do not approve mappings from titles or short rules_primary text alone. Review complete terms and provider void rules, retain a terms hash, and model exceptional payouts or exclude the contract. rules_confirmed and fee_verified remain false.

Terms SHA256: `1daaea87a853adcb485bdb80fb8bd5c5fa7c831d8e237f7446bc16ea43705f5a`. PDF and raw responses are retained in ignored local data; authentication headers and private key material were not logged.

## Next bounded work

Find exact event/half-point line overlap with fixed pagination budget. Resolve full settlement compatibility and expected-payout modeling before candidate approval; review event fees/account precision; then observe real book deltas. No profitability inference follows from this sample.

Follow-up bounded discovery and settlement implementation are recorded in [CURRENT_CYCLE_REPORT.md](CURRENT_CYCLE_REPORT.md). The original handshake evidence above is preserved; it does not establish live delta continuity.
