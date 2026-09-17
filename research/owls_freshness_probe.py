"""Three NFL snapshots ten seconds apart; price-change age versus feed freshness."""

import asyncio
import json
from datetime import UTC, datetime

from nfr.config import Settings, load_config
from nfr.owls import OwlsInsight
from nfr.storage import Store, dumps


def compare(previous, current):
    common = previous.keys() & current.keys()
    return {
        "common_quotes": len(common),
        "price_or_line_changes": sum(previous[k][0] != current[k][0] for k in common),
        "timestamp_changes": sum(previous[k][1] != current[k][1] for k in common),
        "price_changes_without_timestamp_change": sum(
            previous[k][0] != current[k][0] and previous[k][1] == current[k][1] for k in common
        ),
        "added_quotes": len(current.keys() - previous.keys()),
        "removed_quotes": len(previous.keys() - current.keys()),
    }


async def probe():
    settings = Settings()
    providers, _, _ = load_config()
    store = Store(settings.data_dir)
    snapshots, transitions = [], []
    previous = None
    for index in range(3):
        if index:
            await asyncio.sleep(10)
        try:
            quotes = await OwlsInsight(
                settings.owls_insight_api_key.get_secret_value(), providers, store
            ).record_once()
        except RuntimeError:
            snapshots.append({"request": index + 1, "status": "FAILED"})
            break  # No retries or further requests after a source failure.
        raw = json.loads(
            (settings.data_dir / "raw/owls_insight.jsonl").read_text().splitlines()[-1]
        )
        payload = json.loads(raw["payload"])
        meta = payload.get("meta", {})
        ages = [
            (q.received_timestamp - q.source_timestamp).total_seconds()
            for q in quotes
            if q.source_timestamp
        ]
        snapshots.append(
            {
                "request": index + 1,
                "received_at": raw["received_timestamp"],
                "status": raw["metadata"]["status"],
                "quotes": len(quotes),
                "provider_timestamp": meta.get("timestamp"),
                "freshness": meta.get("freshness"),
                "feed": meta.get("feed"),
                "event_observations": [
                    {k: e.get(k) for k in ("id", "lastUpdate", "seenAt", "isLive", "freshness")}
                    for e in payload.get("data", [])
                ],
                "quote_timestamp_age_seconds": {
                    "min": min(ages) if ages else None,
                    "max": max(ages) if ages else None,
                },
            }
        )
        current = {
            (q.provider_event_id, q.side): (
                (str(q.market.strike), str(q.odds_decimal)),
                q.source_timestamp,
            )
            for q in quotes
        }
        if previous is not None:
            transitions.append(compare(previous, current))
        previous = current
    result = {
        "completed_at": datetime.now(UTC),
        "request_budget": 3,
        "interval_seconds": 10,
        "snapshots": snapshots,
        "transitions": transitions,
    }
    store.append("derived/owls_freshness_probe", result)
    (settings.data_dir / "derived/latest_owls_freshness_probe.json").write_text(
        dumps(result) + "\n"
    )
    print(dumps(result))


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(probe(), timeout=60))
