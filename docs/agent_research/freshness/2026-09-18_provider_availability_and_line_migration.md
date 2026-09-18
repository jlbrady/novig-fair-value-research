# Provider availability and main-line migration

## Metadata
Worker role: parent (integration), building on the concurrent normalizer work
Date: 2026-09-18
Repository commits: `b7c047e` (alternate lines), `1ee67b7` (selection policy)
Branch: main
Task: explain the near-kickoff capture failure and record how the provider behaves around start
Status: complete
Relevant project phase: Cycle 9/10 capture design

## Question Investigated
Why did the 23:54Z near-kickoff window watch a two-day-out EPL total instead of the matched
NFL spread, and what does the provider do with events as kickoff approaches?

## Evidence Inspected
`data/raw/owls_insight.jsonl` (23:54:25Z and 00:28:33Z payloads),
`data/derived/longer_window_capture_*.json`, `data/derived/alt_line_coverage.json`,
`research/provider_availability_probe.py`, `research/alias_proposals.py` output.

## Findings
- VERIFIED FACT: at 23:54:25Z the Buffalo event was present and `scheduled`, but its main
  spread had migrated to BUF −5 / DET +5; the mapped −5.5 strike survived only in
  `alternateLines` (BUF +102, DET −113). Normalization discarded alternates at the time,
  so the recorder reported the pair missing and ranked the candidate last.
- VERIFIED FACT: realtime payloads include `alternateLines` by default — byte-identical
  responses with and without `alternates=true` (92,037 bytes, 386 alternate entries,
  16 spread events).
- EMPIRICAL OBSERVATION: at 00:28:33Z the MIN@LAA event was present with an unchanged
  price (last change 22:36:15Z) and a frozen refresh clock (13.6 minutes old, not
  advancing). Its clock reactivated at 00:41:45Z, after which the same market produced
  fresh references (YES fair 0.5129 against Kalshi 0.51/0.52).
- EMPIRICAL OBSERVATION: a live NFL board poll after kickoff showed the started game
  present again as an in-play event with in-play markets.

## Important Negative Findings
- The provider does **not** drop an event permanently at kickoff; the earlier
  "event disappeared" reading was a field-extraction error in an ad-hoc check
  (`home`/`homeTeam` instead of `home_team`).
- A mapping whose exact strike is no longer the main line is *not* dead once alternates are
  retained, but it is unquotable if alternates are dropped.

## Assumptions
Realtime default-inclusion of alternates was verified on one board (NFL) and one time.

## Unresolved Questions
How close to kickoff the provider keeps publishing alternates for a given strike.

## Risks / Failure Modes
Mapping a strike that the provider stops quoting makes the candidate permanently unusable;
the selection policy now reports `MISSING_SOURCE_PAIR` rather than silently substituting
another market.

## Recommended Next Action
Before any slate capture, run `research/alias_proposals.py` for the league and confirm each
mapped strike is present in the provider board (main or alternate).

## Reusable Artifacts
`research/provider_availability_probe.py`, `research/alias_proposals.py`,
`tests/test_alias_proposals.py`, `data/derived/alt_line_coverage.json`.

## Conclusion
Near-kickoff failure modes are line migration (fixed by retaining alternates) and
silent substitution (fixed by the time-window selection policy).

## Reuse Status
CURRENT
