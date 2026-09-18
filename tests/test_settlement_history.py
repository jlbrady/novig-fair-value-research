"""Classification and aggregation tests for settled-history evidence. No network."""

import json
from decimal import Decimal

from research.settlement_history import (
    BINARY_VALUES,
    classify,
    saved_pages,
    summarize,
    upper_bound,
)


def market(result, value, status="finalized", event="EV-1", expiration="Team"):
    return {
        "ticker": f"T-{result}-{value}",
        "event_ticker": event,
        "status": status,
        "result": result,
        "settlement_value_dollars": value,
        "expiration_value": expiration,
    }


def test_full_binary_payouts_are_binary():
    assert classify(market("yes", "1.0000")) == "BINARY"
    assert classify(market("no", "0.0000")) == "BINARY"
    assert BINARY_VALUES == {Decimal(0), Decimal(1)}


def test_scalar_fair_price_settlement_is_exceptional():
    assert classify(market("scalar", "0.8200")) == "EXCEPTIONAL"
    assert classify(market("scalar", "0.1800")) == "EXCEPTIONAL"


def test_spread_push_is_exceptional_because_it_is_not_binary():
    assert classify(market("yes", "0.5000")) == "EXCEPTIONAL"


def test_missing_expiration_value_is_not_itself_an_exception():
    assert classify(market("yes", "1.0000", expiration="")) == "BINARY"


def test_unfinalized_or_unreadable_markets_are_not_counted_as_exceptions():
    assert classify(market("yes", "1.0000", status="active")) == "UNSETTLED"
    assert classify(market("", "1.0000")) == "EXCEPTIONAL"
    assert classify(market("yes", None)) == "UNREADABLE_PAYOUT"


def test_aggregation_counts_events_not_markets():
    rows = [
        market("scalar", "0.5600", event="EV-A"),
        market("scalar", "0.4400", event="EV-A"),
        market("yes", "1.0000", event="EV-B"),
        market("no", "0.0000", event="EV-B"),
    ]
    summary = summarize(rows)
    assert summary["events"] == 2
    assert summary["exceptional_events"] == 1
    assert summary["exceptional_event_rate"] == "0.5"
    assert summary["counts"]["EXCEPTIONAL"] == 2


def test_rule_of_three_bound_matches_formula():
    bound = upper_bound(100)
    assert 0.029 < float(bound["bound"]) < 0.030
    assert upper_bound(0) is None


def test_saved_pages_rebuild_the_per_series_sample_offline(tmp_path):
    """The measured settlement rate must be re-derivable from bytes kept on disk.

    The script originally parsed live responses without persisting them, so a load-bearing
    claim (WTA scalar settlements, 4 of 100 events) had no reproduction path. Pages are now
    grouped by the series recorded at fetch time rather than by a ticker-prefix guess.
    """
    root = tmp_path / "data"
    (root / "raw").mkdir(parents=True)
    records = [
        {
            "provider": "kalshi_rest",
            "payload": json.dumps({"markets": [market("scalar", "0.8200")], "cursor": ""}),
            "received_timestamp": "2026-09-18T00:00:00+00:00",
            "metadata": {
                "route": "/historical/markets",
                "status": 200,
                "purpose": "settlement_history",
                "series_ticker": "KXWTAMATCH",
            },
        },
        {
            "provider": "kalshi_rest",
            "payload": json.dumps({"markets": [market("yes", "1.0000")], "cursor": ""}),
            "received_timestamp": "2026-09-18T00:00:01+00:00",
            "metadata": {
                "route": "/historical/markets",
                "status": 200,
                "purpose": "settlement_history",
                "series_ticker": "KXMLBGAME",
            },
        },
        {
            "provider": "kalshi_rest",
            "payload": json.dumps({"market_settled_ts": "2026-07-19T00:00:00Z"}),
            "received_timestamp": "2026-09-18T00:00:02+00:00",
            "metadata": {
                "route": "/historical/cutoff",
                "status": 200,
                "purpose": "settlement_history",
            },
        },
        # a failed page and an unrelated purpose must both be ignored
        {
            "provider": "kalshi_rest",
            "payload": json.dumps({"markets": [market("scalar", "0.5000")]}),
            "received_timestamp": "2026-09-18T00:00:03+00:00",
            "metadata": {
                "route": "/historical/markets",
                "status": 429,
                "purpose": "settlement_history",
                "series_ticker": "KXWTAMATCH",
            },
        },
        {
            "provider": "kalshi_rest",
            "payload": json.dumps({"markets": [market("scalar", "0.5000")]}),
            "received_timestamp": "2026-09-18T00:00:04+00:00",
            "metadata": {
                "route": "/historical/markets",
                "status": 200,
                "purpose": "family_screen",
                "series_ticker": "KXWTAMATCH",
            },
        },
    ]
    (root / "raw" / "kalshi_rest.jsonl").write_text("\n".join(json.dumps(r) for r in records))

    by_series, cutoff = saved_pages(root)
    assert set(by_series) == {"KXWTAMATCH", "KXMLBGAME"}
    assert len(by_series["KXWTAMATCH"]) == 1
    assert cutoff == {"market_settled_ts": "2026-07-19T00:00:00Z"}
