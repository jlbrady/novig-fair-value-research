from decimal import Decimal

from research.trade_dislocation import analyse, asof_fair, prepare


def row(second, side="no", fair="0.55", stale=False, price_stamp=None):
    stamp = f"2026-09-17T23:00:{second:02d}Z"
    return {
        "timestamp": stamp,
        "kalshi_market_ticker": "TEST",
        "kalshi_contract_side": side,
        "research_reasons": ["STALE_OR_INVALID_REFERENCE_TIMING"] if stale else [],
        "fair_value": {
            "valid": True,
            "probability": fair,
            "quotes": [{"source_timestamp": price_stamp or stamp}],
        },
    }


def trade(second, no_price="0.50", taker="no"):
    return {
        "created_time": f"2026-09-17T23:00:{second:02d}Z",
        "no_price_dollars": no_price,
        "taker_side": taker,
        "count_fp": "10",
    }


def test_asof_fair_never_backfills_and_rejects_stale_rows():
    rows = [row(0), row(5, fair="0.60"), row(9, stale=True)]
    times = [__import__("nfr.domain", fromlist=["utc"]).utc(r["timestamp"]) for r in rows]
    assert (
        asof_fair(
            rows, times, __import__("nfr.domain", fromlist=["utc"]).utc("2026-09-17T23:00:02Z")
        )["fair_value"]["probability"]
        == "0.55"
    )
    assert (
        asof_fair(
            rows, times, __import__("nfr.domain", fromlist=["utc"]).utc("2026-09-17T23:00:10Z")
        )
        is None
    )


def test_prepare_filters_by_ticker_and_side():
    rows = [row(0, side="no"), row(1, side="yes")]
    assert len(prepare(rows, "TEST", "no")) == 1


def test_analyse_uses_only_taker_side_prints_and_computes_edges():
    rows = [row(0, side="no", fair="0.55")]
    trades = [trade(1, no_price="0.50", taker="no"), trade(2, no_price="0.50", taker="yes")]
    result = analyse(rows, trades, "TEST")
    assert result["no"]["prints_with_fresh_reference"] == 1
    assert Decimal(result["no"]["max_edge"]) == Decimal("0.05")
    assert result["no"]["prints_clearing_fee_only"]["0.0175"] == 1


def test_stale_price_clock_reference_is_rejected_even_when_refresh_is_fresh():
    """A reference whose last price change is old must not score against a fresh print."""
    rows = [row(0, side="no", fair="0.55", price_stamp="2026-09-17T22:00:00Z")]
    trades = [trade(1, no_price="0.50", taker="no")]
    result = analyse(rows, trades, "TEST")
    assert result["no"]["prints_with_fresh_reference"] == 0
