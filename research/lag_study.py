"""Reference-lag study ``lag-study-v1``: pre-registered in ``docs/LAG_STUDY.md``.

    python research/lag_study.py [--out data/derived/lag_study.json]

Read-only: it reuses the ``clv-v1`` candidate report and the ``clv-trades-v1`` trade report
and reads ``observations.quote_age_seconds`` (the Pinnacle reference age) of each entry
observation. No provider requests, no writes except ``--out``.

Item 3 (edge-size cap) and item 6 (reference age at entry) are evaluated by the fixed rules
in the pre-registration; the verdicts are mechanical so they cannot be tuned after looking.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

STUDY_VERSION = "lag-study-v1"
ALT_FIX_AT = datetime.fromisoformat("2026-11-15T00:22:00+00:00")
MIN_EVENTS = 10
EDGE_BUCKETS = ((0.0, 0.02), (0.02, 0.04), (0.04, 0.08), (0.08, math.inf))
EDGE_CAP_CANDIDATES = (0.04, 0.08)  # lowest qualifying boundary wins
AGE_BUCKETS = ((0.0, 30.0), (30.0, 60.0), (60.0, 120.0 + 1e-9))
AGE_LIMIT_CANDIDATES = (60.0, 30.0)  # loosest qualifying limit wins


def clustered(items: list[dict], key: str = "net_clv") -> dict[str, Any]:
    """Mean of per-event means and its standard error across events."""

    by_event: dict[str, list[float]] = defaultdict(list)
    for item in items:
        if item.get(key) is not None:
            by_event[item["event_id"]].append(float(item[key]))
    means = [statistics.mean(v) for v in by_event.values()]
    return {
        "items": sum(len(v) for v in by_event.values()),
        "events": len(means),
        "mean_by_event": statistics.mean(means) if means else None,
        "standard_error": statistics.stdev(means) / math.sqrt(len(means))
        if len(means) > 1
        else None,
    }


def bucket_label(low: float, high: float, unit: str) -> str:
    scale = 100 if unit == "c" else 1
    top = "inf" if math.isinf(high) else f"{high * scale:g}"
    return f"[{low * scale:g}, {top}){unit}"


def by_bucket(items: list[dict], key: str, buckets, unit: str) -> dict[str, Any]:
    return {
        bucket_label(low, high, unit): clustered(
            [i for i in items if i.get(key) is not None and low <= i[key] < high]
        )
        for low, high in buckets
    }


def split_rule(below: dict, above: dict) -> dict[str, Any]:
    """The pre-registered test: ``above`` (the group a filter would drop) must have
    ≥ MIN_EVENTS events (and ``below`` too), a negative mean, and sit ≥ 2 SE below."""

    checks: dict[str, Any] = {
        "above_events": above["events"],
        "below_events": below["events"],
        "above_mean": above["mean_by_event"],
        "below_mean": below["mean_by_event"],
    }
    enough = above["events"] >= MIN_EVENTS and below["events"] >= MIN_EVENTS
    ses = (above["standard_error"], below["standard_error"])
    if not enough or None in ses or above["mean_by_event"] is None:
        return {**checks, "qualifies": False, "why": "fewer than 10 events on a side"}
    se = math.sqrt(ses[0] ** 2 + ses[1] ** 2)
    difference = above["mean_by_event"] - below["mean_by_event"]
    checks.update(difference=difference, difference_se=se, z=difference / se if se else None)
    if above["mean_by_event"] >= 0:
        return {**checks, "qualifies": False, "why": "dropped group's mean is not below zero"}
    if difference > -2 * se:
        return {**checks, "qualifies": False, "why": "not below the kept group by 2 SE"}
    return {**checks, "qualifies": True, "why": "all three conditions met"}


def edge_cap_verdict(items: list[dict]) -> dict[str, Any]:
    tests = {}
    for boundary in EDGE_CAP_CANDIDATES:
        above = clustered([i for i in items if i["raw_edge"] >= boundary])
        below = clustered([i for i in items if i["raw_edge"] < boundary])
        tests[f"cap_at_{boundary * 100:g}c"] = split_rule(below, above)
    chosen = next((name for name, t in tests.items() if t["qualifies"]), None)
    return {"tests": tests, "decision": chosen or "no cap"}


def age_limit_verdict(items: list[dict]) -> dict[str, Any]:
    aged = [i for i in items if i.get("reference_age") is not None]
    tests = {}
    for limit in AGE_LIMIT_CANDIDATES:
        above = clustered([i for i in aged if i["reference_age"] >= limit])
        below = clustered([i for i in aged if i["reference_age"] < limit])
        tests[f"limit_{limit:g}s"] = split_rule(below, above)
    chosen = next((name for name, t in tests.items() if t["qualifies"]), None)
    return {"tests": tests, "decision": chosen or "keep 120s"}


def eligible(item: dict) -> bool:
    """Primary population: closed, and not an alternate line entered before the fix."""

    if item.get("status") != "closed" or item.get("net_clv") is None:
        return False
    entered = datetime.fromisoformat(item["entry_observed_at"])
    return item.get("line_source") == "main" or entered >= ALT_FIX_AT


def prepare(items: list[dict], ages: dict[str, float | None]) -> list[dict]:
    rows = []
    for item in items:
        if not eligible(item):
            continue
        rows.append(
            {
                **item,
                "net_clv": float(item["net_clv"]),
                "raw_edge": float(item["entry_raw_edge"]),
                "reference_age": ages.get(item.get("entry_observation_id") or ""),
                "fair_move": float(item["fair_move"]) if item.get("fair_move") else None,
                "venue_move": float(item["venue_move"]) if item.get("venue_move") else None,
            }
        )
    return rows


def describe(rows: list[dict]) -> dict[str, Any]:
    return {
        "all": clustered(rows),
        "fair_move": clustered(rows, "fair_move"),
        "venue_move": clustered(rows, "venue_move"),
        "by_raw_edge": by_bucket(rows, "raw_edge", EDGE_BUCKETS, "c"),
        "by_reference_age": by_bucket(rows, "reference_age", AGE_BUCKETS, "s"),
        "reference_age_missing": sum(1 for r in rows if r["reference_age"] is None),
    }


def age_distribution(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"observations": 0}
    ordered = sorted(values)

    def q(p: float) -> float:
        return ordered[min(len(ordered) - 1, int(p * len(ordered)))]

    return {
        "observations": len(ordered),
        "p10": q(0.10),
        "p50": q(0.50),
        "p90": q(0.90),
        "share_under_30s": sum(v < 30 for v in ordered) / len(ordered),
        "share_30_60s": sum(30 <= v < 60 for v in ordered) / len(ordered),
        "share_60_120s": sum(60 <= v <= 120 for v in ordered) / len(ordered),
        "share_over_120s": sum(v > 120 for v in ordered) / len(ordered),
    }


# --- I/O -----------------------------------------------------------------------------------


def load(now: datetime) -> tuple[list[dict], list[dict], dict[str, float | None], list[float]]:
    from sqlalchemy import text

    from nfr.persistence import db
    from nfr.services import closing_line

    # lag-study-v1 was pre-registered on clv-v1 (proportional fair). Keep that basis so the
    # study stays reproducible; clv-v2 (robust) results are a separate, later version.
    candidates = closing_line.report(
        now=now, lookback=timedelta(days=60), limit=1_000_000, basis="proportional"
    )
    trades = closing_line.trade_report(now=now)
    ids = {i["entry_observation_id"] for i in candidates["items"] if i.get("entry_observation_id")}
    ids |= {i["entry_observation_id"] for i in trades["items"] if i.get("entry_observation_id")}
    ages: dict[str, float | None] = {}
    read_only = db.engine_for(None).execution_options(**{db.READ_ONLY_OPTION: True})
    with read_only.connect() as connection:
        wanted = sorted(ids)
        for start in range(0, len(wanted), 500):
            chunk = wanted[start : start + 500]
            marks = ", ".join(f":id{k}" for k in range(len(chunk)))
            rows = connection.execute(
                text(
                    "select observation_id, quote_age_seconds from observations "
                    f"where observation_id in ({marks})"
                ),
                {f"id{k}": value for k, value in enumerate(chunk)},
            ).all()
            for observation_id, age in rows:
                ages[observation_id] = float(Decimal(age)) if age is not None else None
        valid_ages = [
            float(Decimal(age))
            for (age,) in connection.execute(
                text(
                    """select quote_age_seconds from observations
                       where data_environment = 'live' and quote_age_seconds is not null
                         and observed_at >= :since and allowances like :valid"""
                ),
                {"since": (now - timedelta(days=2)).isoformat(), "valid": '%"fair_valid":true%'},
            )
        ]
    return candidates["items"], trades["items"], ages, valid_ages


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    now = datetime.now(UTC)
    candidates, trades, ages, valid_ages = load(now)
    primary = prepare(candidates, ages)
    clean_trades = prepare(
        [
            t
            for t in trades
            if t.get("strategy_id") == "ssd-paper-ev" and t.get("entry_audit") == "clean"
        ],
        ages,
    )
    report = {
        "study_version": STUDY_VERSION,
        "generated_at": now.isoformat(),
        "pre_registration": "docs/LAG_STUDY.md",
        "primary_candidates": describe(primary),
        "item3_edge_cap": edge_cap_verdict(primary),
        "item6_reference_age": age_limit_verdict(primary),
        "secondary_clean_paper_trades": describe(clean_trades),
        "reference_age_all_valid_observations_last_2_days": age_distribution(valid_ages),
    }
    text_report = json.dumps(report, indent=2, default=str)
    if args.out:
        args.out.write_text(text_report)
    print(text_report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
