"""Classification and aggregation tests for settled-history evidence. No network."""

from decimal import Decimal

from research.settlement_history import (
    BINARY_VALUES,
    classify,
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
