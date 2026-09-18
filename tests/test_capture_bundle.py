from research.capture_bundle import response_rows, window_rows


def row(stamp, ticker="T", side="yes", second=0):
    return {
        "timestamp": f"2026-09-18T00:0{second}:00Z",
        "kalshi_market_ticker": ticker,
        "kalshi_contract_side": side,
        "fair_value": {"quotes": []},
        "research_reasons": [],
    }


def test_window_rows_filters_to_the_capture_interval():
    rows = [row(0, second=0), row(0, second=1), row(0, second=2)]
    summary = {"started_at": "2026-09-18T00:00:30Z", "completed_at": "2026-09-18T00:01:30Z"}
    assert len(window_rows(rows, summary)) == 1


def test_response_rows_filters_by_ticker_and_side():
    rows = [row(0, ticker="A", side="yes"), row(0, ticker="A", side="no"), row(0, ticker="B")]
    assert len(response_rows(rows, "A", "yes")) == 1
