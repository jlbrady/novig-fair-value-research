"""Bounded real joint capture: reviewed starts, conditional pricing, no trading."""

import asyncio
import json
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256

import httpx

from nfr.config import Risk, Settings, Strategy
from nfr.domain import Mapping, utc
from nfr.fair_value import estimate
from nfr.kalshi import Book, KalshiClient, SubscriptionBooks, ticks_from_market
from nfr.mapping import rules_hash
from nfr.owls import OwlsInsight
from nfr.providers import normalize
from nfr.signals import evaluate
from nfr.sports import PROFILES, profile, proposals, verify_start
from nfr.storage import Store, dumps


async def sample():
    settings = Settings()
    store = Store(settings.data_dir)
    now = datetime.now(UTC)
    raw = [
        json.loads(line)
        for line in (settings.data_dir / "raw/owls_insight.jsonl").read_text().splitlines()
    ]
    cached_quotes = {}
    for league in PROFILES:
        cfg = profile(league)
        records = [
            r
            for r in raw
            if r.get("metadata", {}).get("route") == f"/api/v1/{cfg.owls_sport}/realtime"
            and r.get("metadata", {}).get("league")
            in (
                {cfg.owls_league or cfg.league, "Premier League"}
                if league == "EPL"
                else {cfg.owls_league or cfg.league}
            )
        ]
        if records:
            r = records[-1]
            p = json.loads(r["payload"])
            cached_quotes[league], _ = normalize(
                p.get("data", []),
                utc(r["received_timestamp"]),
                now,
                r["id"],
                cfg,
                provider="owls_insight",
                odds_format="american",
                metadata=p.get("meta"),
            )
    # Existing pages are historical discovery evidence, not an atomic current census.
    markets = {}
    series_cache = {}
    for line in (settings.data_dir / "raw/kalshi_rest.jsonl").read_text().splitlines():
        r = json.loads(line)
        if r["metadata"]["status"] != 200:
            continue
        p = json.loads(r["payload"])
        if r["metadata"]["route"] == "/markets":
            markets.update({m["ticker"]: m for m in p.get("markets", [])})
        if r["metadata"]["route"] == "/series":
            series_cache.update({s["ticker"]: s for s in p.get("series", [])})
    diagnostic = [p for qs in cached_quotes.values() for p in proposals(qs, list(markets.values()))]
    # Prioritize near-start representatives across leagues, max two per league/six books.
    diagnostic.sort(key=lambda p: p["market"].event.scheduled_start)
    selected, per_league, rejections = [], Counter(), []
    requests = 0
    async with httpx.AsyncClient(timeout=10) as http:
        client = KalshiClient(http, settings, store)
        for p in diagnostic:
            league = p["market"].event.league
            if per_league[league] >= 2 or len(selected) >= 6:
                continue
            if requests + 3 > 24:
                break
            requests += 1
            milestones = await client.get(
                "/milestones", {"related_event_ticker": p["event_ticker"], "limit": 10}
            )
            if milestones.get("cursor") or not verify_start(p, milestones):
                rejections.append(
                    {
                        "ticker": p["kalshi_market"]["ticker"],
                        "reason": "START_TIME_MISMATCH_OR_MISSING",
                    }
                )
                continue
            requests += 1
            current = (await client.market(p["kalshi_market"]["ticker"]))["market"]
            if current["status"] != "active" or rules_hash(current) != rules_hash(
                p["kalshi_market"]
            ):
                rejections.append(
                    {"ticker": current["ticker"], "reason": "CHANGED_RULES_OR_INACTIVE"}
                )
                continue
            requests += 1
            changes = await client.get(
                "/events/fee_changes", {"event_ticker": p["event_ticker"], "limit": 100}
            )
            series = series_cache[p["series_ticker"]]
            fee_type, multiplier = series["fee_type"], Decimal(str(series["fee_multiplier"]))
            effective = sorted(
                [x for x in changes.get("event_fee_changes", []) if utc(x["scheduled_ts"]) <= now],
                key=lambda x: utc(x["scheduled_ts"]),
            )
            if effective:
                change = effective[-1]
                fee_type = change.get("fee_type_override") or fee_type
                if change.get("fee_multiplier_override") is not None:
                    multiplier = Decimal(str(change["fee_multiplier_override"]))
            fee_known = not changes.get("cursor")
            mapping = Mapping(
                market=p["market"],
                kalshi_series_ticker=p["series_ticker"],
                kalshi_event_ticker=p["event_ticker"],
                kalshi_market_ticker=current["ticker"],
                yes_side=p["yes_side"],
                rules_hash=rules_hash(current),
                semantics_validated=True,
                validated=False,
                reason="exact pair/line and milestone start; normal-settlement research only",
            )
            store.append(
                "normalized/mappings",
                {
                    "mapping": mapping,
                    "milestones": milestones,
                    "event_fee_history": changes,
                    "series": series,
                    "research_assumption": "exceptional settlements excluded from conditional diagnostics",
                },
            )
            book = Book(current["ticker"], current["event_ticker"])
            book.bootstrap_lifecycle("active", "OPEN_PREGAME")
            strategy = Strategy(
                research_normal_settlement=True,
                fee_type=fee_type,
                fee_multiplier=multiplier,
                fee_series_ticker=p["series_ticker"],
                fee_event_ticker=p["event_ticker"],
                fee_verified=fee_known,
                fee_reviewed_on=now.date(),
            )
            selected.append(
                {
                    "mapping": mapping,
                    "book": book,
                    "strategy": strategy,
                    "ticks": ticks_from_market(current),
                    "fee_history_complete": fee_known,
                }
            )
            per_league[league] += 1
        # Retain complete series contract terms for the actually selected scope.
        terms = {}
        for ticker in sorted({s["mapping"].kalshi_series_ticker for s in selected}):
            url = series_cache[ticker].get("contract_terms_url")
            if url:
                response = await http.get(url)
                requests += 1
                if response.status_code == 200:
                    target = settings.data_dir / "reference" / (ticker + ".pdf")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(response.content)
                    terms[ticker] = {"url": url, "sha256": sha256(response.content).hexdigest()}
        frames, book_errors, decisions, quotes_by_league = Counter(), [], [], {}
        router = SubscriptionBooks([s["book"] for s in selected])
        risk = Risk(reference_max_age_seconds=120, book_max_age_seconds=60)

        # Research threshold explicitly separates recent provider re-observation from price-change age.
        def score(now):
            for selected_market in selected:
                mapping = selected_market["mapping"]
                qs = [
                    q
                    for q in quotes_by_league.get(mapping.market.event.league, [])
                    if q.market == mapping.market
                ]
                if not qs:
                    continue
                sides = (
                    ("OVER", "UNDER") if mapping.market.market_type == "TOTAL" else ("HOME", "AWAY")
                )
                for side in sides:
                    fair = estimate(qs, side, now, risk)
                    decision = evaluate(
                        fair,
                        mapping,
                        selected_market["book"],
                        side,
                        selected_market["ticks"],
                        now,
                        risk,
                        selected_market["strategy"],
                    )
                    store.append("derived/live_opportunities", decision)
                    decisions.append(decision)

        async def frame(payload, received):
            frames[payload.get("type", "unknown")] += 1
            try:
                router.apply(payload, received)
            except (ValueError, KeyError, TypeError):
                book_errors.append({"reason": "SUBSCRIPTION_FRAME_REJECTED"})
                raise RuntimeError("book invalidated") from None
            if payload.get("type") in {"orderbook_snapshot", "orderbook_delta", "event_fee_update"}:
                score(received)

        async def disconnect():
            router.disconnect()

        async def source_snapshots():
            for index in range(3):
                if index:
                    await asyncio.sleep(15)
                for league in sorted(per_league):
                    try:
                        quotes_by_league[league] = await OwlsInsight(
                            settings.owls_insight_api_key.get_secret_value(), profile(league), store
                        ).record_once()
                    except RuntimeError:
                        quotes_by_league[league] = []
                score(datetime.now(UTC))

        started_at = datetime.now(UTC)
        if selected:
            task = asyncio.create_task(
                client.stream(
                    [s["book"].market_id for s in selected], frame, disconnect, max_connections=1
                )
            )
            try:
                await source_snapshots()
                await asyncio.sleep(10)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        summary = {
            "completed_at": datetime.now(UTC),
            "started_at": started_at,
            "discovery_proposals": len(diagnostic),
            "cached_source_quote_counts": {k: len(v) for k, v in cached_quotes.items()},
            "sample_scope": dict(per_league),
            "mappings": [s["mapping"] for s in selected],
            "mapping_rejections": rejections,
            "fee_parameters": {
                s["book"].market_id: {
                    "type": s["strategy"].fee_type,
                    "multiplier": s["strategy"].fee_multiplier,
                    "event_history_complete": s["fee_history_complete"],
                    "balance_precision": ".01 conservative assumption",
                }
                for s in selected
            },
            "terms": terms,
            "frames": dict(frames),
            "book_errors": book_errors,
            "decision_observations": len(decisions),
            "candidate_count": sum(d["decision"] == "TRADE_CANDIDATE" for d in decisions),
            "rejection_counts": dict(Counter(r for d in decisions for r in d["reasons"])),
            "kalshi_setup_requests": requests,
            "owls_capture_requests": 3 * len(per_league),
            "reference_refresh_threshold_seconds": 120,
            "capture_seconds_target": 40,
        }
        store.append("derived/multisport_sample_summary", summary)
        (settings.data_dir / "derived/latest_multisport_sample.json").write_text(
            dumps(summary) + "\n"
        )
        print(dumps(summary))


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(sample(), timeout=180))
