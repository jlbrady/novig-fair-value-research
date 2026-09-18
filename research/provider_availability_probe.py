"""Measure when the provider drops an event from its pregame board.

Read-only Owls polls; no Kalshi traffic. Writes raw payloads for provenance and a
derived presence timeline. Bounded by duration/interval.

Usage: python research/provider_availability_probe.py <sport> <league> <seconds> <interval>
"""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import httpx

from nfr.storage import Store, dumps

BASE = "https://api.owlsinsight.com/api/v1"


def api_key():
    for line in Path(".env").read_text().splitlines():
        if line.startswith("OWLS_INSIGHT_API_KEY"):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def event_identity(event):
    return {
        "id": str(event.get("id") or event.get("eventId") or event.get("event_id") or ""),
        "home": event.get("home_team") or (event.get("home") or {}).get("team") or "",
        "away": event.get("away_team") or (event.get("away") or {}).get("team") or "",
        "start": event.get("commence_time") or event.get("startTime") or event.get("commenceTime"),
        "status": event.get("status"),
    }


async def probe(sport, league, seconds, interval, store):
    deadline = asyncio.get_running_loop().time() + seconds
    timeline, seen = [], {}
    async with httpx.AsyncClient(timeout=20) as http:
        while asyncio.get_running_loop().time() < deadline:
            received = datetime.now(UTC)
            response = await http.get(
                f"{BASE}/{sport}/realtime",
                params={"league": league},
                headers={"Authorization": f"Bearer {api_key()}"},
            )
            response.raise_for_status()
            payload = response.json()
            store.raw(
                "owls_insight",
                response.text,
                received,
                {"league": league, "route": "availability_probe"},
            )
            events = [event_identity(event) for event in (payload.get("data") or [])]
            present = {event["id"] for event in events if event["id"]}
            for event in events:
                seen.setdefault(event["id"], event)
            for event in seen.values():
                event["present"] = event["id"] in present
            timeline.append(
                {
                    "received_at": received.isoformat(),
                    "event_count": len(events),
                    "present_ids": sorted(present),
                }
            )
            await asyncio.sleep(interval)
    return {
        "sport": sport,
        "league": league,
        "polls": len(timeline),
        "interval_seconds": interval,
        "events_seen": seen,
        "timeline": timeline,
    }


def summarize(result):
    rows = []
    for event in result["events_seen"].values():
        presence = [
            (poll["received_at"], event["id"] in poll["present_ids"]) for poll in result["timeline"]
        ]
        first_present = next((stamp for stamp, present in presence if present), None)
        last_present = next((stamp for stamp, present in reversed(presence) if present), None)
        rows.append(
            {
                "id": event["id"],
                "home": event["home"],
                "away": event["away"],
                "start": event["start"],
                "first_present": first_present,
                "last_present": last_present,
                "polls_present": sum(present for _, present in presence),
            }
        )
    rows.sort(key=lambda row: (row["start"] or "", row["id"]))
    return rows


async def main(sport, league, seconds, interval):
    store = Store(Path("data"))
    result = await probe(sport, league, seconds, interval, store)
    result["events"] = summarize(result)
    result.pop("events_seen")
    Path("data/derived/provider_availability_probe.json").write_text(dumps(result) + "\n")
    print(dumps({k: v for k, v in result.items() if k != "timeline"}))


if __name__ == "__main__":
    import sys

    asyncio.run(
        main(
            sys.argv[1] if len(sys.argv) > 1 else "mlb",
            sys.argv[2] if len(sys.argv) > 2 else "MLB",
            int(sys.argv[3]) if len(sys.argv) > 3 else 1800,
            int(sys.argv[4]) if len(sys.argv) > 4 else 60,
        )
    )
