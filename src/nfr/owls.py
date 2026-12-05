"""Owls Pinnacle REST recorder. SDK 0.20.0 contract; raw bytes precede SDK parsing."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from time import monotonic_ns

import httpx
from owls_insight.errors import OwlsInsightError
from owls_insight.rest import AsyncRestClient
from pydantic import ValidationError

from nfr.providers import normalize

SUPPORTED_REALTIME_SPORTS = frozenset(
    {"nfl", "mlb", "nba", "ncaab", "nhl", "ncaaf", "soccer", "tennis"}
)
RATE_LIMIT_HEADERS = frozenset(
    {
        "retry-after",
        "x-ratelimit-remaining",
        "x-ratelimit-limit",
        "x-ratelimit-remaining-minute",
        "x-ratelimit-remaining-month",
        "x-ratelimit-limit-minute",
        "x-ratelimit-limit-month",
    }
)


class OwlsInsight:
    def __init__(self, api_key, config, store, transport=None):
        self.api_key, self.config, self.store, self.transport = api_key, config, store, transport
        self.last_provider_events = 0
        self.last_failures: list[dict] = []
        self.last_rate_limit: dict[str, str] = {}
        # The provider's own feed state from the last reply (``meta``), whether or not it was
        # usable: the System page reads it per league (research.board_census.OWLS_FEED).
        self.last_meta: dict = {}
        self.last_usable: bool | None = None
        # Whole-number main pairs of the last read, never given to the pricer: the
        # trade-close ladder's conversion anchors (nfr.providers.normalize push_lines).
        self.last_push_quotes: list = []

    async def record_once(self):
        self.last_rate_limit = {}
        self.last_meta, self.last_usable = {}, None
        self.last_push_quotes = []
        if not self.api_key:
            raise ValueError("OWLS_INSIGHT_API_KEY required")
        if self.config.owls_sport not in SUPPORTED_REALTIME_SPORTS or self.config.bookmakers != (
            "pinnacle",
        ):
            raise ValueError("supported sport and Pinnacle source required")
        start = monotonic_ns()
        capture = {}

        async def retain(response):
            await response.aread()
            received = datetime.now(UTC)
            receipt_ns = monotonic_ns()
            metadata = {
                "status": response.status_code,
                "league": self.config.owls_league
                or self.config.exact_provider_league
                or self.config.league,
                "received_monotonic_ns": receipt_ns,
                "request_duration_ns": receipt_ns - start,
                "route": f"/api/v1/{self.config.owls_sport}/realtime",
                "headers": {
                    k: v for k, v in response.headers.items() if k.lower() in RATE_LIMIT_HEADERS
                },
            }
            self.last_rate_limit = {
                k.lower(): v for k, v in response.headers.items() if k.lower() in RATE_LIMIT_HEADERS
            }
            raw_id = self.store.raw("owls_insight", response.text, received, metadata)
            capture.update(
                received=received,
                receipt_ns=receipt_ns,
                raw_id=raw_id,
                status=response.status_code,
                text=response.text,
            )

        # Dedicated client prevents authorization leaking to another provider.
        async with httpx.AsyncClient(
            timeout=10,
            transport=self.transport,
            headers={"Authorization": f"Bearer {self.api_key}"},
            event_hooks={"response": [retain]},
        ) as http:
            # _client is an SDK injection boundary pinned and exercised offline.
            rest = AsyncRestClient(self.api_key, _client=http, max_retries=0)
            try:
                await rest.get_realtime(
                    self.config.owls_sport,
                    league=self.config.owls_league
                    or self.config.exact_provider_league
                    or self.config.league,
                )
            except (httpx.HTTPError, OwlsInsightError, ValidationError, ValueError, TypeError):
                self.store.append(
                    "normalized/rejections",
                    {
                        "provider": "owls_insight",
                        "raw_payload_id": capture.get("raw_id"),
                        "reason": "HTTP_OR_SDK_RESPONSE_ERROR",
                        "status": capture.get("status"),
                    },
                )
                # SDK errors can contain provider body details. Do not echo them or the key.
                raise RuntimeError(
                    "Owls request/schema failure; raw response retained if received"
                ) from None
        payload = json.loads(capture["text"])
        self.last_provider_events = len(payload.get("data") or [])
        self.last_failures = []
        meta = payload.get("meta") or {}
        fresh = meta.get("freshness") or {}
        age = fresh.get("ageSeconds")
        usable = (
            payload.get("success") is True
            and meta.get("available", True) is True
            and fresh.get("stale") is False
            and type(age) in (int, float)
            and Decimal(str(age)).is_finite()
            and age >= 0
        )
        self.last_meta, self.last_usable = dict(meta), bool(usable)
        if not usable:
            self.store.append(
                "normalized/rejections",
                {
                    "provider": "owls_insight",
                    "raw_payload_id": capture["raw_id"],
                    "reason": "UNAVAILABLE_STALE_OR_MISSING_FRESHNESS",
                    "provider_metadata": meta,
                },
            )
            return []
        push_quotes: list = []
        quotes, failures = normalize(
            payload["data"],
            capture["received"],
            datetime.now(UTC),
            capture["raw_id"],
            self.config,
            provider="owls_insight",
            odds_format="american",
            metadata=meta,
            received_monotonic_ns=capture["receipt_ns"],
            push_lines=push_quotes,
        )
        self.last_failures = list(failures)
        self.last_push_quotes = push_quotes
        for q in quotes:
            self.store.append("normalized/quotes", q)
        for f in failures:
            self.store.append(
                "normalized/rejections",
                {"provider": "owls_insight", "raw_payload_id": capture["raw_id"], **f},
            )
        return quotes
