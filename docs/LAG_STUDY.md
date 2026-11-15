# Reference-lag study (`lag-study-v1`) — pre-registration

Written and committed on 2026-11-15 **before** the harness was run on production data. The
buckets, populations and decision rules below are fixed; any later change is a new study
version and is reported alongside this one, never instead of it.

## Question

Our Pinnacle reference reaches us up to `PAPER_MAX_SOURCE_AGE_SECONDS` (120 s) late, and
news reaches Kalshi traders faster. After taker entries the Pinnacle fair moved −0.97¢
toward Kalshi while Kalshi moved +0.37¢ (41 clean closed trades). Do apparent edges that are
large, or priced off an old reference, close worse than the rest — and would a cap or a
tighter age limit have improved closing-line value?

## Data

- `research/lag_study.py`, read-only. No provider requests.
- **Population (primary)**: `clv-v1` candidates (the first fee-clearing valid observation of
  each live opportunity), status `closed`, scored as in `clv-v1` (net CLV = closing fair −
  entry ask − entry taker fee). Alternate-line candidates entered before the withdrawn-line
  fix (2026-11-15T00:22Z) are excluded: their references were often withdrawn quotes.
- **Population (secondary, descriptive)**: clean `ssd-paper-ev` paper trades from
  `clv-trades-v1`.
- Reference age at entry = `observations.quote_age_seconds` of the entry observation.
- Every statistic is a mean of per-event means, with the standard error across events.
  The difference between two groups uses SE = √(SE₁² + SE₂²); the groups can share events,
  so this is approximate and stated as such.

## Item 3: edge-size cap

Buckets of entry raw edge (fair − ask): `[0, 2¢)`, `[2, 4¢)`, `[4, 8¢)`, `≥ 8¢`.

**Rule.** Ship a cap at boundary B ∈ {4¢, 8¢} (the lowest that qualifies) only if:
1. the group with raw edge ≥ B has ≥ 10 closed events;
2. its mean net CLV is below zero; and
3. it is below the < B group by at least 2 SE of the difference.

Otherwise no cap. A cap ships as a new taker version (`ssd-paper-ev` 2.4.0) with this study
cited; it rejects entries whose raw edge is ≥ B.

## Item 6: reference age at entry

Buckets of reference age: `[0, 30 s)`, `[30, 60 s)`, `[60, 120 s]`.

**Rule.** Tighten `PAPER_MAX_SOURCE_AGE_SECONDS` to A ∈ {60, 30} (the loosest that
qualifies) only if:
1. the groups with age ≥ A and < A each have ≥ 10 closed events;
2. the ≥ A group's mean net CLV is below zero; and
3. it is below the < A group by at least 2 SE of the difference.

Otherwise the limit stays at 120 s. Also reported, descriptive only: the distribution of
reference ages across all valid observations, to separate "Owls/Pinnacle updates slowly"
from "we poll slowly". Polling Owls more often is considered only if the rule tightens the
limit and that would cut eligible entries by more than half, and only within the existing
300k/month plan; it needs no new spending, but it is reported for an owner decision, not
changed automatically.

## Not in this study

The Kalshi-move guard, the Kalshi-mid blend and the persistence filter (backlog items 2, 4,
5) are not tested here; the harness is built so they can be added as later study versions.
