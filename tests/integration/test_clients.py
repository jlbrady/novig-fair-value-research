import httpx
import pytest

from nfr.config import Settings
from nfr.kalshi import KalshiClient
from nfr.storage import Store


@pytest.mark.asyncio
async def test_public_discovery_without_credentials(tmp_path):
    def handler(request):
        assert request.method == "GET"
        assert "KALSHI-ACCESS-KEY" not in request.headers
        return httpx.Response(200, json={"markets": [], "cursor": ""})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        c = KalshiClient(http, Settings(), Store(tmp_path))
        assert await c.markets(status="open") == {"markets": [], "cursor": ""}
        assert not hasattr(c, "place_order")
    assert (tmp_path / "raw/kalshi_rest.jsonl").exists()


@pytest.mark.asyncio
async def test_error_capture_and_no_retry(tmp_path):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(429, json={"error": "rate limit"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(RuntimeError):
            await KalshiClient(http, Settings(), Store(tmp_path)).markets()
    assert len(calls) == 1 and (tmp_path / "raw/kalshi_rest.jsonl").exists()
