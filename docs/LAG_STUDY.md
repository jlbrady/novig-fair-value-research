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

## Results (run 2026-11-15 23:27Z, production data, `research/lag_study.py`)

Primary population: 95 closed `clv-v1` candidates over 45 events. Net CLV −0.37¢ ± 0.22¢;
after entry the Pinnacle fair moved −0.73¢ ± 0.24¢ and the Kalshi ask +0.76¢ ± 0.22¢.

| Entry raw edge | Candidates (events) | Net CLV |
| --- | --- | --- |
| [0, 2¢) | 63 (38) | −0.33¢ ± 0.30¢ |
| [2, 4¢) | 31 (23) | −0.38¢ ± 0.44¢ |
| [4, 8¢) | 1 (1) | +5.07¢ |
| ≥ 8¢ | 0 | — |

| Reference age at entry | Candidates (events) | Net CLV |
| --- | --- | --- |
| [0, 30 s) | 25 (12) | +0.20¢ ± 0.50¢ |
| [30, 60 s) | 45 (28) | −0.48¢ ± 0.31¢ |
| [60, 120 s] | 25 (23) | −0.26¢ ± 0.60¢ |

**Item 3 — no cap.** Neither boundary has 10 events above it: since the withdrawn-line fix
the large "edges" (such as DAL@CLE +23¢) no longer reach the candidate set at all, so a
cap would filter nothing.

**Item 6 — keep 120 s.** 60 s: dropped group −0.26¢ vs kept −0.37¢ (z = +0.16). 30 s:
dropped −0.58¢ vs kept +0.20¢ (z = −1.31): the direction the lag hypothesis predicts, but
short of 2 SE, and a 30 s limit would admit only 6% of valid observations. The polling
condition is not reached, so Owls polling is unchanged.

**Where the lag comes from.** Across 610,124 valid observations in the last two days the
reference age at scoring is p10 38 s, median 65 s, p90 116 s; 6% are under 30 s, none over
120 s. Ages include our own polling gap, but even the freshest decile is over half a minute
old, so a large part of the lag is upstream (Pinnacle → Owls → us) and faster polling alone
would not remove it.

**Secondary (clean paper trades, 28 events).** −1.02¢ ± 0.44¢; Pinnacle moved −1.42¢,
Kalshi +0.21¢. The [2, 4¢) bucket (−1.90¢ ± 0.75¢, 11 events) is worse than [0, 2¢)
(−0.46¢ ± 0.51¢), descriptive only. Paper trades carry no entry observation id for
the reference-age join, so their age buckets are empty.

**Basis note (2026-11-16).** The bug hunt (H1) found that `clv-v1` scores on the proportional
de-vig while entries are decided on the robust one, which biases CLV toward "edge". The results
above are left as recorded. The harness keeps the primary population on `clv-v1`
(`basis="proportional"`) so this study stays reproducible; the secondary trade population now
comes from `clv-trades-v2` (robust close). A robust-basis re-run is a new study version.
