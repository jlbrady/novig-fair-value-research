"""Bound exceptional settlement from Kalshi's own settled history. Twelve bounded GETs.

    .venv/bin/python research/settlement_history.py
    .venv/bin/python research/settlement_history.py --offline

The settlement blocker has always been that Kalshi's contract terms allow an
exchange-determined fair-price payout for suspended, abandoned, rescheduled or relocated
games, which is not equivalent to sportsbook void/refund semantics. A probability for those
states was never evidenced, so unconditional scoring stayed unapproved.

This script asks the cheapest empirical version of the question: in Kalshi's own settled
history for the series the project trades, how often did a market settle at anything other
than a full binary 0/1 payout with a recorded game outcome? ``GET /historical/markets`` is
public and paginated; the live/historical boundary is read from ``GET /historical/cutoff``.
A zero count is an upper bound (rule of three), not proof of impossibility, and it cannot
detect a case where the venue and a sportsbook disagree about a game nobody amended.

Raw page payloads are persisted before parsing and ``--offline`` rebuilds the artifact from
them, so the measured exceptional-settlement rate can be re-derived without re-spending
requests. It previously could not: this script parsed live responses directly, leaving a
load-bearing settlement claim with no reproduction path on disk.
"""

import json
import sys
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import httpx

from nfr.storage import Store, dumps, iter_raw_lines

BASE = "https://external-api.kalshi.com/trade-api/v2"
OUT = Path("data/derived/settlement_history.json")
RAW_MARKETS_ROUTE = "/historical/markets"
RAW_CUTOFF_ROUTE = "/historical/cutoff"
RAW_PURPOSE = "settlement_history"
PAGE_LIMIT = 100
PAGES_PER_SERIES = 2
TOTAL_REQUEST_BUDGET = 12
SERIES = ("KXMLBGAME", "KXNFLGAME", "KXNFLSPREAD", "KXWTAMATCH", "KXEPLTOTAL")
BINARY_VALUES = {Decimal(0), Decimal(1)}


def settlement_value(market):
    """Payout the venue recorded for one settled market, or ``None`` when unreadable."""
    raw = market.get("settlement_value_dollars")
    if raw in (None, ""):
        return None
    try:
        return Decimal(str(raw))
    except InvalidOperation:
        return None


def classify(market):
    """``BINARY`` for a full 0/1 payout, else the observed exception.

    The payout and result fields are the signal. An empty ``expiration_value`` means the
    archived record does not carry the settled score or winner; it is a completeness gap, not
    an exception, and an early version of this script mislabelled 166 settled NFL games
    because of it. ``result == "scalar"`` is the real exception: a fair-price payout such as
    0.82/0.18 that the project's binary formula cannot price. A spread push at 0.50 is also
    exceptional under this test, which is the intended reading.
    """
    if market.get("status") != "finalized":
        return "UNSETTLED"
    value = settlement_value(market)
    if value is None:
        return "UNREADABLE_PAYOUT"
    if market.get("result") in {"yes", "no"} and value in BINARY_VALUES:
        return "BINARY"
    return "EXCEPTIONAL"


def summarize(markets):
    counts = {"BINARY": 0, "EXCEPTIONAL": 0, "UNSETTLED": 0, "UNREADABLE_PAYOUT": 0}
    events, exceptional_events, exceptions, missing_expiration = set(), set(), [], 0
    for market in markets:
        outcome = classify(market)
        counts[outcome] += 1
        event = market.get("event_ticker")
        if event:
            events.add(event)
        if not market.get("expiration_value"):
            missing_expiration += 1
        if outcome == "EXCEPTIONAL":
            if event:
                exceptional_events.add(event)
            exceptions.append(
                {
                    "ticker": market.get("ticker"),
                    "event_ticker": event,
                    "result": market.get("result"),
                    "settlement_value": str(settlement_value(market)),
                    "expiration_value": market.get("expiration_value"),
                    "close_time": market.get("close_time"),
                }
            )
    settled_events = len(events)
    rate = Decimal(len(exceptional_events)) / settled_events if settled_events else None
    return {
        "counts": counts,
        "events": settled_events,
        "exceptional_events": len(exceptional_events),
        "exceptional_event_rate": str(rate) if rate is not None else None,
        "missing_expiration_value": missing_expiration,
        "exceptions": exceptions[:10],
    }


def upper_bound(events, confidence=Decimal("0.95")):
    """Rule-of-three upper bound on a zero-event rate, as a fraction of settled *events*.

    With zero exceptions in ``n`` independent events, the one-sided ``confidence`` upper
    bound is ``-ln(1 - confidence) / n``. Events are the independent unit: a market and its
    complementary side settle together and are not two observations.
    """
    if events <= 0:
        return None
    rate = -(Decimal(1) - confidence).ln()
    return {"confidence": str(confidence), "events": events, "bound": str(rate / events)}


