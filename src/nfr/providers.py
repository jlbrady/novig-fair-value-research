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


def _odds_value(price, odds_format):
    return american_to_decimal(price) if odds_format == "american" else Decimal(str(price))


def _alternate_points(outcome):
    """Map provider alternate point -> raw price, discarding malformed entries."""
    points = {}
    for alt in outcome.get("alternateLines") or []:
        try:
            point = Decimal(str(alt["point"]))
        except (KeyError, TypeError, InvalidOperation):
            continue
        if point.is_finite():
            points[point] = alt.get("price")
    return points


def alternate_line_pairings(market_type, outcomes, main_strike, canonical):
    """Two-way alternate lines at sustained half-point strikes.

    A sharp book migrates its main line as a game approaches, so the strike a Kalshi
    contract names often disappears from the main line and remains quoted only as an
    alternate line. Only mirrored pairings (home ``-p`` against away ``+p``, or an
    identical total point on both sides) at half-point strikes are emitted, so the
    pairing rule that guards the main line applies unchanged. Each pairing is returned
    whole: a line quoted on one side only is not a market. The provider supplies no
    per-line timestamp, so alternates carry the market-level clock.
    """
    pairings, first_points, second_points = [], {}, {}
    if market_type == "TOTAL":
        sides = {o["name"].upper(): o for o in outcomes}
        first, second = sides["OVER"], sides["UNDER"]
        first_points, second_points = _alternate_points(first), _alternate_points(second)
        candidates = [(p, p) for p in sorted(first_points.keys() & second_points.keys())]
    else:
        first = next(o for o in outcomes if o["name"] == canonical.home_team)
        second = next(o for o in outcomes if o["name"] == canonical.away_team)
        first_points, second_points = _alternate_points(first), _alternate_points(second)
        candidates = [(p, -p) for p in sorted(first_points) if -p in second_points]
    for first_point, second_point in candidates:
        if abs(first_point) % 1 != Decimal(".5") or first_point == main_strike:
            continue
        if market_type == "TOTAL" and first_point <= 0:
            continue
        # Both sides carry the home-anchored strike, exactly as the main pair does.
        pairings.append(
            [
                (first, first_point, first_points[first_point]),
                (second, first_point, second_points[second_point]),
            ]
        )
    return pairings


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
                    # A push-capable main line suppresses only its own main pair: the same
                    # market's half-point alternate lines stay usable when they exist.
                    main_supported = True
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
                        main_supported = abs(strike) % 1 == Decimal(".5")
                    if total:
                        strikes = {Decimal(str(o["point"])) for o in outcomes}
                        if len(strikes) != 1:
                            failures.append(
                                {"event_id": event["id"], "reason": "total strike mismatch"}
                            )
                            continue
                        strike = strikes.pop()
                        main_supported = (
                            strike.is_finite() and strike > 0 and strike % 1 == Decimal(".5")
                        )
                    market_type = (
                        "TOTAL" if total else "SPREAD" if market["key"] == "spreads" else "MONEY"
                    )
                    ts = market.get("last_update", book.get("last_update"))
                    base_metadata = {**(metadata or {})}
                    if provider == "owls_insight":
                        base_metadata["event_observation"] = {
                            k: event.get(k)
                            for k in ("lastUpdate", "seenAt", "isLive", "freshness", "status")
                        }
                    # (outcome, strike, raw price, line source); alternate lines are a
                    # bounded set of adjacent strikes, never a substitute for the main line.
                    lines = (
                        [(o, strike, o["price"], "main") for o in outcomes]
                        if main_supported
                        else []
                    )
                    if market_type != "MONEY":
                        for pairing in alternate_line_pairings(
                            market_type, outcomes, strike, canonical
                        ):
                            try:
                                for _, _, alt_price in pairing:
                                    _odds_value(alt_price, odds_format)
                            except (ValueError, TypeError, InvalidOperation):
                                # A line is a market only when both sides quote it.
                                continue
                            lines.extend(
                                (o, alt_strike, alt_price, "alternate")
                                for o, alt_strike, alt_price in pairing
                            )
                    if not lines:
                        failures.append(
                            {
                                "event_id": event["id"],
                                "reason": "push/split-line model unsupported",
                            }
                        )
                        continue
                    pair = []
                    for o, line_strike, raw_price, line_source in lines:
                        try:
                            odds_decimal = _odds_value(raw_price, odds_format)
                        except (ValueError, TypeError, InvalidOperation):
                            if line_source == "main":
                                raise
                            continue
                        pair.append(
                            Quote(
                                market=Market(
                                    event=canonical, market_type=market_type, strike=line_strike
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
                                odds_decimal=odds_decimal,
                                raw_odds=raw_price,
                                odds_format=odds_format,
                                source_family="pinnacle_ps3838"
                                if book["key"] in {"pinnacle", "ps3838"}
                                else book["key"],
                                provider_freshness_age_seconds=(metadata or {})
                                .get("freshness", {})
                                .get("ageSeconds"),
                                provider_received_monotonic_ns=received_monotonic_ns,
                                provider_metadata={
                                    **base_metadata,
                                    "line_source": line_source,
                                    "main_line": str(strike),
                                    "main_line_supported": main_supported,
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
                        )
                    quotes.extend(pair)
        except (ValueError, KeyError, TypeError, InvalidOperation) as exc:
            failures.append({"event_id": event.get("id"), "reason": str(exc) or type(exc).__name__})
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
