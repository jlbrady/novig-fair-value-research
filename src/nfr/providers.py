from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from itertools import pairwise
from time import monotonic_ns
from typing import Protocol

import httpx

from nfr.config import Providers
from nfr.domain import Event, Market, Quote, utc
from nfr.storage import Store
from nfr.three_way import PROVIDER_DRAW_NAME, is_three_way_league


class Provider(Protocol):
    async def record_once(self) -> list[Quote]: ...


def american_to_decimal(value):
    odds = Decimal(str(value))
    if not odds.is_finite() or abs(odds) < 100:
        raise ValueError("invalid American odds")
    return 1 + (odds / 100 if odds > 0 else 100 / -odds)


def _odds_value(price, odds_format):
    return american_to_decimal(price) if odds_format == "american" else Decimal(str(price))


# An alternate line counts as quoted only if the provider saw it within this many seconds
# of the market's own last sighting. Pinnacle drops alternates as its main line moves, but
# the feed keeps the last price it saw for each point with that point's `last_seen`; a line
# withdrawn hours ago would otherwise price a Kalshi strike from a stale number.
ALT_LINE_MAX_LAG_SECONDS = 60


def _seen(value):
    try:
        return utc(value) if value else None
    except (TypeError, ValueError):
        return None


# A ladder published without per-line sightings (Owls soccer, 2026-11: 0 of ~87k alternates
# carried ``last_seen``) is current only if it was generated with the current main line:
# contiguous quarter-goal steps around it, at most this far away.
UNSIGHTED_LADDER_STEP = Decimal("0.25")
UNSIGHTED_LADDER_MAX_DISTANCE = Decimal(1)


def _unsighted_ladder(outcome):
    """Alternate point -> price for a ladder with no per-line sightings, or ``{}``.

    A withdrawn alternate (the 2026-11-15 defect) is a point the feed kept after the main line
    moved away; it cannot sit inside a contiguous quarter-step window around the *current* main
    line. So the whole ladder is kept only when, together with the main point, it is exactly
    such a window within ``UNSIGHTED_LADDER_MAX_DISTANCE``, and its half-point (binary) lines
    are priced monotonically (a more generous line is never less likely). On 2026-11-17/18 ~91%
    of soccer ladders passed; anything else is dropped whole.
    """
    try:
        main = Decimal(str(outcome["point"]))
        ladder = sorted(
            [(Decimal(str(alt["point"])), alt.get("price")) for alt in outcome["alternateLines"]]
            + [(main, outcome.get("price"))]
        )
        decimal_odds = {
            point: american_to_decimal(price)
            for point, price in ladder
            # abs(): Decimal keeps the sign on remainders (-1.5 % 1 == -0.5).
            if abs(point) % 1 == Decimal(".5")
        }
    except (KeyError, TypeError, ValueError, InvalidOperation):
        return {}
    points = [point for point, _ in ladder]
    if any(b - a != UNSIGHTED_LADDER_STEP for a, b in pairwise(points)):
        return {}
    if any(abs(point - main) > UNSIGHTED_LADDER_MAX_DISTANCE for point in points):
        return {}
    # Implied probability along the half-point lines: rises with the point for a handicap or
    # an Under, falls for an Over.
    implied = [1 / decimal_odds[point] for point in sorted(decimal_odds)]
    rising = str(outcome.get("name", "")).upper() != "OVER"
    pairs = list(pairwise(implied))
    if not all((b >= a) if rising else (b <= a) for a, b in pairs):
        return {}
    return {point: price for point, price in ladder if point != main}


def _alternate_points(outcome, reference=None):
    """Map provider alternate point -> raw price, discarding malformed or withdrawn entries.

    `reference` is the market's latest sighting. When it is known, a point is kept only if
    its own `last_seen` is within ALT_LINE_MAX_LAG_SECONDS of it; a point with no
    `last_seen` is then unverifiable and dropped, unless *no* alternate of the outcome carries
    one: such a feed is checked as a whole ladder (`_unsighted_ladder`). Without a reference
    every well-formed point is kept.
    """
    alternates = outcome.get("alternateLines") or []
    if (
        reference is not None
        and alternates
        and not any(isinstance(alt, dict) and alt.get("last_seen") for alt in alternates)
    ):
        return _unsighted_ladder(outcome)
    points = {}
    for alt in alternates:
        try:
            point = Decimal(str(alt["point"]))
        except (KeyError, TypeError, InvalidOperation):
            continue
        if not point.is_finite():
            continue
        if reference is not None:
            seen = _seen(alt.get("last_seen"))
            if seen is None or (reference - seen).total_seconds() > ALT_LINE_MAX_LAG_SECONDS:
                continue
        points[point] = alt.get("price")
    return points


def alternate_reference(market, outcomes):
    """Latest provider sighting for a market: its `last_seen`, else the newest alternate's."""
    seen = _seen(market.get("last_seen"))
    if seen is not None:
        return seen
    sightings = [
        s
        for o in outcomes
        for alt in o.get("alternateLines") or []
        if (s := _seen(alt.get("last_seen"))) is not None
    ]
    return max(sightings) if sightings else None


