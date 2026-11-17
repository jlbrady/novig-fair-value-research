"""Exact-strike reference coverage from saved provider payloads. Zero API requests.

    .venv/bin/python research/alt_line_coverage.py

Replays every saved Owls payload through the production normalizer and reports, for each
mapped strike, whether the exact reference was observable from Pinnacle's main line, only
from its alternate lines, or not at all, plus the de-vigged fair-value series and its
largest step. This exists because discarding alternate lines made a named strike
unobservable exactly when the sharp main line migrated off it.
"""

import json
from datetime import UTC, datetime
from decimal import Decimal
from itertools import pairwise
from pathlib import Path

from nfr.config import Risk
from nfr.domain import Market
from nfr.fair_value import estimate
from nfr.providers import normalize
from nfr.sports import profile
from nfr.storage import dumps, iter_raw_lines

RAW = Path("data/raw/owls_insight.jsonl")
MAPPINGS = Path("config/research_mappings.json")
OUT = Path("data/derived/alt_line_coverage.json")


def load_mappings():
    return [item.get("mapping", item) for item in json.loads(MAPPINGS.read_text())["mappings"]]


def fair_probability(pair, side):
    """Proportional de-vig of a two-sided pair, independent of the freshness policy."""
    implied = {q.side: Decimal(1) / q.odds_decimal for q in pair}
    return implied[side] / sum(implied.values())


def series_for(records, market):
    """De-vigged exact-strike observations recovered from the saved payloads."""
    config = profile(market.event.league)
    series = []
    for record in records:
        if (record.get("metadata") or {}).get("league") != config.owls_league:
            continue
        payload = json.loads(record["payload"])
        received = datetime.fromisoformat(record["received_timestamp"])
        quotes, _ = normalize(
            payload.get("data", []),
            received,
            received,
            record["id"],
            config,
            provider="owls_insight",
            odds_format="american",
            metadata=payload.get("meta") or {},
        )
        pair = [q for q in quotes if q.market == market]
        if len(pair) != 2 or len({q.side for q in pair}) != 2:
            continue
        side = pair[0].side
        series.append(
            {
                "received_at": received.isoformat(),
                "market_last_update": pair[0].source_timestamp.isoformat()
                if pair[0].source_timestamp
                else None,
                "event_refreshed_at": pair[0].observed_refresh_timestamp.isoformat()
                if pair[0].observed_refresh_timestamp
                else None,
                "line_source": pair[0].provider_metadata.get("line_source"),
                "main_line": pair[0].provider_metadata.get("main_line"),
                "main_line_supported": pair[0].provider_metadata.get("main_line_supported"),
                "raw_odds": {q.side: str(q.raw_odds) for q in pair},
                "fair_probability": str(fair_probability(pair, side)),
                "freshness_valid": estimate(pair, side, received, Risk()).valid,
            }
        )
    series.sort(key=lambda item: item["received_at"])
    return series


def summarise(series):
    moves = [
        {
            "from": previous["received_at"],
            "to": current["received_at"],
            "delta": str(
                Decimal(current["fair_probability"]) - Decimal(previous["fair_probability"])
            ),
        }
        for previous, current in pairwise(series)
    ]
    for move in moves:
        move["abs_delta"] = str(abs(Decimal(move["delta"])))
    return {
        "snapshots": len(series),
        "snapshots_via_main_line": sum(1 for s in series if s["line_source"] == "main"),
        "snapshots_via_alternate_only": sum(1 for s in series if s["line_source"] == "alternate"),
        "snapshots_failing_freshness_policy": sum(1 for s in series if not s["freshness_valid"]),
        "largest_observed_move": max(moves, key=lambda m: Decimal(m["abs_delta"]), default=None),
        "moves_of_at_least_one_tick": sum(
            1 for m in moves if Decimal(m["abs_delta"]) >= Decimal("0.01")
        ),
        "moves_sub_tick": sum(1 for m in moves if Decimal(m["abs_delta"]) < Decimal("0.01")),
    }


def main():
    records = [
        json.loads(line) for line in iter_raw_lines(RAW.parent, "owls_insight") if line.strip()
    ]
    report = {"generated_at": datetime.now(UTC).isoformat(), "raw_records": len(records)}
    strikes = {}
    for mapping in load_mappings():
        market = Market.model_validate(mapping["market"])
        if market.market_type not in {"SPREAD", "TOTAL"}:
            continue
        series = series_for(records, market)
        strikes[mapping["kalshi_market_ticker"]] = {
            "event": f"{market.event.away_team} @ {market.event.home_team}",
            "scheduled_start": market.event.scheduled_start.isoformat(),
            "strike": str(market.strike),
            "series": series,
            "summary": summarise(series),
        }
    report["mapped_strikes"] = strikes
    report["totals"] = {
        "snapshots": sum(v["summary"]["snapshots"] for v in strikes.values()),
        "snapshots_via_alternate_only": sum(
            v["summary"]["snapshots_via_alternate_only"] for v in strikes.values()
        ),
        "moves_of_at_least_one_tick": sum(
            v["summary"]["moves_of_at_least_one_tick"] for v in strikes.values()
        ),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(dumps(report) + "\n")
    print(dumps(report["totals"]))
    for ticker, entry in strikes.items():
        summary = entry["summary"]
        print(
            f"{ticker} strike={entry['strike']} snapshots={summary['snapshots']} "
            f"main={summary['snapshots_via_main_line']} "
            f"alternate_only={summary['snapshots_via_alternate_only']} "
            f">=1tick={summary['moves_of_at_least_one_tick']} "
            f"stale={summary['snapshots_failing_freshness_policy']}"
        )
        move = summary["largest_observed_move"]
        if move:
            print(f"    largest move {move['delta']} between {move['from']} and {move['to']}")


if __name__ == "__main__":
    main()
