"""Export the canonical integration examples from the real API over the seeded dataset.

    .venv/bin/python scripts/export_examples.py           # write api/examples/*.json
    .venv/bin/python scripts/export_examples.py --check   # fail if they drift

The examples are generated from the live FastAPI app and the deterministic synthetic seed,
so they cannot drift from the implementation the way a hand-written fixture would. They are
the fixture set the SillySportsDash adapter can develop and test against without running
Python.
"""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

OUT_DIR = ROOT / "api" / "examples"


def response_set() -> dict[str, object]:
    with tempfile.TemporaryDirectory() as tmp:
        database_url = f"sqlite:///{Path(tmp) / 'examples.db'}"
        os.environ["DATABASE_URL"] = database_url
        # Health reads runner files under the data dir; an empty one keeps the example
        # independent of whatever runner state the exporting machine has.
        os.environ["DATA_DIR"] = str(Path(tmp) / "data")
        os.environ.setdefault("API_ALLOWED_ORIGINS", "http://localhost:3000")

        from fastapi.testclient import TestClient

        from nfr.api.app import create_app
        from scripts import seed_demo_data

        seed_demo_data.main(["--database-url", database_url, "--reset"])
        client = TestClient(create_app())

        opportunities = client.get(
            "/api/v1/opportunities", params={"environment": "all", "limit": 50}
        ).json()
        all_observations = client.get(
            "/api/v1/observations", params={"environment": "all", "limit": 50}
        ).json()
        detail_target = next(
            item
            for item in opportunities["items"]
            if item["best_probability_edge"] is not None and item["status"] == "active"
        )
        detail = client.get(
            f"/api/v1/opportunities/{detail_target['opportunity_id']}",
            params={"observation_limit": 50},
        ).json()
        observation_target = next(
            item
            for item in opportunities["items"]
            if item["status"] == "active" and item["observation_count"] > 1
        )
        opportunity_observations = client.get(
            f"/api/v1/opportunities/{observation_target['opportunity_id']}/observations",
            params={"limit": 50},
        ).json()
        market_id = detail_target["market"]["market_id"]
        observations = client.get(
            f"/api/v1/markets/{market_id}/observations", params={"limit": 50}
        ).json()
        trades = client.get("/api/v1/trades", params={"environment": "all", "limit": 50}).json()
        summary = client.get("/api/v1/performance/summary", params={"environment": "all"}).json()
        series = client.get("/api/v1/performance/series", params={"environment": "all"}).json()
        # Health freshness depends on the wall clock; pin it one minute after the seed's
        # newest ingest so the committed example is deterministic.
        from datetime import datetime, timedelta

        from nfr.api import routes

        newest = max(client.get("/api/v1/health").json()["last_ingest_at"].values())
        pinned = datetime.fromisoformat(newest) + timedelta(minutes=1)
        original_clock = routes.health_clock
        routes.health_clock = lambda: pinned
        try:
            health = client.get("/api/v1/health").json()
        finally:
            routes.health_clock = original_clock
        return {
            "health.json": health,
            "opportunities.json": opportunities,
            "observations.json": all_observations,
            "opportunity_detail.json": detail,
            "opportunity_observations.json": opportunity_observations,
            "market_observations.json": observations,
            "trades.json": trades,
            "trade_detail.json": client.get(
                f"/api/v1/trades/{trades['items'][0]['demo_trade_id']}"
            ).json(),
            "performance_summary.json": summary,
            "performance_series.json": series,
        }


def render(payload: object) -> str:
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    payloads = response_set()
    drift = []
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, payload in payloads.items():
        text = render(payload)
        path = OUT_DIR / name
        if args.check:
            if not path.exists() or path.read_text() != text:
                drift.append(name)
            continue
        path.write_text(text)
    if args.check:
        if drift:
            print(f"stale examples: {', '.join(sorted(drift))}; regenerate")
            return 1
        print(f"{len(payloads)} examples match the live API")
        return 0
    print(f"wrote {len(payloads)} examples to {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