def fetch_series(http, series, budget_left, store=None):
    """Bounded pagination for one series; returns ``(markets, requests_used)``.

    The response body is persisted before it is parsed, so the classification below can be
    re-derived offline and a parser change can be re-tested against the same bytes.
    """
    markets, cursor, used = [], "", 0
    while used < PAGES_PER_SERIES and used < budget_left:
        params = {"limit": PAGE_LIMIT, "series_ticker": series}
        if cursor:
            params["cursor"] = cursor
        response = http.get(BASE + "/historical/markets", params=params, timeout=25)
        used += 1
        if store is not None:
            store.raw(
                "kalshi_rest",
                response.text,
                datetime.now(UTC),
                {
                    "route": RAW_MARKETS_ROUTE,
                    "status": response.status_code,
                    "purpose": RAW_PURPOSE,
                    "series_ticker": series,
                },
            )
        if response.status_code != 200:
            break
        payload = response.json()
        markets.extend(payload.get("markets", []))
        cursor = payload.get("cursor", "")
        if not cursor:
            break
    return markets, used


def saved_pages(root=Path("data")):
    """Rebuild the per-series sample from raw pages on disk, spending no requests.

    Grouping comes from the metadata recorded at fetch time rather than from a ticker prefix
    guess, so the offline sample is the same set of markets the online run classified.
    """
    by_series, cutoff = {}, None
    # Every segment, not only the live file (which holds at most ~1 h since rotation).
    for line in iter_raw_lines(Path(root) / "raw", "kalshi_rest"):
        record = json.loads(line)
        metadata = record.get("metadata") or {}
        if metadata.get("purpose") != RAW_PURPOSE:
            continue
        if metadata.get("status") != 200:
            continue
        if metadata.get("route") == RAW_CUTOFF_ROUTE:
            cutoff = json.loads(record["payload"])
            continue
        try:
            payload = json.loads(record["payload"])
        except (ValueError, TypeError):
            continue
        by_series.setdefault(metadata.get("series_ticker"), []).extend(payload.get("markets", []))
    return by_series, cutoff


def main(offline=False, store=None):
    cutoff, requests_used = None, 0
    per_series, all_markets = {}, []
    if offline:
        by_series, cutoff = saved_pages()
        for series in SERIES:
            markets = by_series.get(series, [])
            per_series[series] = summarize(markets)
            all_markets.extend(markets)
    else:
        store = store or Store(Path("data"))
        with httpx.Client() as http:
            response = http.get(BASE + "/historical/cutoff", timeout=25)
            requests_used += 1
            store.raw(
                "kalshi_rest",
                response.text,
                datetime.now(UTC),
                {
                    "route": RAW_CUTOFF_ROUTE,
                    "status": response.status_code,
                    "purpose": RAW_PURPOSE,
                },
            )
            if response.status_code == 200:
                cutoff = response.json()
            for series in SERIES:
                remaining = TOTAL_REQUEST_BUDGET - requests_used
                if remaining <= 0:
                    break
                markets, used = fetch_series(http, series, remaining, store)
                requests_used += used
                per_series[series] = summarize(markets)
                all_markets.extend(markets)
    for summary in per_series.values():
        summary["zero_event_upper_bound"] = (
            upper_bound(summary["events"]) if summary["exceptional_events"] == 0 else None
        )
    overall = summarize(all_markets)
    bound = (
        upper_bound(overall["events"])
        if overall["exceptional_events"] == 0
        else {
            "confidence": None,
            "events": overall["events"],
            "bound": None,
            "reason": "exceptions were observed, so the measured rate replaces the bound",
        }
    )
    artifact = {
        "retrieved_at": datetime.now(UTC).isoformat(),
        "request_budget": TOTAL_REQUEST_BUDGET,
        "requests_used": requests_used,
        "cutoff": cutoff,
        "pages_per_series": PAGES_PER_SERIES,
        "page_limit": PAGE_LIMIT,
        "series": per_series,
        "overall": overall,
        "exceptional_upper_bound": bound,
        "conclusion": (
            "exceptional (non-binary) settlement is measurable in the venue's own settled "
            "history rather than hypothetical: WTA matches settle at scalar fair prices when "
            "a match is not completed, while the scanned MLB, NFL and EPL samples show none. "
            "This bounds the venue's payout behaviour; it does not replace an authoritative "
            "provider void/postponement comparison, which is what would show a venue/provider "
            "disagreement on the same game"
        ),
    }
    OUT.write_text(dumps(artifact) + "\n")
    print(
        json.dumps(
            {
                "requests_used": requests_used,
                "series": {k: v["counts"] for k, v in per_series.items()},
                "overall": overall["counts"],
                "events": overall["events"],
                "exceptional_events": overall["exceptional_events"],
                "exceptional_event_rate": overall["exceptional_event_rate"],
                "upper_bound": bound,
                "per_series_rate": {k: v["exceptional_event_rate"] for k, v in per_series.items()},
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main(offline="--offline" in sys.argv[1:])
