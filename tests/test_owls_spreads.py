import json
from decimal import Decimal as D
from pathlib import Path

import httpx
import pytest

from nfr.config import Providers, Risk
from nfr.domain import utc
from nfr.fair_value import estimate
from nfr.owls import OwlsInsight
from nfr.providers import american_to_decimal, normalize
from nfr.replay import replay
from nfr.storage import Store

T = utc("2026-09-17T18:00:00Z")


def payload():
    return json.loads(Path("tests/fixtures/owls_response.json").read_text())


def norm(body):
    return normalize(
        body["data"],
        T,
        T,
        "test",
        Providers(markets=("spreads",), rules_confirmed=True),
        provider="owls_insight",
        odds_format="american",
        metadata=body["meta"],
    )


def test_american_conversion():
    assert american_to_decimal(-200) == D("1.5")
    assert american_to_decimal(150) == D("2.5")
    for value in [0, 99, -99, "NaN", "Infinity"]:
        with pytest.raises(ValueError):
            american_to_decimal(value)


def test_home_anchored_spread_and_raw_provenance():
    quotes, failures = norm(payload())
    assert not failures and len(quotes) == 2
    assert all(q.market.strike == D("-3.5") for q in quotes)
    assert quotes[0].raw_odds == D(-180)
    assert quotes[0].provider == "owls_insight"
    assert estimate(quotes, "HOME", T, Risk()).valid


@pytest.mark.parametrize(
    "points,reason",
    [
        ((-3.5, -3.5), "spread sides/strike mismatch"),
        ((-3, 3), "push/split-line model unsupported"),
        ((-3.25, 3.25), "push/split-line model unsupported"),
    ],
)
def test_spread_bad_sign_push_quarter_lines(points, reason):
    body = payload()
    for o, point in zip(body["data"][0]["bookmakers"][0]["markets"][0]["outcomes"], points):
        o["point"] = point
    quotes, failures = norm(body)
    assert not quotes and failures[0]["reason"] == reason


def test_provider_freshness_and_correlated_sharp_sources():
    quotes = norm(payload())[0]
    assert not estimate(
        [q.model_copy(update={"provider_freshness_age_seconds": D(100)}) for q in quotes],
        "HOME",
        T,
        Risk(),
    ).valid
    ps = [q.model_copy(update={"source": "ps3838"}) for q in quotes]
    assert not estimate(quotes + ps, "HOME", T, Risk()).valid


@pytest.mark.asyncio
async def test_sdk_recorder_captures_raw_normalized_and_auth(tmp_path):
    from datetime import UTC, datetime, timedelta

    body = payload()
    now = datetime.now(UTC)
    body["data"][0]["commence_time"] = (now + timedelta(days=3)).isoformat()
    body["data"][0]["bookmakers"][0]["last_update"] = now.isoformat()
    body["data"][0]["bookmakers"][0]["markets"][0]["last_update"] = now.isoformat()

    def handler(request):
        assert request.url.path == "/api/v1/nfl/realtime"
        assert request.headers["Authorization"] == "Bearer TEST_SECRET"
        assert request.url.params["league"] == "NFL"
        assert "TEST_SECRET" not in str(request.url)
        return httpx.Response(200, json=body)

    recorder = OwlsInsight(
        "TEST_SECRET",
        Providers(markets=("spreads",)),
        Store(tmp_path),
        httpx.MockTransport(handler),
    )
    quotes = await recorder.record_once()
    assert len(quotes) == 2
    assert quotes[0].market.event.rules == "UNVERIFIED"
    assert quotes[0].provider_received_monotonic_ns is not None
    raw = (tmp_path / "raw/owls_insight.jsonl").read_text()
    assert "TEST_SECRET" not in raw
    assert "pinnacle-realtime" in raw
    assert (tmp_path / "normalized/quotes.jsonl").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "freshness", [None, {"stale": True, "ageSeconds": 0}, {"stale": False, "ageSeconds": -1}]
)
async def test_stale_metadata_capture_only(tmp_path, freshness):
    body = payload()
    body["meta"]["freshness"] = freshness
    recorder = OwlsInsight(
        "test",
        Providers(markets=("spreads",)),
        Store(tmp_path),
        httpx.MockTransport(lambda _: httpx.Response(200, json=body)),
    )
    assert await recorder.record_once() == []
    assert (tmp_path / "raw/owls_insight.jsonl").exists()
    assert (tmp_path / "normalized/rejections.jsonl").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403, 429, 503])
async def test_error_retention_no_retries(tmp_path, status):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(status, json={"error": "test"}, headers={"Retry-After": "1"})

    recorder = OwlsInsight("test", Providers(), Store(tmp_path), httpx.MockTransport(handler))
    with pytest.raises(RuntimeError, match="Owls request/schema failure"):
        await recorder.record_once()
    assert len(calls) == 1
    assert (tmp_path / "raw/owls_insight.jsonl").exists()


def test_owls_spread_replay():
    records = replay(Path("tests/fixtures/owls_spread_lead_lag.json"))
    assert records[0]["decision"] == "TRADE_CANDIDATE"
    assert records[2]["decision"] == "NO_TRADE"
    assert records[0]["canonical_market"].market_type == "SPREAD"
    assert records[0]["liquidity_metrics"]["near_touch_contracts"] == 10


def test_small_displayed_depth_and_wide_spread_reject(tmp_path):
    body = json.loads(Path("tests/fixtures/owls_spread_lead_lag.json").read_text())
    body["events"][1]["payload"]["msg"]["no_dollars_fp"][0][1] = "1"
    body["events"] = body["events"][:3]
    path = tmp_path / "small.json"
    path.write_text(json.dumps(body))
    records = replay(path)
    assert "DISPLAYED_PARTICIPATION_LIMIT" in records[0]["reasons"]
    assert records[0]["decision"] == "NO_TRADE"
    body["events"][1]["payload"]["msg"]["no_dollars_fp"][0][1] = "10"
    body["ticks"] += [0.505, 0.51, 0.515]
    path.write_text(json.dumps(body))
    assert "SPREAD_TOO_WIDE" in replay(path)[0]["reasons"]


def test_suspended_market_and_unreviewed_rules():
    body = payload()
    body["data"][0]["bookmakers"][0]["markets"][0]["suspended"] = True
    quotes, failures = norm(body)
    assert not quotes and failures[0]["reason"] == "market suspended"


@pytest.mark.asyncio
async def test_malformed_response_retained_before_sdk_validation(tmp_path):
    recorder = OwlsInsight(
        "test",
        Providers(),
        Store(tmp_path),
        httpx.MockTransport(lambda _: httpx.Response(200, json={"data": "bad"})),
    )
    with pytest.raises(RuntimeError):
        await recorder.record_once()
    assert (tmp_path / "raw/owls_insight.jsonl").exists()


def test_event_refresh_evidence_is_retained_separately_from_feed_freshness():
    body = payload()
    observed = {
        "lastUpdate": 123,
        "seenAt": 456,
        "isLive": False,
        "freshness": {"refreshedAt": 456, "refreshedAgeSeconds": 65, "stale": False},
        "status": "scheduled",
    }
    body["data"][0].update(observed)
    quotes, _ = norm(body)
    assert quotes
    assert quotes[0].provider_metadata["event_observation"] == observed
    assert quotes[0].provider_metadata["freshness"] == body["meta"]["freshness"]