def alternate_line_pairings(
    market_type, outcomes, main_strike, canonical, reference=None, *, whole=False
):
    """Two-way alternate lines at sustained half-point strikes (``whole``: whole-number ones).

    A sharp book migrates its main line as a game approaches, so the strike a Kalshi
    contract names often disappears from the main line and remains quoted only as an
    alternate line. Only mirrored pairings (home ``-p`` against away ``+p``, or an
    identical total point on both sides) at half-point strikes are emitted, so the
    pairing rule that guards the main line applies unchanged. Each pairing is returned
    whole: a line quoted on one side only is not a market. Points the provider has not
    seen alongside the market (see `_alternate_points`) are withdrawn lines and excluded.
    Kept alternates carry the market-level clock. ``whole=True`` returns the whole-number
    (push-capable) alternates instead, under the same rules: never priced against a Kalshi
    contract, only a ProphetX whole-number line and the trade-close ladder use them.
    """
    pairings, first_points, second_points = [], {}, {}
    if market_type == "TOTAL":
        sides = {o["name"].upper(): o for o in outcomes}
        first, second = sides["OVER"], sides["UNDER"]
        first_points = _alternate_points(first, reference)
        second_points = _alternate_points(second, reference)
        candidates = [(p, p) for p in sorted(first_points.keys() & second_points.keys())]
    else:
        first = next(o for o in outcomes if o["name"] == canonical.home_team)
        second = next(o for o in outcomes if o["name"] == canonical.away_team)
        first_points = _alternate_points(first, reference)
        second_points = _alternate_points(second, reference)
        candidates = [(p, -p) for p in sorted(first_points) if -p in second_points]
    for first_point, second_point in candidates:
        if first_point == main_strike:
            continue
        wanted = first_point % 1 == 0 if whole else abs(first_point) % 1 == Decimal(".5")
        if not wanted:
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
    push_lines=None,
):
    """Provider events -> two-sided quotes the pricer may use, and rejection reasons.

    ``push_lines``: when a list is given, the whole-number (push-capable) pairs that are never
    quoted to the pricer are appended to it instead of being dropped, marked ``push_line``: a
    whole-number main line (``line_source`` "main") and the whole-number alternates kept by
    the alternate-line rules (``line_source`` "alternate"). Their de-vigged price is "wins,
    given no push". Read by the trade-close ladder (``nfr.trade_close``) and by ProphetX
    whole-number lines (``research.venue_census``); the returned quotes and failures are
    identical either way.
    """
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
                    # Soccer 1X2 (nfr.three_way): exactly home, away and the draw, all on the
                    # regulation result. Anywhere else a moneyline must be exactly two-way.
                    three_way = market["key"] == "h2h" and is_three_way_league(config.league)
                    names = {o["name"].upper() if total else o["name"] for o in outcomes}
                    expected = (
                        {"OVER", "UNDER"}
                        if total
                        else {canonical.home_team, canonical.away_team, PROVIDER_DRAW_NAME}
                        if three_way
                        else {canonical.home_team, canonical.away_team}
                    )
                    if len(outcomes) != len(expected) or names != expected:
                        failures.append(
                            {
                                "event_id": event["id"],
                                "reason": "not exact three-way market"
                                if three_way
                                else "not exact two-way market",
                            }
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
                            market_type,
                            outcomes,
                            strike,
                            canonical,
                            alternate_reference(market, outcomes),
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
                    push = []
                    if push_lines is not None and market_type != "MONEY":
                        if (
                            not main_supported
                            and strike is not None
                            and strike.is_finite()
                            and strike % 1 == 0
                        ):
                            push = [(o, strike, o["price"], "push") for o in outcomes]
                        for pairing in alternate_line_pairings(
                            market_type,
                            outcomes,
                            strike,
                            canonical,
                            alternate_reference(market, outcomes),
                            whole=True,
                        ):
                            push.extend(
                                (o, alt_strike, alt_price, "push_alternate")
                                for o, alt_strike, alt_price in pairing
                            )
                    if not lines:
                        failures.append(
                            {
                                "event_id": event["id"],
                                "reason": "push/split-line model unsupported",
                            }
                        )
                        if not push:
                            continue
                    pair, push_groups, broken = [], defaultdict(list), set()
                    for o, line_strike, raw_price, line_source in lines + push:
                        is_push = line_source in {"push", "push_alternate"}
                        try:
                            odds_decimal = _odds_value(raw_price, odds_format)
                        except (ValueError, TypeError, InvalidOperation):
                            if is_push:
                                broken.add(line_strike)  # a line is a market only two-sided
                                continue
                            if line_source == "main":
                                raise
                            continue
                        target = push_groups[line_strike] if is_push else pair
                        target.append(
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
                                else "AWAY"
                                if o["name"] == canonical.away_team
                                else "DRAW",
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
                                    "line_source": {
                                        "push": "main",
                                        "push_alternate": "alternate",
                                    }.get(line_source, line_source),
                                    "main_line": str(strike),
                                    "main_line_supported": main_supported,
                                    **({"push_line": True} if is_push else {}),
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
                    for push_strike, group in push_groups.items():
                        if push_strike not in broken and len(group) == len(outcomes):
                            push_lines.extend(group)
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


def main_line_of(quotes):
    """Pinnacle's main line (text) recorded on a market's quotes at normalisation, or ``None``.

    Every quote of a read carries its market's main line, alternates included, so a row priced
    from an alternate still records where the main line stood (``nfr.trade_close`` line move).
    """
    return next(
        (
            str(q.provider_metadata["main_line"])
            for q in quotes
            if q.provider_metadata.get("main_line") not in (None, "None")
        ),
        None,
    )
