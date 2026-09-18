"""Revalidate dated exact mappings, observe a bounded window, never send orders.

Usage:

    python research/longer_window.py [capture_seconds] [poll_seconds] [--prefer-fresh]
        [--max-markets=N] [--rest-limit=N] [--owls-limit=N]

``--prefer-fresh`` ranks revalidated candidates by their observed provider
event-refresh age and evaluates the freshest ones first. The freshness gate used
for scoring is unchanged; selection only decides which exact models to watch.
"""

import asyncio
import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from time import monotonic

import httpx

from nfr.budget import BudgetExceeded, RequestBudget
from nfr.config import Risk, Settings, Strategy
from nfr.domain import Mapping, utc
from nfr.fair_value import estimate
from nfr.fees import pending_changes, resolve_fee_regime, unsupported_reason
from nfr.kalshi import Book, KalshiClient, SubscriptionBooks, ticks_from_market
from nfr.mapping import rules_hash
from nfr.observations import analyze, diagnostic_summary, source_refresh_summary
from nfr.owls import OwlsInsight
from nfr.replay import replay_decision
from nfr.signals import evaluate
from nfr.sports import profile, verify_start
from nfr.storage import Store, dumps


def rank_candidates(
    candidates, quotes, now, max_markets, max_refresh_age=None, max_time_to_start_seconds=None
):
    """Order by exact-pair presence, time to start, then refresh evidence.

    Selection decides which markets to *watch*; the 120s reference policy still decides
    which observations count as valid references. Watching is therefore permissive: a
    near-term market whose event-refresh clock is momentarily frozen is still observed,
    because its price moves exactly when that clock reactivates (0 of 6,150 saved poll
    pairs changed price while the refresh clock stayed frozen). The optional
    ``max_refresh_age`` remains for callers wanting a stricter selection policy, and
    ``max_time_to_start_seconds`` prevents the recorded failure where a two-day-out
    market was watched while the intended near-term market was temporarily unquotable.
    """
    ranked = []
    for mapping in candidates:
        pair = [
            q for q in quotes.get(mapping.market.event.league, []) if q.market == mapping.market
        ]
        ages = [
            (now - q.observed_refresh_timestamp).total_seconds()
            for q in pair
            if q.observed_refresh_timestamp is not None
        ]
        ranked.append(
            {
                "mapping": mapping,
                "quotes": pair,
                "refresh_age_seconds": min(ages) if ages else None,
                "time_to_start_seconds": (
                    mapping.market.event.scheduled_start - now
                ).total_seconds(),
            }
        )
    ranked.sort(
        key=lambda e: (
            not e["quotes"],
            e["time_to_start_seconds"],
            e["refresh_age_seconds"] is None,
            e["refresh_age_seconds"] or 0.0,
        )
    )
    for position, entry in enumerate(ranked):
        entry["rank"] = position
        inside_age = max_refresh_age is None or (
            entry["refresh_age_seconds"] is not None
            and entry["refresh_age_seconds"] <= max_refresh_age
        )
        inside_window = max_time_to_start_seconds is None or (
            0 < entry["time_to_start_seconds"] <= max_time_to_start_seconds
        )
        entry["selected"] = (
            position < max_markets and bool(entry["quotes"]) and inside_age and inside_window
        )
        entry["selection_reason"] = (
            "INSIDE_SELECTION_POLICY"
            if entry["selected"]
            else "MISSING_SOURCE_PAIR"
            if not entry["quotes"]
            else "OUTSIDE_SELECTION_WINDOW"
            if not inside_window
            else "OUTSIDE_SELECTION_POLICY"
        )
    return ranked


def triggers_scoring(payload, market_ids, event_ids):
    """Only frames about selected markets may create observations.

    ``market_lifecycle_v2`` is an exchange-wide stream: unrelated markets arrive
    continuously and must not be re-scored as if they changed our book or reference.
    """
    kind = payload.get("type")
    msg = payload.get("msg", {})
    if kind in {"orderbook_snapshot", "orderbook_delta"}:
        return msg.get("market_ticker") in market_ids
    if kind in {"market_lifecycle_v2", "event_fee_update", "event_lifecycle"}:
        return msg.get("market_ticker") in market_ids or msg.get("event_ticker") in event_ids
    return False


