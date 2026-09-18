from decimal import Decimal

from research.kalshi_calibration_horizon import bucket_of, horizon_price, metrics


class FakeResponse:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def get(self, url, params=None, timeout=None):
        self.requests.append(params)
        return self.responses.pop(0)


class FakeStore:
    def __init__(self):
        self.rows = []

    def append(self, stream, value):
        self.rows.append((stream, value))


def test_bucket_boundaries():
    assert bucket_of(Decimal("0.05")) == "0.00-0.10"
    assert bucket_of(Decimal("0.10")) == "0.10-0.25"
    assert bucket_of(Decimal("0.50")) == "0.50-0.75"
    assert bucket_of(Decimal("0.99")) == "0.90-1.00"


def test_metrics_reports_calibration_and_brier():
    rows = [(Decimal("0.10"), 0.0), (Decimal("0.90"), 1.0), (Decimal("0.50"), 0.0)]
    result = metrics(rows)
    assert result["markets"] == 3
    assert result["base_rate"] == 0.3333
    assert result["buckets"]["0.90-1.00"]["outcome_rate"] == 1.0
    assert 0 < result["brier"] < 0.25


def test_horizon_price_takes_the_latest_trade_before_the_horizon():
    store = FakeStore()
    client = FakeClient(
        [
            FakeResponse(
                200,
                {
                    "trades": [
                        {"created_time": "2026-09-17T22:00:00Z", "no_price_dollars": "0.40"},
                        {"created_time": "2026-09-17T23:00:00Z", "no_price_dollars": "0.60"},
                    ]
                },
            )
        ]
    )
    market = {"ticker": "T", "close_time": "2026-09-18T00:00:00Z"}
    price, stamp = horizon_price(client, market, store)
    # Average of the most recent prints at or before the horizon: (0.40 + 0.60) / 2.
    assert price == Decimal("0.50")
    assert stamp == "2026-09-17T23:00:00Z"
    assert client.requests[0]["max_ts"] == int(
        __import__("datetime")
        .datetime(2026, 9, 17, 23, 0, tzinfo=__import__("datetime").UTC)
        .timestamp()
    )


def test_horizon_price_reports_missing_trades():
    store = FakeStore()
    client = FakeClient([FakeResponse(200, {"trades": []})])
    price, detail = horizon_price(
        client, {"ticker": "T", "close_time": "2026-09-18T00:00:00Z"}, store
    )
    assert price is None
    assert detail == "no trade before horizon"
