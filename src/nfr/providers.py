from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from time import monotonic_ns
from typing import Protocol

import httpx

from nfr.config import Providers
from nfr.domain import Event, Market, Quote, utc
from nfr.storage import Store


class Provider(Protocol):
    async def record_once(self) -> list[Quote]: ...


def american_to_decimal(value):
    odds = Decimal(str(value))
    if not odds.is_finite() or abs(odds) < 100:
        raise ValueError("invalid American odds")
    return 1 + (odds / 100 if odds > 0 else 100 / -odds)


def normalize(
    payload,
    received,
    processed,
    raw_id,
    config: Providers,
    provider="the_odds_api",
    odds_format="decimal",
    metadata=None,
    received_monotonic_ns=None,
):
    quotes, failures = [], []
    for event in payload:
        try:
            if event["sport_key"] != config.sport_key:
                raise ValueError("unsupported sport")
            if config.exact_provider_league and event.get("league") != config.exact_provider_league:
                raise ValueError("provider league is not exact configured competition")
            canonical = Event(
                sport=config.event_sport,
                league=config.league,
                scheduled_start=utc(event["commence_time"]),
                home_team=event["home_team"],
                away_team=event["away_team"],
                rules=(
                    config.canonical_rules
                    if provider == "the_odds_api" or config.rules_confirmed
                    else "UNVERIFIED"
                ),
            )
            if (
                event.get("isLive") is True
                or event.get("status") in {"live", "finished", "suspended"}
                or event.get("is_live") is True
                or event.get("live") is True
                or canonical.scheduled_start <= received
            ):
                raise ValueError("in-play or started event")
            for book in event["bookmakers"]:
                if book["key"] not in config.bookmakers:
                    continue
                for market in book["markets"]:
                    if (
                        market["key"] not in {"h2h", "spreads", "totals"}
                        or market["key"] not in config.markets
                    ):
                        continue
                    if market.get("suspended") is True:
                        failures.append({"event_id": event["id"], "reason": "market suspended"})
                        continue
                    if market.get("period", "FULL_GAME") != "FULL_GAME" or market.get(
                        "units"
                    ) not in {None, "Regular"}:
                        failures.append(
                            {"event_id": event["id"], "reason": "unsupported period/units"}
                        )
                        continue
                    outcomes = market["outcomes"]
                    total = market["key"] == "totals"
                    names = {o["name"].upper() if total else o["name"] for o in outcomes}
                    expected = (
                        {"OVER", "UNDER"} if total else {canonical.home_team, canonical.away_team}
                    )
                    if len(outcomes) != 2 or names != expected:
                        failures.append(
                            {"event_id": event["id"], "reason": "not exact two-way market"}
                        )
                        continue
                    strike = None
                    if market["key"] == "spreads":
                        points = {o["name"]: Decimal(str(o["point"])) for o in outcomes}
                        strike = points[canonical.home_team]
                        if (
                            not all(v.is_finite() for v in points.values())
                            or strike != -points[canonical.away_team]
                        ):
                            failures.append(
                                {"event_id": event["id"], "reason": "spread sides/strike mismatch"}
                            )
                            continue
                        if abs(strike) % 1 != Decimal(".5"):
                            failures.append(
                                {
                                    "event_id": event["id"],
                                    "reason": "push/split-line model unsupported",
                                }
                            )
                            continue
                    if total:
                        strikes = {Decimal(str(o["point"])) for o in outcomes}
                        if len(strikes) != 1:
                            failures.append(
                                {"event_id": event["id"], "reason": "total strike mismatch"}
                            )
                            continue
                        strike = strikes.pop()
                        if not strike.is_finite() or strike <= 0 or strike % 1 != Decimal(".5"):
                            failures.append(
                                {
                                    "event_id": event["id"],
                                    "reason": "push/split-line model unsupported",
                                }
                            )
                            continue
                    ts = market.get("last_update", book.get("last_update"))
                    pair = [
                        Quote(
                            market=Market(
                                event=canonical,
                                market_type="TOTAL"
                                if total
                                else "SPREAD"
                                if market["key"] == "spreads"
                                else "MONEY",
                                strike=strike,
                            ),
                            provider=provider,
                            provider_market_id=market["key"],
                            provider_outcome_id=str(o["selectionId"])
                            if o.get("selectionId") is not None
                            else None,
                            source=book["key"],
                            provider_event_id=event["id"],
                            side=o["name"].upper()
                            if total
                            else "HOME"
                            if o["name"] == canonical.home_team
                            else "AWAY",
                            odds_decimal=american_to_decimal(o["price"])
                            if odds_format == "american"
                            else o["price"],
                            raw_odds=o["price"],
                            odds_format=odds_format,
                            source_family="pinnacle_ps3838"
                            if book["key"] in {"pinnacle", "ps3838"}
                            else book["key"],
                            provider_freshness_age_seconds=(metadata or {})
                            .get("freshness", {})
                            .get("ageSeconds"),
                            provider_received_monotonic_ns=received_monotonic_ns,
                            provider_metadata={
                                **(metadata or {}),
                                **(
                                    {
                                        "event_observation": {
                                            k: event.get(k)
                                            for k in (
                                                "lastUpdate",
                                                "seenAt",
                                                "isLive",
                                                "freshness",
                                                "status",
                                            )
                                        }
                                    }
                                    if provider == "owls_insight"
                                    else {}
                                ),
                            },
                            observed_refresh_timestamp=(
                                datetime.fromtimestamp(
                                    event["freshness"]["refreshedAt"] / 1000, UTC
                                )
                                if config.event_refresh_policy
                                and type(event.get("freshness", {}).get("refreshedAt"))
                                in (int, float)
                                else None
                            ),
                            freshness_basis="provider_event_refresh"
                            if config.event_refresh_policy
                            else "provider_last_update",
                            source_timestamp=utc(ts) if ts else None,
                            timestamp_kind="provider_market_last_update"
                            if market.get("last_update")
                            else "provider_book_last_update",
                            received_timestamp=received,
                            processed_timestamp=processed,
                            raw_payload_id=raw_id,
                        )
                        for o in outcomes
                    ]
                    quotes.extend(pair)
        except (ValueError, KeyError, TypeError, InvalidOperation) as exc:
            failures.append({"event_id": event.get("id"), "reason": type(exc).__name__})
    return quotes, failures


