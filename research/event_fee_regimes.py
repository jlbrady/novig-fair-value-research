"""Effective Kalshi fee regime per matched event, pregame and after scheduled start.

    .venv/bin/python research/event_fee_regimes.py

Why this exists: the project's recorded fee artifact used the *series* multiplier
(0.5 for MLB). Public reads on 2026-09-18 showed two matched MLB events carrying an
event-level ``fee_multiplier_override`` of 1 while a third carried a scheduled change
whose ``scheduled_ts`` equals its kickoff time. The series discount therefore does not
apply after a game starts, and the pipeline must resolve the event override rather than
assume the series value.

Bounded public reads: one ``GET /series/{ticker}`` per distinct series plus one
``GET /events/{ticker}`` and one ``GET /events/fee_changes`` per matched mapping.
No private reads, no orders.
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from nfr.domain import utc
from nfr.fees import resolve_fee_regime
from nfr.storage import Store, dumps

BASE = "https://external-api.kalshi.com/trade-api/v2"
MAPPINGS = Path("config/research_mappings.json")
OUT = Path("data/derived/event_fee_regimes.json")
REQUEST_BUDGET = 24


def load_mappings():
    payload = json.loads(MAPPINGS.read_text())
    return [item.get("mapping", item) for item in payload["mappings"]]


def main():
    store = Store(Path("data"))
    requests_used = 0

    def get(route, params=None):
        nonlocal requests_used
        if requests_used >= REQUEST_BUDGET:
            raise RuntimeError("request budget exhausted")
        response = http.get(BASE + route, params=params, timeout=20)
        requests_used += 1
        store.raw(
            "kalshi_rest",
            response.text,
            datetime.now(UTC),
            {"route": route, "status": response.status_code, "purpose": "event_fee_regime"},
        )
        response.raise_for_status()
        return response.json()

    series_cache, results = {}, {}
    with httpx.Client(timeout=20) as http:
        for mapping in load_mappings():
            ticker = mapping["kalshi_market_ticker"]
            event_ticker = mapping["kalshi_event_ticker"]
            series_ticker = mapping["kalshi_series_ticker"]
            if series_ticker not in series_cache:
                series_cache[series_ticker] = get("/series/" + series_ticker)["series"]
            series = series_cache[series_ticker]
            event = get("/events/" + event_ticker)["event"]
            history = get("/events/fee_changes", {"event_ticker": event_ticker, "limit": 100})
            changes = history["event_fee_changes"]
            start = utc(mapping["market"]["event"]["scheduled_start"])
            now = datetime.now(UTC)
            regimes = {}
            for label, at in (
                ("pregame", start - timedelta(seconds=1)),
                ("at_start", start),
                ("after_start", start + timedelta(seconds=1)),
                ("now", now),
            ):
                fee_type, multiplier = resolve_fee_regime(series, event, changes, at)
                regimes[label] = {
                    "at": at.isoformat(),
                    "fee_type": fee_type,
                    "fee_multiplier": str(multiplier),
                }
            results[ticker] = {
                "event_ticker": event_ticker,
                "series_ticker": series_ticker,
                "scheduled_start": mapping["market"]["event"]["scheduled_start"],
                "status": event.get("status"),
                "series": {
                    "fee_type": series["fee_type"],
                    "fee_multiplier": series["fee_multiplier"],
                },
                "event_override": {
                    "fee_type_override": event.get("fee_type_override"),
                    "fee_multiplier_override": event.get("fee_multiplier_override"),
                    "last_updated_ts": event.get("last_updated_ts"),
                },
                "scheduled_changes": [
                    {
                        "scheduled_ts": change.get("scheduled_ts"),
                        "fee_type_override": change.get("fee_type_override"),
                        "fee_multiplier_override": change.get("fee_multiplier_override"),
                    }
                    for change in changes
                ],
                "regimes": regimes,
                "override_effective_at_start": any(
                    change.get("scheduled_ts") == mapping["market"]["event"]["scheduled_start"]
                    and change.get("fee_multiplier_override") is not None
                    for change in changes
                ),
            }
    artifact = {
        "retrieved_at": datetime.now(UTC).isoformat(),
        "request_budget": REQUEST_BUDGET,
        "requests_used": requests_used,
        "markets": results,
        "interpretation": (
            "event overrides the parent series for any observation after scheduled start; "
            "a pregame capture may use the series multiplier, but must not carry it past "
            "the start boundary"
        ),
    }
    OUT.write_text(dumps(artifact) + "\n")
    for ticker, entry in results.items():
        print(
            ticker,
            "series",
            entry["series"]["fee_multiplier"],
            "event_override",
            entry["event_override"]["fee_multiplier_override"],
            "pregame",
            entry["regimes"]["pregame"]["fee_multiplier"],
            "after_start",
            entry["regimes"]["after_start"]["fee_multiplier"],
            "scheduled_at_start",
            entry["override_effective_at_start"],
        )
    print(dumps({"requests_used": requests_used}))


if __name__ == "__main__":
    main()
