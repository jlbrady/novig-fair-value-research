"""Reproduce synthetic first-cycle summaries. Run: python research/first_cycle_report.py."""

from collections import Counter
from decimal import Decimal
from pathlib import Path

from nfr.replay import replay

paths = sorted(
    p
    for p in Path("tests/fixtures").glob("*.json")
    if p.stem not in {"kalshi_book", "odds_api", "owls_response"}
)
rows = []
records = []
for path in paths:
    run = replay(path)
    records.extend(run)
    rows.append(
        f"| {path.stem} | {len(run)} | {sum(r['decision'] == 'TRADE_CANDIDATE' for r in run)} | "
        f"{', '.join(run[-2]['reasons'])} |"
    )
edges = sorted(r["raw_edge"] for r in records if r["raw_edge"] is not None)
net = sorted(r["estimated_net_edge"] for r in records if r["estimated_net_edge"] is not None)
reasons = Counter(x for r in records for x in r["reasons"] if r["decision"] == "NO_TRADE")
mapped = sum(r["mapping"].validated for r in records)
ages = sorted(age for r in records for age in r["fair_value"].source_ages.values())
quant = lambda v: str(v.quantize(Decimal(".000001")))
text = f"""# Initial research report — 2026-09-17

**Synthetic offline engineering output only. No live observations, fill simulation, calibration study or profitability evidence.**

Dataset: {len(paths)} fabricated replay scenarios, covering hypothetical NFL moneyline and half-point spread markets. Tests deliberately introduce corruption and outages; counts are regression coverage, not empirical failure rates. Identifiers are synthetic; snapshots/deltas follow the documented Kalshi fixed-point contract format. Fees are synthetic approved-series quadratic estimates with conservative balance rounding.

| Scenario | Outcome observations | Candidates | Final home observation reasons |
| --- | ---: | ---: | --- |
{chr(10).join(rows)}

- Markets discovered: one synthetic canonical event/market per fixture; **zero live markets discovered**.
- Successfully mapped: {mapped}/{len(records)} synthetic outcome observations validated; {len(records) - mapped} mapping failures, engineered contract/team review mismatches. These are repeated synthetic observations, not distinct mapped real markets.
- Source freshness: observed provider quote ages range {min(ages)}–{max(ages)} seconds by fixture construction. This is not measured feed latency.
- Provider timestamp quality: fixtures use known market last_update timestamps; missing/future timestamps and duplicate pairs have dedicated unit tests. True source-event timestamps remain unavailable.
- Book availability: {sum(r["book_state"] == "READY" for r in records)}/{len(records)} decision observations have synthetic synchronized READY state; remaining states intentionally lack usable books. No authenticated WS snapshot has been observed.
- Candidate discrepancies: {sum(r["decision"] == "TRADE_CANDIDATE" for r in records)} of {len(records)} outcome observations pass all synthetic gates. These cannot establish opportunity frequency.
- Raw edge distribution (where ask exists, including rejected observations): min {quant(min(edges))}, median {quant(edges[len(edges) // 2])}, max {quant(max(edges))} per $1 payout. Adjusted edge min {quant(min(net))}, max {quant(max(net))}; buffers are assumptions.
- Lead/lag example: sharp_moves_first intentionally raises external home probability before an opposing Kalshi bid decreases; home ask rises from .52 to .60 after five seconds. This is a programmed scenario, not an observed lead/lag finding.
- Liquidity: baseline fixture shows 10 payout contracts at best executable level. No queue position, fill probability or persistent live depth is known.

Major data-quality problems and integration blockers: no credentials or live continuity dataset; RSA-authenticated Kalshi WS continuity and production payloads need validation; period/overtime/tie resolution metadata needs review; provider timestamps may be polling artifacts; actual Pinnacle free-tier access is unknown; the provisional 10s provider polling interval may be too slow for lead/lag. Private reconciliation currently reads one page and explicitly reports incomplete.

Rejection reasons (non-exclusive): {dict(sorted(reasons.items()))}.

Current hypothesis: professional market information may identify persistent pregame dislocations, but this experiment only demonstrates deterministic offline processing. No statistical inference about the economic hypothesis is justified.

Decision: preserve these tests, then prioritize a short authenticated joint recorder validation and metadata/rules audit. Do not expand sources or infer ROI from engineered observations. Costs incurred: $0 paid API/data/cloud purchases; no expensive research-model run launched.

Reproduce with `.venv/bin/python research/first_cycle_report.py`; run a persisted single-scenario replay with `kalshi-research replay tests/fixtures/sharp_moves_first.json`. Decision history lives under ignored `data/`.
"""
Path("docs/INITIAL_RESEARCH_REPORT.md").write_text(text)
print(f"Wrote report: {len(paths)} scenarios, {len(records)} observations")