class OddsAPI:
    def __init__(self, http: httpx.AsyncClient, api_key: str, config: Providers, store: Store):
        self.http, self.api_key, self.config, self.store = http, api_key, config, store

    async def record_once(self):
        if not self.api_key:
            raise ValueError("ODDS_API_KEY required")
        start = monotonic_ns()
        response = await self.http.get(
            f"https://api.the-odds-api.com/v4/sports/{self.config.sport_key}/odds",
            params={
                "apiKey": self.api_key,
                "bookmakers": ",".join(self.config.bookmakers),
                "markets": ",".join(self.config.markets),
                "oddsFormat": "decimal",
            },
        )
        received = datetime.now(UTC)
        # Intentionally omit request URL, containing the secret API key.
        metadata = {
            "status": response.status_code,
            "request_duration_ns": monotonic_ns() - start,
            "usage": {
                k: response.headers[k]
                for k in ["x-requests-used", "x-requests-remaining", "x-requests-last"]
                if k in response.headers
            },
        }
        rid = self.store.raw("the_odds_api", response.text, received, metadata)
        if response.status_code != 200:
            raise RuntimeError(f"Odds API HTTP {response.status_code}; raw response retained")
        quotes, failures = normalize(response.json(), received, datetime.now(UTC), rid, self.config)
        for q in quotes:
            self.store.append("normalized/quotes", q)
        for f in failures:
            self.store.append("normalized/rejections", f)
        return quotes
