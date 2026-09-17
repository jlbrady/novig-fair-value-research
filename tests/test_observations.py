from copy import deepcopy

import pytest

from nfr.observations import analyze, diagnostic_summary, source_refresh_summary


def row(second, bid="0.40", rid=None):
    stamp = f"2026-09-17T21:00:{second:02d}Z"
    return {
        "timestamp": stamp,
        "decision_id": rid or str(second),
        "kalshi_market_ticker": "TEST",
        "kalshi_contract_side": "yes",
        "best_bid": bid,
        "best_ask": "0.42",
        "available_contracts": "10",
        "book_state": "READY",
        "book_received_timestamp": stamp,
        "market_status": "active",
        "event_status": "OPEN_PREGAME",
        "research_decision": "NO_RESEARCH_CANDIDATE",
        "research_reasons": [],
        "risk_config": {"book_max_age_seconds": "10", "reference_max_age_seconds": "10"},
        "fair_value": {
            "probability": "0.5",
            "valid": True,
            "quotes": [
                {
                    "freshness_basis": "provider_event_refresh",
                    "observed_refresh_timestamp": stamp,
                }
            ],
        },
    }


def test_asof_does_not_backfill_from_later_price():
    report = analyze([row(0), row(6, "0.48")], "2026-09-17T21:00:10Z", (5,))
    marks = report["groups"][0]["markouts"]
    assert marks[0]["asof_id"] == "0"
    assert marks[0]["bid_movement"] == "0.00"
    assert marks[1]["status"] == "CENSORED_CAPTURE_END"


def test_duplicate_ids_and_repeated_states_are_separate_counts():
    first = row(0)
    result = analyze([first, deepcopy(first), row(1)], "2026-09-17T21:00:10Z", (5,))
    assert result["unique_observations"] == 2
    assert result["duplicate_ids"] == 1
    assert result["groups"][0]["consecutive_economic_states"] == 1
    with pytest.raises(ValueError, match="conflicting"):
        analyze([first, row(0, "0.49")], "2026-09-17T21:00:10Z")


def test_stale_book_and_reference_are_not_marked():
    result = analyze([row(0)], "2026-09-17T21:00:30Z", (20,))
    mark = result["groups"][0]["markouts"][0]
    assert mark["bid_movement"] is None
    assert mark["reference_movement"] is None
    later = row(5, "0.48")
    later["book_state"] = "INVALID"
    later["fair_value"]["valid"] = False
    result = analyze([row(0), later], "2026-09-17T21:00:10Z", (5,))
    assert result["groups"][0]["markouts"][0]["bid_movement"] is None
    assert result["groups"][0]["markouts"][0]["reference_movement"] is None


def test_candidate_episodes_do_not_count_every_update():
    rows = [row(i) for i in range(5)]
    for i in (0, 1, 3, 4):
        rows[i]["research_decision"] = "CONDITIONAL_RESEARCH_CANDIDATE"
    result = analyze(rows, "2026-09-17T21:00:10Z", (5,))
    assert result["groups"][0]["candidate_episodes"] == 2


def test_refresh_advances_do_not_imply_price_changes():
    observations = [
        {
            "ticker": "TEST",
            "received_at": f"2026-09-17T21:00:{second:02d}Z",
            "quotes": [
                {
                    "side": "HOME",
                    "raw_odds": "-110",
                    "observed_refresh_timestamp": f"2026-09-17T21:00:{second:02d}Z",
                }
            ],
        }
        for second in (0, 5)
    ]
    result = source_refresh_summary(observations)["TEST"]
    assert result["observed_price_changes"] == 0
    assert result["observed_refresh_advances"] == 1


def test_forward_diagnostic_cannot_cross_scheduled_start():
    r = row(0)
    r["canonical_market"] = {"event": {"scheduled_start": "2026-09-17T21:00:03Z"}}
    mark = analyze([r], "2026-09-17T21:00:10Z", (5,))["groups"][0]["markouts"][0]
    assert mark["bid_movement"] is None
    assert mark["reference_movement"] is None


def test_diagnostic_summary_separates_zero_moves_and_fresh_rows():
    records = [row(0), row(6, "0.48")]
    for record, edge in zip(records, ("0.0023", "-0.05"), strict=True):
        record["conditional_binary_edge"] = edge
        record["conditional_estimated_net_edge"] = "-0.05"
    fresh = analyze(records, "2026-09-17T21:00:10Z", (5,))
    fresh["diagnostics"] = None
    report = diagnostic_summary(records, fresh)
    assert report["rows"] == 2
    assert report["fresh_reference_rows"] == 2
    assert report["stale_reference_rows"] == 0
    assert report["valid_reference_marks"] == 1
    assert report["zero_reference_marks"] == 1
    assert report["nonzero_reference_marks"] == 0
    assert report["max_raw_edge"] == "0.0023"
    assert report["positive_raw_edge_rows"] == 1
    assert report["max_conditional_net_edge"] == "-0.05"

    stale = [row(0), row(6, "0.48")]
    stale[0]["research_reasons"] = ["STALE_OR_INVALID_REFERENCE_TIMING"]
    stale[1]["research_reasons"] = ["STALE_OR_INVALID_REFERENCE_TIMING"]
    assert (
        diagnostic_summary(stale, analyze(stale, "2026-09-17T21:00:10Z", (5,)))[
            "stale_reference_rows"
        ]
        == 2
    )