async def record(
    capture_seconds=180,
    poll_seconds=60,
    max_markets=4,
    prefer_fresh=False,
    rest_limit=24,
    owls_limit=24,
    max_selection_refresh_age=None,
    max_time_to_start_seconds=10800.0,
    selection_wait_seconds=60.0,
    observation_limit=10000,
    heartbeat_score_seconds=5.0,
):
    settings = Settings()
    store = Store(settings.data_dir)
    prior = json.loads(Path("config/research_mappings.json").read_text())
    # Revalidate dated exact mappings only; no fuzzy discovery or approvals.
    terms_by_ticker = {}
    seen = set()
    league_of = {}
    now = datetime.now(UTC)
    candidates = []
    for item in prior["mappings"]:
        m = Mapping.model_validate(item.get("mapping", item))
        if m.market.event.scheduled_start <= now + timedelta(minutes=5):
            continue
        if not prefer_fresh and m.market.event.league in seen:
            continue
        candidates.append(m)
        league_of[m.kalshi_market_ticker] = m.market.event.league
        terms_by_ticker[m.kalshi_series_ticker] = item["contract_terms"]
        seen.add(m.market.event.league)
    mappings = candidates
    budget = RequestBudget({"kalshi_rest": rest_limit, "owls": owls_limit}, capture_seconds + 60)
    quotes, source_observations, selected, rejected, decisions = {}, [], [], [], []
    frames, errors = Counter(), []
    summary = {
        "request_limits": budget.limits,
        "total_timeout_seconds": capture_seconds + 60,
        "capture_seconds_target": capture_seconds,
        "poll_seconds_target": poll_seconds,
        "prefer_fresh": prefer_fresh,
        "max_selection_refresh_age_seconds": max_selection_refresh_age,
        "max_time_to_start_seconds": max_time_to_start_seconds,
        "selection_wait_seconds": selection_wait_seconds,
        "observation_limit": observation_limit,
        "heartbeat_score_seconds": heartbeat_score_seconds,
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
            async with asyncio.timeout(capture_seconds + 60):
                for league in sorted(seen):
                    await get_source(league)
                series_schedule = await client.get("/series/fee_changes")
                # Unknown scheduled overrides cannot establish stable window fees.
                if series_schedule.get("series_fee_change_arr") != []:
                    raise RuntimeError("series fee schedule requires review")
                series_cache = {}
                event_cache = {}
                ranking = rank_candidates(
                    mappings,
                    quotes,
                    datetime.now(UTC),
                    max_markets,
                    max_selection_refresh_age if prefer_fresh else None,
                    max_time_to_start_seconds if prefer_fresh else None,
                )
                # A temporarily absent or stale source must not be replaced by watching an
                # economically hopeless market; wait briefly for a candidate to freshen.
                wait_deadline = monotonic() + selection_wait_seconds
                while (
                    prefer_fresh
                    and selection_wait_seconds > 0
                    and not any(entry["selected"] for entry in ranking)
                    and monotonic() < wait_deadline
                ):
                    await asyncio.sleep(min(poll_seconds, max(1.0, wait_deadline - monotonic())))
                    try:
                        for league in sorted(seen):
                            await get_source(league)
                    except BudgetExceeded:
                        errors.append({"kind": "SELECTION_WAIT_BUDGET_EXHAUSTED"})
                        break
                    ranking = rank_candidates(
                        mappings,
                        quotes,
                        datetime.now(UTC),
                        max_markets,
                        max_selection_refresh_age,
                        max_time_to_start_seconds,
                    )
                summary["candidate_ranking"] = [
                    {
                        "ticker": entry["mapping"].kalshi_market_ticker,
                        "league": entry["mapping"].market.event.league,
                        "refresh_age_seconds": entry["refresh_age_seconds"],
                        "time_to_start_seconds": entry["time_to_start_seconds"],
                        "rank": entry["rank"],
                        "selected": entry["selected"],
                        "selection_reason": entry["selection_reason"],
                    }
                    for entry in ranking
                ]
                for entry in ranking:
                    mapping = entry["mapping"]
                    ticker = mapping.kalshi_market_ticker
                    if not entry["selected"]:
                        rejected.append({"ticker": ticker, "reason": entry["selection_reason"]})
                        continue
                    pair = entry["quotes"]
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
                    event_ticker = mapping.kalshi_event_ticker
                    if event_ticker not in event_cache:
                        event_cache[event_ticker] = (await client.get("/events/" + event_ticker))[
                            "event"
                        ]
                    event = event_cache[event_ticker]
                    now = datetime.now(UTC)
                    changes = history.get("event_fee_changes", [])
                    if pending_changes(changes, now, 240):
                        rejected.append(
                            {"ticker": ticker, "reason": "SCHEDULED_FEE_CHANGE_IN_WINDOW"}
                        )
                        continue
                    fee_type, multiplier = resolve_fee_regime(series, event, changes, now)
                    reason = unsupported_reason(fee_type, multiplier)
                    if reason is not None:
                        rejected.append({"ticker": ticker, "reason": reason})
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
                            "fee_inputs": (series, event, changes),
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
                            "event": event,
                            "event_fee_history": history,
                            "received_at": now,
                        },
                    )
                router = SubscriptionBooks([s["book"] for s in selected])
                market_ids = {s["book"].market_id for s in selected}
                event_ids = {s["mapping"].kalshi_event_ticker for s in selected}

                def score(now, ticker=None):
                    for s in selected:
                        m = s["mapping"]
                        if ticker is not None and m.kalshi_market_ticker != ticker:
                            continue
                        # Re-resolve fees on every scoring pass: an event override scheduled
                        # at kickoff must not be priced as the pregame series multiplier once
                        # it is in force. Selection already guaranteed complete history.
                        fee_type, multiplier = resolve_fee_regime(*s["fee_inputs"], now)
                        s["strategy"] = s["strategy"].model_copy(
                            update={"fee_type": fee_type, "fee_multiplier": multiplier}
                        )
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
                    if not triggers_scoring(payload, market_ids, event_ids):
                        return
                    # Book frames always score: they are the events that change state.
                    if payload.get("type") in {"orderbook_snapshot", "orderbook_delta"}:
                        score(received, payload.get("msg", {}).get("market_ticker"))
                    else:
                        score(received)
                    state["last_score"] = received

                async def disconnect():
                    router.disconnect()
                    score(datetime.now(UTC))

                summary["started_at"] = datetime.now(UTC)
                if selected:
                    if observation_limit <= 0:
                        raise RuntimeError("observation limit must be positive")
                    state = {"last_score": datetime.now(UTC)}
                    task = asyncio.create_task(
                        client.stream(
                            [s["book"].market_id for s in selected],
                            frame,
                            disconnect,
                            max_connections=1,
                        )
                    )
                    start = monotonic()
                    next_poll = poll_seconds
                    while monotonic() - start < capture_seconds:
                        if task.done():
                            errors.append({"kind": "WS_ENDED_EARLY"})
                            break
                        elapsed = monotonic() - start
                        if elapsed >= next_poll:
                            for league in sorted(
                                {s["mapping"].market.event.league for s in selected}
                            ):
                                await get_source(league)
                            next_poll += poll_seconds
                        # Heartbeat scoring is throttled so a multi-market slate cannot
                        # exhaust the observation budget on unchanged state; book frames
                        # still score immediately.
                        heartbeat = datetime.now(UTC)
                        if (
                            heartbeat - state["last_score"]
                        ).total_seconds() >= heartbeat_score_seconds:
                            score(heartbeat)
                            state["last_score"] = heartbeat
                        await asyncio.sleep(min(5, max(0, capture_seconds - (monotonic() - start))))
                else:
                    any_pair = any(entry["quotes"] for entry in ranking)
                    summary["stop_reason"] = (
                        "NO_CANDIDATE_INSIDE_SELECTION_POLICY"
                        if any_pair
                        else "NO_REVALIDATED_EXACT_MAPPINGS"
                    )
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
                    "mappings": [s["mapping"].model_dump(mode="json") for s in selected],
                    "frames": dict(frames),
                    "errors": errors,
                    "decision_observations": len(decisions),
                    "source_observations": [
                        {
                            "received_at": utc(item["received_at"]).isoformat(),
                            "ticker": item["ticker"],
                            "quotes": [q.model_dump(mode="json") for q in item["quotes"]],
                            "exact_market_present": item["exact_market_present"],
                        }
                        for item in source_observations
                    ],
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
            # A post-capture analysis failure must not lose the collection result.
            try:
                summary["replay_mismatches"] = sum(
                    dumps(replay_decision(d)) != dumps(d) for d in rows
                )
                analysis = analyze(rows, summary["completed_at"])
                analysis["selected_source_refresh"] = source_refresh_summary(
                    summary["source_observations"]
                )
                analysis["diagnostics"] = diagnostic_summary(rows, analysis)
                (settings.data_dir / "derived/longer_window_analysis.json").write_text(
                    dumps(analysis) + "\n"
                )
            except Exception:  # noqa: BLE001 - a failed post-capture pass must not lose the run
                errors.append({"kind": "POST_CAPTURE_ANALYSIS_FAILED"})
            store.append("derived/longer_window_summary", summary)
            (settings.data_dir / "derived/latest_longer_window.json").write_text(
                dumps(summary) + "\n"
            )
            print(
                dumps(
                    {
                        k: v
                        for k, v in summary.items()
                        if k not in {"source_observations", "mappings", "candidate_ranking"}
                    }
                )
            )


if __name__ == "__main__":
    import sys

    flags = dict(a.split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    argv = [a for a in sys.argv[1:] if not a.startswith("--")]
    asyncio.run(
        record(
            capture_seconds=int(argv[0]) if argv else 180,
            poll_seconds=int(argv[1]) if len(argv) > 1 else 60,
            max_markets=int(flags.get("--max-markets", 4)),
            prefer_fresh="--prefer-fresh" in sys.argv,
            rest_limit=int(flags.get("--rest-limit", 24)),
            owls_limit=int(flags.get("--owls-limit", 24)),
        )
    )
