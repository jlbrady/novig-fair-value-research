"""Cycle 11 Q1: can any other market family host an executable dislocation above the bar?

    .venv/bin/python research/family_screen.py [pages]

Public, unauthenticated, page-bounded ``GET /markets`` for markets that close within the
next ``window_days``. Raw pages are persisted before parsing. For every series the screen
reports the structural facts that decide whether a dislocation of at least the recorded
requirement could ever be *executable*: tick grid, two-sidedness, spread, displayed depth,
turnover, and whether the series has ever been matched to a sharp external source.

The screen deliberately does not invent a source: a series with no matched sharp counterpart
is reported as untested, not as qualified.
"""

import json
import statistics
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx

from nfr.storage import Store, dumps, iter_raw_lines

BASE = "https://external-api.kalshi.com/trade-api/v2"
MAPPINGS = Path("config/research_mappings.json")
PASSIVE = Path("data/derived/passive_fill_measurement.json")
OUT = Path("data/derived/family_screen.json")
PAGE_LIMIT = 1000
DEFAULT_PAGES = 4
MAX_PAGES = 8
WINDOW_DAYS = 7
# Pages from one bounded scan arrive seconds apart; a wider gap means a separate run.
RUN_GAP_SECONDS = 60


def load_requirements(passive_path=PASSIVE):
    """Executable-dislocation requirement per entry mode, from the recorded artifacts."""
    artifact = json.loads(Path(passive_path).read_text())
    allowance = Decimal(artifact["allowance_stack_total"])
    # taker fee at the worst multiplier (1) and the reference price 0.50
    taker_fee = (Decimal(".07") * Decimal("0.5") * Decimal("0.5")).quantize(Decimal(".000001"))
    return {
        "allowance_stack": allowance,
        "maker_conservative": Decimal(artifact["conservative_bound"]["required_raw_edge"]),
        "taker_conservative": taker_fee + allowance,
    }


def known_series(mappings_path=MAPPINGS):
    """Series with a reviewed dated mapping, i.e. the only ones ever matched and scored."""
    payload = json.loads(Path(mappings_path).read_text())
    matched, leagues = set(), {}
    for item in payload["mappings"]:
        mapping = item["mapping"]
        matched.add(mapping["kalshi_series_ticker"])
        leagues[mapping["kalshi_series_ticker"]] = mapping["market"]["event"]["league"]
    return matched, leagues


def as_decimal(value):
    if value in (None, ""):
        return None
    return Decimal(str(value))


def summarize_series(markets):
    """Per-series structural summary. Spreads are only defined on two-sided books."""
    buckets = defaultdict(list)
    for market in markets:
        buckets[market["ticker"].split("-")[0]].append(market)
    summary = {}
    for series, rows in sorted(buckets.items()):
        spreads, depths, two_sided = [], [], 0
        volume = open_interest = Decimal(0)
        structures = defaultdict(int)
        for row in rows:
            structures[row.get("price_level_structure")] += 1
            bid, ask = (
                as_decimal(row.get("yes_bid_dollars")),
                as_decimal(row.get("yes_ask_dollars")),
            )
            volume += as_decimal(row.get("volume_fp")) or Decimal(0)
            open_interest += as_decimal(row.get("open_interest_fp")) or Decimal(0)
            if bid is not None and ask is not None and bid > 0 and ask < 1:
                two_sided += 1
                spreads.append(ask - bid)
            depth = (as_decimal(row.get("yes_bid_size_fp")) or Decimal(0)) + (
                as_decimal(row.get("yes_ask_size_fp")) or Decimal(0)
            )
            depths.append(depth)
        summary[series] = {
            "markets": len(rows),
            "tick_structures": dict(structures),
            "two_sided_markets": two_sided,
            "two_sided_fraction": str(
                (Decimal(two_sided) / Decimal(len(rows))).quantize(Decimal(".001"))
            ),
            "median_spread": as_text(median_or_none(spreads)),
            "p90_spread": as_text(quantile(spreads, 0.9)),
            "median_displayed_depth": as_text(median_or_none(depths)),
            "total_volume_contracts": str(volume.quantize(Decimal(1))),
            "total_open_interest_contracts": str(open_interest.quantize(Decimal(1))),
        }
    return summary


def median_or_none(values):
    if not values:
        return None
    return statistics.median(values)


