"""Receipt-time diagnostic markouts. These are neither fills nor independent trials."""

from bisect import bisect_right
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from nfr.domain import utc
from nfr.storage import dumps


def economic_state(record):
    """Ignore repeated timestamps/age increments; retain prices, capacity and gates."""
    return dumps(
        {
            key: record.get(key)
            for key in (
                "best_bid",
                "best_ask",
                "available_contracts",
                "book_state",
                "market_status",
                "event_status",
                "research_decision",
                "research_reasons",
                "conditional_estimated_net_edge",
                "fee_per_contract",
                "strategy_config",
                "mapping",
                "risk_config",
            )
        }
        | {"reference_probability": record["fair_value"]["probability"]}
    )


def analyze(records, capture_end, horizons=(1, 5, 30, 60, 300)):
    """Deduplicate IDs, cluster consecutive states, and evaluate observed as-of prices.

    A target uses only records received at/before that target. Targets beyond the
    capture are censored. Stale/invalid books never supply a mark; stale references
    never supply reference marks. No interpolation, future backfill or fill claim.
    """
    end = utc(capture_end)
    unique = {}
    duplicates = 0
    for record in records:
        rid = record["decision_id"]
        if rid in unique:
            if dumps(record) != dumps(unique[rid]):
                raise ValueError("conflicting records share decision ID")
            duplicates += 1
        else:
            unique[rid] = record
    groups = defaultdict(list)
    for record in unique.values():
        if utc(record["timestamp"]) > end:
            raise ValueError("record exceeds capture end")
        groups[(record["kalshi_market_ticker"], record["kalshi_contract_side"])].append(record)
    results = []
    for (ticker, side), rows in sorted(groups.items()):
        rows.sort(key=lambda r: (utc(r["timestamp"]), r["decision_id"]))
        times = [utc(r["timestamp"]) for r in rows]
        starts = [
            i
            for i, row in enumerate(rows)
            if i == 0 or economic_state(row) != economic_state(rows[i - 1])
        ]
        marks = []
        for i in starts:
            origin = rows[i]
            for horizon in horizons:
                target = times[i] + timedelta(seconds=horizon)
                mark = {
                    "origin_id": origin["decision_id"],
                    "horizon_seconds": horizon,
                    "target": target.isoformat(),
                    "bid_movement": None,
                    "reference_movement": None,
                    "status": "CENSORED_CAPTURE_END",
                }
                if target <= end:
                    future = rows[bisect_right(times, target) - 1]
                    mark["asof_id"] = future["decision_id"]
                    mark["status"] = "OBSERVED_ASOF"

                    def ready_book(r, at):
                        received = r.get("book_received_timestamp")
                        age = (at - utc(received)).total_seconds() if received else -1
                        return (
                            r["book_state"] == "READY"
                            and r["market_status"] == "active"
                            and r["event_status"] == "OPEN_PREGAME"
                            and received
                            and 0 <= age <= float(r["risk_config"]["book_max_age_seconds"])
                        )

                    if (
                        ready_book(origin, times[i])
                        and ready_book(future, target)
                        and origin["best_bid"] is not None
                        and future["best_bid"] is not None
                    ):
                        mark["bid_movement"] = str(
                            Decimal(future["best_bid"]) - Decimal(origin["best_bid"])
                        )

                    def ready_reference(r, at):
                        fair = r["fair_value"]
                        if not fair["valid"] or not fair["quotes"]:
                            return False
                        limit = float(r["risk_config"]["reference_max_age_seconds"])
                        for q in fair["quotes"]:
                            stamp = (
                                q.get("observed_refresh_timestamp")
                                if q.get("freshness_basis") == "provider_event_refresh"
                                else q.get("source_timestamp")
                            )
                            if stamp is None or not 0 <= (at - utc(stamp)).total_seconds() <= limit:
                                return False
                        return True

                    if ready_reference(origin, times[i]) and ready_reference(future, target):
                        mark["reference_movement"] = str(
                            Decimal(future["fair_value"]["probability"])
                            - Decimal(origin["fair_value"]["probability"])
                        )
                marks.append(mark)
        episodes = sum(
            row["research_decision"] == "CONDITIONAL_RESEARCH_CANDIDATE"
            and (i == 0 or rows[i - 1]["research_decision"] != "CONDITIONAL_RESEARCH_CANDIDATE")
            for i, row in enumerate(rows)
        )
        results.append(
            {
                "ticker": ticker,
                "contract_side": side,
                "observations": len(rows),
                "consecutive_economic_states": len(starts),
                "candidate_episodes": episodes,
                "markouts": marks,
            }
        )
    return {
        "unique_observations": len(unique),
        "duplicate_ids": duplicates,
        "capture_end": end.isoformat(),
        "groups": results,
        "interpretation": "consecutive states are correlated; bid changes are diagnostics, not execution P&L",
    }
