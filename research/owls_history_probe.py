"""Bounded probe: is Pinnacle line history available for our observed events?

Read-only, request-capped. Writes data/derived/owls_history_probe.json.
Never prints or stores the API key.
"""

import json
from pathlib import Path

import httpx

from nfr.storage import dumps

URL = "https://api.owlsinsight.com/api/odds/history"
MAX_REQUESTS = 8


def api_key():
    for line in Path(".env").read_text().splitlines():
        if line.startswith("OWLS_INSIGHT_API_KEY"):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def probe(client, key, event_id, market, side="home", hours=48):
    response = client.get(
        URL,
        params={
            "eventId": event_id,
            "book": "pinnacle",
            "market": market,
            "side": side,
            "hours": hours,
        },
        headers={"Authorization": f"Bearer {key}"},
        timeout=30,
    )
    payload = response.json()
    if not payload.get("success"):
        return {"status": response.status_code, "error": payload.get("error")}
    data = payload["data"]
    return {
        "status": response.status_code,
        "history_points": len(data.get("history") or []),
        "opening_line": data.get("openingLine"),
        "data_points": data.get("dataPoints"),
        "time_range": data.get("timeRange"),
    }


def main():
    quotes = [
        json.loads(line) for line in Path("data/normalized/quotes.jsonl").read_text().splitlines()
    ]
    targets, seen = [], set()
    for quote in quotes:
        if quote["provider"] != "owls_insight":
            continue
        event = quote["market"]["event"]
        key = (event["league"], event["home_team"], quote["provider_event_id"])
        if key in seen or event["league"] not in {"NFL", "MLB"}:
            continue
        seen.add(key)
        targets.append(key)
        if len(targets) == 3:
            break
    result = {"request_cap": MAX_REQUESTS, "probes": []}
    key = api_key()
    with httpx.Client() as client:
        for league, home, event_id in targets:
            for market in ("spreads" if league == "NFL" else "h2h", "h2h"):
                if len(result["probes"]) >= MAX_REQUESTS:
                    break
                result["probes"].append(
                    {
                        "league": league,
                        "home_team": home,
                        "event_id": event_id,
                        "market": market,
                    }
                    | probe(client, key, event_id, market)
                )
    result["requests_used"] = len(result["probes"])
    Path("data/derived/owls_history_probe.json").write_text(dumps(result) + "\n")
    print(dumps(result))


if __name__ == "__main__":
    main()