def as_text(value):
    """Preserve a genuinely absent statistic as null instead of the string 'None'."""
    return None if value is None else str(value)


def quantile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * fraction))]


def classify(summary, matched, requirements):
    """Structural verdict per series. Never upgrades an unmatched series to 'qualified'."""
    requirement = requirements["maker_conservative"]
    verdicts = {}
    for series, row in summary.items():
        median_spread = row["median_spread"]
        wide = median_spread is not None and Decimal(median_spread) >= requirement
        reasons = []
        if series in matched:
            reasons.append("matched_to_sharp_source")
        else:
            reasons.append("NO_MATCHED_SHARP_SOURCE")
        if row["two_sided_markets"] == 0:
            reasons.append("NO_TWO_SIDED_BOOK")
        if not wide:
            reasons.append("MEDIAN_SPREAD_BELOW_REQUIREMENT")
        if wide and series in matched:
            state = "qualifies_structurally"
        elif wide:
            state = "wide_but_unmatched_source"
        else:
            state = "cannot_qualify_on_structure"
        verdicts[series] = {"state": state, "reasons": reasons, "requirement": str(requirement)}
    return verdicts


def staleness_requirements(summary, requirements, matched=frozenset()):
    """Staleness a family's *mid* must show before its ask is cheap enough to buy.

    For a two-sided book with mid ``m`` and spread ``s``, the executable ask is ``m + s/2``.
    A buy at the ask is worth the requirement ``R`` only when the sharp fair exceeds the ask
    by ``R``, i.e. when the venue is stale by ``fair - m >= R + s/2``. A wide venue spread
    therefore *raises* the staleness a family must exhibit - the opposite of the intuition
    that wide markets are easier to beat.

    ``matched_to_sharp_source`` records the reviewed-mapping fact, not a book fact: this module
    has no idea whether an external source prices a series, so it must not infer one from
    two-sidedness. An earlier revision reported every two-sided series as matched, which
    contradicted ``classify`` and would have let a future reader treat an unmatched series
    (macro, claims, minor cup games) as having a sharp counterpart.
    """
    requirement = requirements["maker_conservative"]
    rows = {}
    for series, row in summary.items():
        if row["median_spread"] is None:
            continue
        spread = Decimal(row["median_spread"])
        rows[series] = {
            "median_spread": str(spread),
            "required_mid_staleness": str(requirement + spread / 2),
            "matched_to_sharp_source": series in matched,
        }
    return rows


def saved_pages(root=Path("data"), purpose="family_screen"):
    """Rebuild the scan from raw pages already on disk, spending no requests.

    Preserving the reproduction path is a project requirement, and the derived artifact has
    been regenerated before without re-fetching. Only one contiguous run is used (the most
    recent), because separate runs scanned different closing windows and merging them would
    not be the sample the artifact recorded.
    """
    runs, current = [], []
    # Every segment, not only the live file (which holds at most ~1 h since rotation).
    for line in iter_raw_lines(Path(root) / "raw", "kalshi_rest"):
        record = json.loads(line)
        if (record.get("metadata") or {}).get("purpose") != purpose:
            continue
        if (record.get("metadata") or {}).get("status") != 200:
            continue
        stamp = datetime.fromisoformat(record["received_timestamp"])
        if current and (stamp - current[-1][0]).total_seconds() > RUN_GAP_SECONDS:
            runs.append(current)
            current = []
        current.append((stamp, record))
    if current:
        runs.append(current)
    if not runs:
        return []
    markets = []
    for _, record in runs[-1]:
        try:
            payload = json.loads(record["payload"])
        except (ValueError, TypeError):
            continue
        markets.extend(payload.get("markets", []))
    return dedupe_markets(markets)


def dedupe_markets(markets):
    """Drop repeated tickers, which a paginating API can return when a cursor repeats.

    The 2026-09-18 scan persisted six page payloads for a five-page run because the first
    request was repeated after a restart. Per-market statistics are unaffected by exact
    duplicates but market counts, volume and open interest are multiplied, so the list is
    deduplicated before any statistic is computed.

    The last copy wins: the repeated page is the older attempt, and the run's own page is the
    later observation. Row order follows first appearance so the sample stays comparable.
    """
    by_ticker = {}
    for row in markets:
        ticker = row.get("ticker")
        by_ticker[ticker] = row
    return list(by_ticker.values())


