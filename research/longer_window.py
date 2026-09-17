"""Revalidate dated exact mappings, observe for three minutes, never send orders."""

import asyncio
import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from time import monotonic

import httpx

from nfr.budget import RequestBudget
from nfr.config import Risk, Settings, Strategy
from nfr.domain import Mapping, utc
from nfr.fair_value import estimate
from nfr.kalshi import Book, KalshiClient, SubscriptionBooks, ticks_from_market
from nfr.mapping import rules_hash
from nfr.observations import analyze
from nfr.owls import OwlsInsight
from nfr.replay import replay_decision
from nfr.signals import evaluate
from nfr.sports import profile, verify_start
from nfr.storage import Store, dumps


async def record():
    settings = Settings()
    store = Store(settings.data_dir)
    prior = json.loads(Path("config/research_mappings.json").read_text())
    # Prefer an exact dated representative per league; no fuzzy discovery or approvals.
    mappings = []
    terms_by_ticker = {}
    seen = set()
    for item in prior["mappings"]:
        m = Mapping.model_validate(item.get("mapping", item))
        if m.market.event.league not in seen and m.market.event.scheduled_start > datetime.now(
            UTC
        ) + timedelta(minutes=5):
            mappings.append(m)
            terms_by_ticker[m.kalshi_series_ticker] = item["contract_terms"]
            seen.add(m.market.event.league)
        if len(mappings) == 4:
            break
    budget = RequestBudget({"kalshi_rest": 20, "owls": 16}, 240)
    quotes, source_observations, selected, rejected, decisions = {}, [], [], [], []
    frames, errors = Counter(), []
    summary = {
        "request_limits": budget.limits,
        "total_timeout_seconds": 240,
        "capture_seconds_target": 180,
        "observation_limit": 10000,
        "ws_connection_limit": 1,
        "mapping_rejections": rejected,
    }
    risk = Risk(reference_max_age_seconds=120, book_max_age_seconds=60)

    async def get_source(league):
        budget.reserve("owls")
        try:
            quotes[league] = await OwlsInsight(
                settings.owls_insight_api_key.get_secret_value(), profile(league), store
            ).record_once()
        except RuntimeError:
            quotes[league] = []
            errors.append({"kind": "SOURCE_REQUEST_FAILED", "league": league})
        # Pair records retain source change and re-observation ages separately.
        for mapping in mappings:
            if mapping.market.event.league != league:
                continue
            pair = [q for q in quotes[league] if q.market == mapping.market]
            source_observations.append(
                {
                    "received_at": datetime.now(UTC),
                    "ticker": mapping.kalshi_market_ticker,
                    "quotes": pair,
                    "exact_market_present": bool(pair),
                }
            )

    async def reserve_rest(request):
        if request.method != "GET":
            raise ValueError("only GET is permitted")
        budget.reserve("kalshi_rest")

    async with httpx.AsyncClient(timeout=10, event_hooks={"request": [reserve_rest]}) as http:
        client = KalshiClient(http, settings, store)
        router = SubscriptionBooks([])
        task = None
        try:
            async with asyncio.timeout(240):
                for league in sorted(seen):
                    await get_source(league)
                series_schedule = await client.get("/series/fee_changes")
                # Unknown scheduled overrides cannot establish stable window fees.
                if series_schedule.get("series_fee_change_arr") != []:
                    raise RuntimeError("series fee schedule requires review")
                series_cache = {}
                for mapping in mappings:
                    ticker = mapping.kalshi_market_ticker
                    pair = [
                        q for q in quotes[mapping.market.event.league] if q.market == mapping.market
                    ]
                    sides = {q.side for q in pair}
                    expected = (
                        {"OVER", "UNDER"}
                        if mapping.market.market_type == "TOTAL"
                        else {"HOME", "AWAY"}
                    )
                    if sides != expected or len(pair) != 2:
                        rejected.append(
                            {"ticker": ticker, "reason": "CURRENT_EXACT_SOURCE_PAIR_MISSING"}
                        )
                        continue
                    current = (await client.market(ticker))["market"]
                    milestones = await client.get(
                        "/milestones",
                        {"related_event_ticker": mapping.kalshi_event_ticker, "limit": 10},
                    )
                    proposal = {
                        "event_ticker": mapping.kalshi_event_ticker,
                        "market": mapping.market,
                    }
                    if (
                        current["status"] != "active"
                        or current["event_ticker"] != mapping.kalshi_event_ticker
                        or rules_hash(current) != mapping.rules_hash
                        or milestones.get("cursor")
                        or not verify_start(proposal, milestones)
                    ):
                        rejected.append(
                            {"ticker": ticker, "reason": "RULES_STATUS_OR_START_CHANGED"}
                        )
                        continue
                    series_ticker = mapping.kalshi_series_ticker
                    if series_ticker not in series_cache:
                        series_cache[series_ticker] = (await client.series(series_ticker))["series"]
                    series = series_cache[series_ticker]
                    terms = terms_by_ticker[series_ticker]
                    document = settings.data_dir / "reference" / (series_ticker + ".pdf")
                    if (
                        series.get("contract_terms_url") != terms["url"]
                        or not document.exists()
                        or sha256(document.read_bytes()).hexdigest() != terms["sha256"]
                    ):
                        rejected.append(
                            {"ticker": ticker, "reason": "TERMS_PROVENANCE_CHANGED_OR_MISSING"}
                        )
                        continue
                    history = await client.get(
                        "/events/fee_changes",
                        {"event_ticker": mapping.kalshi_event_ticker, "limit": 100},
                    )
                    if history.get("cursor") or type(history.get("event_fee_changes")) is not list:
                        rejected.append({"ticker": ticker, "reason": "INCOMPLETE_FEE_HISTORY"})
                        continue
                    now = datetime.now(UTC)
                    changes = history.get("event_fee_changes", [])
                    if any(
                        now < utc(c["scheduled_ts"]) <= now + timedelta(seconds=240)
                        for c in changes
                    ):
                        rejected.append(
                            {"ticker": ticker, "reason": "SCHEDULED_FEE_CHANGE_IN_WINDOW"}
                        )
                        continue
                    effective = sorted(
                        [c for c in changes if utc(c["scheduled_ts"]) <= now],
                        key=lambda c: utc(c["scheduled_ts"]),
                    )
                    fee_type, multiplier = (
                        series["fee_type"],
                        Decimal(str(series["fee_multiplier"])),
                    )
                    if effective:
                        fee_type = effective[-1].get("fee_type_override") or fee_type
                        override = effective[-1].get("fee_multiplier_override")
                        if override is not None:
                            multiplier = Decimal(str(override))
                    if (
                        fee_type not in {"quadratic", "quadratic_with_maker_fees"}
                        or not multiplier.is_finite()
                        or multiplier < 0
                    ):
                        rejected.append({"ticker": ticker, "reason": "UNSUPPORTED_FEES"})
                        continue
                    strategy = Strategy(
                        research_normal_settlement=True,
                        fee_type=fee_type,
                        fee_multiplier=multiplier,
                        fee_series_ticker=series_ticker,
                        fee_event_ticker=mapping.kalshi_event_ticker,
                        fee_verified=True,
                        fee_reviewed_on=now.date(),
                    )
                    book = Book(ticker, mapping.kalshi_event_ticker)
                    book.bootstrap_lifecycle("active", "OPEN_PREGAME")
                    selected.append(
                        {
                            "mapping": mapping,
                            "book": book,
                            "strategy": strategy,
                            "ticks": ticks_from_market(current),
                            "last_pair": pair,
                        }
                    )
                    store.append(
                        "normalized/longer_window_mapping_checks",
                        {
                            "mapping": mapping,
                            "series": series,
                            "market": current,
                            "milestones": milestones,
                            "event_fee_history": history,
                            "received_at": now,
                        },
                    )
                router = SubscriptionBooks([s["book"] for s in selected])

                def score(now, ticker=None):
                    for s in selected:
                        m = s["mapping"]
                        if ticker is not None and m.kalshi_market_ticker != ticker:
                            continue
                        pair = [q for q in quotes[m.market.event.league] if q.market == m.market]
                        if pair:
                            s["last_pair"] = pair
                        else:
                            # Preserve prior prices only as invalid diagnostics;
                            # never let an absent new snapshot leave a valid reference.
                            pair = [
                                q.model_copy(update={"status": "UNAVAILABLE"})
                                for q in s["last_pair"]
                            ]
                        for side in (
                            ("OVER", "UNDER")
                            if m.market.market_type == "TOTAL"
                            else ("HOME", "AWAY")
                        ):
                            if len(decisions) >= 10000:
                                raise RuntimeError("observation budget exhausted")
                            d = evaluate(
                                estimate(pair, side, now, risk),
                                m,
                                s["book"],
                                side,
                                s["ticks"],
                                now,
                                risk,
                                s["strategy"],
                            )
                            store.append("derived/longer_window_opportunities", d)
                            decisions.append(d)

                async def frame(payload, received):
                    frames[payload.get("type", "unknown")] += 1
                    try:
                        router.apply(payload, received)
                    except (ValueError, KeyError, TypeError):
                        errors.append({"kind": "BOOK_FRAME_REJECTED"})
                        raise RuntimeError("book invalidated") from None
                    if payload.get("type") in {"orderbook_snapshot", "orderbook_delta"}:
                        score(received, payload.get("msg", {}).get("market_ticker"))
                    elif payload.get("type") in {
                        "market_lifecycle_v2",
                        "event_fee_update",
                        "event_lifecycle",
                    }:
                        score(received)

                async def disconnect():
                    router.disconnect()
                    score(datetime.now(UTC))

                summary["started_at"] = datetime.now(UTC)
                if selected:
                    task = asyncio.create_task(
                        client.stream(
                            [s["book"].market_id for s in selected],
                            frame,
                            disconnect,
                            max_connections=1,
                        )
                    )
                    start = monotonic()
                    next_poll = 60
                    while monotonic() - start < 180:
                        if task.done():
                            errors.append({"kind": "WS_ENDED_EARLY"})
                            break
                        elapsed = monotonic() - start
                        if elapsed >= next_poll:
                            for league in sorted(
                                {s["mapping"].market.event.league for s in selected}
                            ):
                                await get_source(league)
                            next_poll = 165 if next_poll == 120 else next_poll + 60
                        score(datetime.now(UTC))
                        await asyncio.sleep(min(5, max(0, 180 - (monotonic() - start))))
                else:
                    summary["stop_reason"] = "NO_REVALIDATED_EXACT_MAPPINGS"
        except (TimeoutError, RuntimeError, ValueError, KeyError, httpx.HTTPError):
            summary["stop_reason"] = "TIME_BUDGET_OR_VALIDATION_FAILURE"
            errors.append({"kind": "RUN_STOPPED_FAIL_CLOSED"})
        finally:
            # Capture boundary precedes cleanup-disconnect observations; do not extend
            # horizon coverage by time spent replaying/analyzing after the socket closes.
            summary["completed_at"] = datetime.now(UTC)
            if task:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            summary.setdefault("started_at", summary["completed_at"])
            summary.update(
                {
                    "request_attempts": budget.counts,
                    "mappings": [s["mapping"] for s in selected],
                    "frames": dict(frames),
                    "errors": errors,
                    "decision_observations": len(decisions),
                    "source_observations": source_observations,
                }
            )
            # Cleanup observations remain persisted, but are outside the analytic window.
            rows = [
                json.loads(dumps(d))
                for d in decisions
                if utc(d["timestamp"]) <= summary["completed_at"]
            ]
            # Persist the collection result before optional post-capture analysis.
            store.append("derived/longer_window_summary", summary)
            (settings.data_dir / "derived/latest_longer_window.json").write_text(
                dumps(summary) + "\n"
            )
            summary["replay_mismatches"] = sum(dumps(replay_decision(d)) != dumps(d) for d in rows)
            analysis = analyze(rows, summary["completed_at"])
            store.append("derived/longer_window_summary", summary)
            (settings.data_dir / "derived/latest_longer_window.json").write_text(
                dumps(summary) + "\n"
            )
            (settings.data_dir / "derived/longer_window_analysis.json").write_text(
                dumps(analysis) + "\n"
            )
            print(
                dumps(
                    {
                        k: v
                        for k, v in summary.items()
                        if k not in {"source_observations", "mappings"}
                    }
                )
            )


if __name__ == "__main__":
    asyncio.run(record())
