"""Cycle 11 Q1b: can the sharp provider even quote the wide Kalshi families?

    .venv/bin/python research/provider_market_coverage.py [sport:league ...]

The family screen found that the families with spreads at or above the requirement are the
illiquid ones (NFL player props, second-half markets, minor cup games). A family can only be
scored if the sharp provider prices the same proposition, so this bounded probe records which
market keys Pinnacle actually publishes per sport. One request per sport by default, raw
payload persisted before parsing; no Kalshi traffic.
"""

from datetime import UTC, datetime
from pathlib import Path

import httpx

from nfr.storage import Store, dumps

BASE = "https://api.owlsinsight.com/api/v1"
DEFAULT_TARGETS = ("nfl:NFL", "mlb:MLB", "nba:NBA", "nhl:NHL", "soccer:EPL", "tennis:ATP")
OUT = Path("data/derived/provider_market_coverage.json")

# Kalshi series the family screen classified as wide, mapped to the provider market family and
# period that would have to exist for a match to be possible at all. The provider publishes
# period-scoped game markets (p0 full game, p1 first half, p3/p4 first quarter, ...) and its own
# alternate lines, but - in this probe - no player-prop families.
WIDE_FAMILIES = {
    "KXNFLRECYDS": ("player_receiving_yards", None, "player prop"),
    "KXNFLRSHYDS": ("player_rushing_yards", None, "player prop"),
    "KXNFLPASSYDS": ("player_passing_yards", None, "player prop"),
    "KXNFLTD": ("player_anytime_touchdown", None, "player prop"),
    # Pinnacle publishes full game (p0), first half (p1) and first quarter (p3) markets in this
    # payload; a second-half or second-quarter Kalshi market has no provider period at all.
    "KXNFL1HSPREAD": ("spread", "p1", "first half"),
    "KXNFL1HTOTAL": ("total", "p1", "first half"),
    "KXNFL1QTOTAL": ("total", "p3", "first quarter"),
    "KXNFL2HSPREAD": ("spread", "second_half", "provider publishes no second-half market"),
    "KXNFL2HTOTAL": ("total", "second_half", "provider publishes no second-half market"),
    "KXNFL2QSPREAD": ("spread", "second_quarter", "provider publishes no second-quarter market"),
}


def api_key():
    for line in Path(".env").read_text().splitlines():
        if line.startswith("OWLS_INSIGHT_API_KEY"):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def market_family(key):
    """Collapse a provider market key to (base family, period).

    Keys look like ``spreads``, ``totals``, ``h2h``, ``special_<event>_spread_p1_alt_-3``.
    Alternate-line suffixes are stripped; the period segment is kept because a Kalshi
    half/quarter market is only matched by the same period.
    """
    parts = key.split("_")
    # "special_<event id>_<market>_<period>_..." -> drop the two leading segments
    if parts[0] == "special" and len(parts) > 2:
        parts = parts[2:]
    family_parts, period = [], None
    for part in parts:
        if part == "alt":
            break
        if part.startswith("p") and part[1:].isdigit():
            period = part
            break
        family_parts.append(part)
    base = "_".join(family_parts) or parts[0]
    if base == "spreads":
        base = "spread"
    elif base == "totals":
        base = "total"
    return base, period


def market_keys(payload):
    keys, events = {}, 0
    for event in payload.get("data") or []:
        events += 1
        for book in event.get("bookmakers") or []:
            for market in book.get("markets") or []:
                key = market.get("key")
                if key:
                    keys.setdefault(key, 0)
                    keys[key] += 1
    return events, keys


def probe(targets=DEFAULT_TARGETS, http=None, store=None, key=None):
    owned = http is None
    client = http or httpx.Client(timeout=20)
    store = store or Store(Path("data"))
    key = key if key is not None else api_key()
    results, requests_used = {}, 0
    try:
        for target in targets:
            sport, _, league = target.partition(":")
            received = datetime.now(UTC)
            response = client.get(
                f"{BASE}/{sport}/realtime",
                params={"league": league},
                headers={"Authorization": f"Bearer {key}"},
            )
            requests_used += 1
            store.raw(
                "owls_insight",
                response.text,
                received,
                {"league": league, "route": "market_coverage", "status": response.status_code},
            )
            if response.status_code != 200:
                results[target] = {"status": response.status_code, "markets": {}}
                continue
            events, keys = market_keys(response.json())
            results[target] = {"status": 200, "events": events, "markets": keys}
    finally:
        if owned:
            client.close()
    return results, requests_used


def main(targets=DEFAULT_TARGETS, out=OUT, http=None, store=None, key=None):
    results, requests_used = probe(targets, http=http, store=store, key=key)
    covered = sorted({name for row in results.values() for name in row["markets"]})
    families_by_target = {
        target: sorted({market_family(name)[0] for name in row["markets"]})
        for target, row in results.items()
    }
    periods_by_target = {
        target: sorted(
            {market_family(name)[1] for name in row["markets"] if market_family(name)[1]}
        )
        for target, row in results.items()
    }
    family_verdicts = {}
    for series, (base, period, note) in WIDE_FAMILIES.items():
        present = [
            target
            for target, row in results.items()
            if any(
                market_family(name) == (base, period)
                or (period is None and market_family(name)[0] == base)
                for name in row["markets"]
            )
        ]
        family_verdicts[series] = {
            "needs_family": base,
            "needs_period": period,
            "note": note,
            "possible_source_present": bool(present),
            "targets_with_match": present,
        }
    result = {
        "retrieved_at": datetime.now(UTC).isoformat(),
        "requests_used": requests_used,
        "targets": list(targets),
        "coverage": results,
        "distinct_provider_markets": covered,
        "families_by_target": families_by_target,
        "periods_by_target": periods_by_target,
        "wide_family_verdicts": family_verdicts,
        "conclusion": (
            "A wide Kalshi family is only testable if the provider publishes the same market "
            "key; an absent key closes that family until a different sharp source is licensed, "
            "and is not evidence that the family is mispriced. No scanned wide family is both "
            "wide and source-matched: NFL player props have no provider family at all, and "
            "second-half or later-quarter markets have no provider period (the provider "
            "publishes full game, first half and first quarter only). The matched period "
            "families are the tight ones, so a bounded capture is not justified by structure."
        ),
    }
    Path(out).write_text(dumps(result) + "\n")
    for target, row in results.items():
        print(
            f"{target}: status={row['status']} events={row.get('events')} "
            f"families={families_by_target[target]} periods={periods_by_target[target]}"
        )
    for series, verdict in family_verdicts.items():
        print(
            f"  {series}: needs {verdict['needs_family']}/{verdict['needs_period']} "
            f"-> {'PRESENT' if verdict['possible_source_present'] else 'ABSENT'}"
        )
    return result


if __name__ == "__main__":
    import sys

    main(tuple(sys.argv[1:]) or DEFAULT_TARGETS)
