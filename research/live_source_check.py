"""Bounded, read-only health check for every provider used by the research pipeline.

    .venv/bin/python research/live_source_check.py
    .venv/bin/python research/live_source_check.py --include-ev --include-props

The default run spends six Owls requests and four Kalshi REST requests, plus one Kalshi
WebSocket connection. Optional EV and prop checks add three Owls requests. No credential,
account identifier, or order payload is printed or written to the result artifact.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import websockets

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from nfr.config import Settings
from nfr.kalshi import KalshiClient
from nfr.storage import Store, dumps
from research.provider_market_coverage import DEFAULT_TARGETS, market_family
from research.provider_market_coverage import probe as probe_owls

EV_BASE = "https://api.owlsinsight.com/api/v1"
DEFAULT_OUTPUT = Path("data/derived/live_source_check.json")


def credential_status(settings: Settings) -> dict[str, str]:
    """Describe credentials without exposing any value."""
    key_path = settings.kalshi_private_key_path
    return {
        "owls_insight_api_key": (
            "configured" if settings.owls_insight_api_key.get_secret_value() else "missing"
        ),
        "kalshi_api_key_id": (
            "configured" if settings.kalshi_api_key_id.get_secret_value() else "missing"
        ),
        "kalshi_private_key_file": (
            "readable" if key_path is not None and key_path.is_file() else "missing"
        ),
        "odds_api_key": (
            "configured" if settings.odds_api_key.get_secret_value() else "not_configured"
        ),
    }


def summarize_ev(payload: dict) -> dict:
    events = payload.get("data") or []
    opportunities = [
        opportunity for event in events for opportunity in (event.get("opportunities") or [])
    ]
    return {
        "success": payload.get("success") is True,
        "events": len(events),
        "opportunities": len(opportunities),
        "venue_opportunities": sum(o.get("kind") == "venue" for o in opportunities),
        "tradeable": sum(o.get("tradeable") is True for o in opportunities),
        "freshness": (payload.get("meta") or {}).get("freshness"),
    }


def summarize_props(payload: dict) -> dict:
    rows = payload.get("data") or []
    meta = payload.get("meta") or {}
    return {
        "success": payload.get("success") is True,
        "rows": len(rows),
        "opportunities": sum(len(row.get("opportunities") or []) for row in rows),
        "coverage": meta.get("coverage"),
        "truncated": meta.get("truncated"),
    }


async def _websocket_check(client: KalshiClient, ticker: str, timeout_seconds: float) -> dict:
    headers = client.auth().headers("GET", "/trade-api/ws/v2")
    frames: list[str] = []
    started = time.monotonic()
    async with websockets.connect(
        client.settings.kalshi_ws_url,
        additional_headers=headers,
        open_timeout=timeout_seconds,
        ping_interval=15,
        ping_timeout=15,
    ) as websocket:
        await websocket.send(
            json.dumps(
                {
                    "id": 1,
                    "cmd": "subscribe",
                    "params": {
                        "channels": ["orderbook_delta"],
                        "market_tickers": [ticker],
                    },
                }
            )
        )
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            raw = await asyncio.wait_for(
                websocket.recv(), timeout=max(0.1, deadline - time.monotonic())
            )
            frame = json.loads(raw)
            kind = frame.get("type") or ("ack" if frame.get("id") else "unknown")
            frames.append(kind)
            if kind == "error":
                return {"ok": False, "frames": frames, "error": "subscription_error"}
            if kind == "orderbook_snapshot":
                return {
                    "ok": True,
                    "frames": frames,
                    "latency_ms": round((time.monotonic() - started) * 1000),
                }
    return {"ok": False, "frames": frames, "error": "snapshot_timeout"}


async def check_kalshi(settings: Settings, ws_timeout: float) -> dict:
    result: dict[str, dict] = {}
    async with httpx.AsyncClient(timeout=15) as http:
        client = KalshiClient(http, settings, Store(settings.data_dir))
        ticker = None
        try:
            markets = await client.markets(status="open", limit=1)
            rows = markets.get("markets") or []
            ticker = rows[0]["ticker"] if rows else None
            result["public_markets"] = {
                "ok": bool(ticker),
                "markets_on_page": len(rows),
                "cursor_present": bool(markets.get("cursor")),
            }
        except Exception as exc:  # noqa: BLE001 - provider errors are reported by type only
            result["public_markets"] = {"ok": False, "error": type(exc).__name__}

        if ticker:
            try:
                detail = await client.market(ticker)
                result["public_market_detail"] = {
                    "ok": bool((detail.get("market") or {}).get("status")),
                    "status": (detail.get("market") or {}).get("status"),
                }
            except Exception as exc:  # noqa: BLE001
                result["public_market_detail"] = {"ok": False, "error": type(exc).__name__}
            try:
                trades = await client.get("/markets/trades", {"ticker": ticker, "limit": 1})
                result["public_trades"] = {
                    "ok": True,
                    "prints_on_page": len(trades.get("trades") or []),
                    "cursor_present": "cursor" in trades,
                }
            except Exception as exc:  # noqa: BLE001
                result["public_trades"] = {"ok": False, "error": type(exc).__name__}

        try:
            cutoff = await client.get("/historical/cutoff")
            result["historical"] = {"ok": True, "fields": sorted(cutoff)}
        except Exception as exc:  # noqa: BLE001
            result["historical"] = {"ok": False, "error": type(exc).__name__}

        try:
            orders = await client.get("/portfolio/orders", {"limit": 1}, private=True)
            result["private_auth"] = {
                "ok": True,
                "orders_on_page": len(orders.get("orders") or []),
            }
        except Exception as exc:  # noqa: BLE001
            result["private_auth"] = {"ok": False, "error": type(exc).__name__}

        if ticker:
            try:
                result["websocket"] = await _websocket_check(client, ticker, ws_timeout)
            except Exception as exc:  # noqa: BLE001
                result["websocket"] = {"ok": False, "error": type(exc).__name__}
        else:
            result["websocket"] = {"ok": False, "error": "no_open_market"}
    return result


def optional_owls_checks(settings: Settings, include_ev: bool, include_props: bool) -> dict:
    result = {}
    key = settings.owls_insight_api_key.get_secret_value()
    if not key or not (include_ev or include_props):
        return result
    with httpx.Client(timeout=30, headers={"Authorization": f"Bearer {key}"}) as http:
        if include_ev:
            for label, params in (
                ("ev_moneyline_venues", {"venues": "true"}),
                ("ev_spreads_totals", {"market": "spreads,totals"}),
            ):
                response = http.get(f"{EV_BASE}/nfl/ev", params=params)
                payload = response.json()
                result[label] = {"status": response.status_code, **summarize_ev(payload)}
        if include_props:
            response = http.get(f"{EV_BASE}/nfl/props/ev", params={"all": "true"})
            payload = response.json()
            result["props_fair"] = {"status": response.status_code, **summarize_props(payload)}
    return result


async def run(
    settings: Settings,
    targets: tuple[str, ...],
    include_ev: bool,
    include_props: bool,
    ws_timeout: float,
) -> dict:
    owls_raw, owls_requests = probe_owls(
        targets,
        store=Store(settings.data_dir),
        key=settings.owls_insight_api_key.get_secret_value(),
    )
    owls = {
        target: {
            "status": row["status"],
            "events": row.get("events", 0),
            "market_families": sorted({market_family(key)[0] for key in row["markets"]}),
            "periods": sorted(
                {period for key in row["markets"] if (period := market_family(key)[1])}
            ),
        }
        for target, row in owls_raw.items()
    }
    kalshi = await check_kalshi(settings, ws_timeout)
    required = {
        "owls_insight": bool(owls) and all(row["status"] == 200 for row in owls.values()),
        "kalshi_public": all(
            kalshi.get(name, {}).get("ok") is True
            for name in ("public_markets", "public_market_detail", "public_trades", "historical")
        ),
        "kalshi_private_auth": kalshi.get("private_auth", {}).get("ok") is True,
        "kalshi_websocket": kalshi.get("websocket", {}).get("ok") is True,
    }
    return {
        "retrieved_at": datetime.now(UTC).isoformat(),
        "credentials": credential_status(settings),
        "owls_insight": owls,
        "owls_requests": owls_requests,
        "kalshi": kalshi,
        "optional_owls": optional_owls_checks(settings, include_ev, include_props),
        "required_checks": required,
        "all_required_ok": all(required.values()),
        "notes": {
            "odds_api": (
                "Not called: ODDS_API_KEY is intentionally absent and The Odds API adapter "
                "is not part of the active research path."
            ),
            "read_only": (
                "Every check uses GET or a WebSocket subscription. No order-capable path runs."
            ),
        },
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owls-target", action="append", default=[])
    parser.add_argument("--include-ev", action="store_true")
    parser.add_argument("--include-props", action="store_true")
    parser.add_argument("--ws-timeout", type=float, default=15)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    settings = Settings()
    targets = tuple(args.owls_target) or DEFAULT_TARGETS
    result = asyncio.run(
        run(settings, targets, args.include_ev, args.include_props, args.ws_timeout)
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(dumps(result) + "\n", encoding="utf-8")
    print(dumps(result))
    return 0 if result["all_required_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
