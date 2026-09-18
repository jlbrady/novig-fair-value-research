from research.market_liquidity import summarize


def trade(count, price="0.5000", side="yes", created="2026-09-17T23:00:00Z", block=False):
    return {
        "count_fp": count,
        "no_price_dollars": price,
        "taker_side": side,
        "created_time": created,
        "is_block_trade": block,
    }


def test_summarize_reports_size_distribution_and_price_range():
    result = summarize(
        [
            trade("10"),
            trade("20", price="0.5100", side="no"),
            trade("1000", price="0.5100"),
            trade("5000", price="0.4900", block=True),
        ]
    )
    assert result["trades"] == 4
    assert result["contracts"] == "6030"
    assert result["max_contracts"] == "5000"
    assert result["p90_contracts"] == "5000"
    assert result["block_trades"] == 1
    assert result["distinct_no_prices"] == ["0.4900", "0.5000", "0.5100"]
    assert result["taker_sides"] == ["no", "yes"]
    assert result["first_trade"].startswith("2026-09-17T23:00")


def test_summarize_handles_no_trades():
    assert summarize([]) == {"trades": 0}