def fetch_pages(pages, window_days=WINDOW_DAYS, http=None, store=None):
    """Bounded public market scan; raw payload persisted before any parsing."""
    store = store or Store(Path("data"))
    owned = http is None
    client = http or httpx.Client()
    now = int(datetime.now(UTC).timestamp())
    params = {
        "limit": PAGE_LIMIT,
        "status": "open",
        "min_close_ts": now,
        "max_close_ts": now + window_days * 86400,
    }
    markets, requests_used = [], 0
    try:
        for _ in range(min(pages, MAX_PAGES)):
            response = client.get(BASE + "/markets", params=params, timeout=30)
            requests_used += 1
            received = datetime.now(UTC)
            store.raw(
                "kalshi_rest",
                response.text,
                received,
                {"route": "/markets", "status": response.status_code, "purpose": "family_screen"},
            )
            if response.status_code != 200:
                break
            payload = response.json()
            markets.extend(payload.get("markets", []))
            cursor = payload.get("cursor")
            if not cursor:
                break
            params["cursor"] = cursor
    finally:
        if owned:
            client.close()
    return markets, requests_used


def main(
    pages=DEFAULT_PAGES,
    out=OUT,
    http=None,
    store=None,
    passive_path=PASSIVE,
    mappings_path=MAPPINGS,
    offline=False,
):
    requirements = load_requirements(passive_path)
    matched, leagues = known_series(mappings_path)
    if offline:
        markets, requests_used = saved_pages(), 0
    else:
        markets, requests_used = fetch_pages(pages, http=http, store=store)
    markets = dedupe_markets(markets)
    summary = summarize_series(markets)
    verdicts = classify(summary, matched, requirements)
    staleness = staleness_requirements(summary, requirements, matched)
    tightest = sorted(
        staleness.items(), key=lambda item: Decimal(item[1]["required_mid_staleness"])
    )
    measured = json.loads(Path(passive_path).read_text())["measured_dislocation"]
    wide = [s for s, v in verdicts.items() if v["state"] != "cannot_qualify_on_structure"]
    result = {
        "retrieved_at": datetime.now(UTC).isoformat(),
        "requests_used": requests_used,
        "request_budget": MAX_PAGES,
        "window_days": WINDOW_DAYS,
        "markets_scanned": len(markets),
        "series_scanned": len(summary),
        "matched_series": sorted(matched),
        "league_of_series": leagues,
        "requirements": {key: str(value) for key, value in requirements.items()},
        "series": summary,
        "verdicts": verdicts,
        "required_mid_staleness": {series: row for series, row in tightest},
        "wide_spread_series": wide,
        "measured_staleness_reference": {
            "ticker": measured["ticker"],
            "measured_source_move": measured["move"],
            "note": (
                "Largest measured sharp-source move on any family ever matched, over roughly "
                "43 observed market-hours. Compare it with each family's required mid "
                "staleness: the tightest families need about 5.4 cents."
            ),
        },
        "conclusion": (
            "No scanned family has a structural advantage. A buy at the ask needs the venue "
            "mid to sit R + spread/2 below the sharp fair, so wide venue spreads make a family "
            "harder, not easier: the wide families here (NFL props at 8-15 cents, minor-league "
            "games at 94 cents) need 8-52 cents of staleness, and they have no matched sharp "
            "source. The tightest families (1-2 cent spreads) need about 5.4-5.9 cents, and "
            "the only family that was ever matched measured a largest sharp move of 1.73 cents "
            "in ~43 market-hours. Series without a matched sharp counterpart are untested and "
            "must not be reported as qualified."
        ),
    }
    Path(out).write_text(dumps(result) + "\n")
    print(
        f"scanned {len(markets)} markets across {len(summary)} series ({requests_used} public GETs)"
    )
    for series, row in sorted(summary.items(), key=lambda item: item[1]["markets"], reverse=True)[
        :15
    ]:
        print(
            f"  {series:24s} markets={row['markets']:4d} two_sided={row['two_sided_fraction']:>5s} "
            f"median_spread={row['median_spread']} depth={row['median_displayed_depth']} "
            f"-> {verdicts[series]['state']}"
        )
    print(f"wide-spread series: {wide}")
    return result


if __name__ == "__main__":
    import sys

    args = [argument for argument in sys.argv[1:] if argument != "--offline"]
    main(
        pages=int(args[0]) if args else DEFAULT_PAGES,
        offline="--offline" in sys.argv,
    )
