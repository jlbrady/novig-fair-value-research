"""Venue census: exact matching and Novig rows on the real public fixture."""

import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from nfr.config import Risk
from nfr.domain import Event, Market
from nfr.venues.fees import load_venue_fees
from nfr.venues.novig import event_start
from research.venue_census import MIDPOINT_REJECT, match_events, match_market, novig_rows
from tests.regression.kalshi_snapshot import _quote

D = Decimal
FIXTURE = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures" / "novig" / "nfl_dal_sea.json").read_text()
)
START = event_start(FIXTURE["event"])
NOW = START - timedelta(hours=3)


SPREAD_LINE = D("7.5")


def canonical(market_type="SPREAD", strike=SPREAD_LINE, start=START, home="Seattle Seahawks"):
    event = Event(league="NFL", scheduled_start=start, home_team=home, away_team="Dallas Cowboys")
    return Market(event=event, market_type=market_type, strike=strike)


def pairs_for(market, home_odds=-1150, away_odds=900):
    sides = ("OVER", "UNDER") if market.market_type == "TOTAL" else ("HOME", "AWAY")
    return {
        market.key: [
            _quote(market, sides[0], home_odds, NOW),
            _quote(market, sides[1], away_odds, NOW),
        ]
    }


def collected(market):
    return [
        {
            "event_id": market.event.canonical_event_id,
            "event": FIXTURE["event"],
            "markets": FIXTURE["markets"],
            "books": {FIXTURE["book"]["marketId"]: FIXTURE["book"]},
        }
    ]


def test_exact_event_match_by_teams_league_and_start():
    market = canonical()
    assert list(match_events({market.key: market}, [FIXTURE["event"]])) == [
        market.event.canonical_event_id
    ]


def test_no_match_when_teams_league_or_start_differ():
    assert match_events({"k": canonical(home="Seattle")}, [FIXTURE["event"]]) == {}
    far = canonical(start=START + timedelta(hours=3))
    assert match_events({"k": far}, [FIXTURE["event"]]) == {}
    other_league = {**FIXTURE["event"], "league": "NCAAF"}
    assert match_events({"k": canonical()}, [other_league]) == {}


def test_a_doubleheader_pairing_is_dropped():
    twin = {
        **FIXTURE["event"],
        "eventId": "twin",
        "startsTs": FIXTURE["event"]["startsTs"] + 3600_000,
    }
    assert match_events({"k": canonical()}, [FIXTURE["event"], twin]) == {}


def test_market_match_needs_the_exact_type_and_line():
    assert match_market(canonical(), FIXTURE["markets"])["strike"] == "7.5"
    assert match_market(canonical(strike=D("8.5")), FIXTURE["markets"]) is None
    assert match_market(canonical("TOTAL", D("39.5")), FIXTURE["markets"])["marketType"] == "TOTAL"
    assert match_market(canonical("MONEY", None), FIXTURE["markets"])["marketType"] == "MONEY"


def kalshi_row(market, ticker="KXNFLSPREAD-26DEC06DALSEA-SEA7", yes_side="HOME"):
    return {
        "league": market.event.league,
        "home_team": market.event.home_team,
        "away_team": market.event.away_team,
        "scheduled_start": market.event.scheduled_start.isoformat(),
        "market_type": market.market_type,
        "strike": str(market.strike) if market.strike is not None else None,
        "kalshi_ticker": ticker,
        "yes_side": yes_side,
    }


def test_novig_rows_price_both_sides_from_the_bids_only_book():
    market = canonical()
    rows = novig_rows(
        pairs_for(market),
        collected(market),
        NOW,
        Risk(reference_max_age_seconds=120),
        load_venue_fees()["novig"],
        [kalshi_row(market)],
    )
    assert [r["side"] for r in rows] == ["AWAY", "HOME"]
    home = next(r for r in rows if r["side"] == "HOME")
    assert home["venue"] == "novig" and home["venue_ticker"] == FIXTURE["book"]["marketId"]
    assert D(home["ask"]) == D(1) - D("0.055")  # 1 - best DAL bid
    assert home["scoring_version"] == "v3-robust-devig"
    assert home["mapping_ok"] is True and D(home["mapping_midpoint_gap"]) < MIDPOINT_REJECT
    assert home["fee_verified"] is True  # verified 2026-12-02
    # NFL terms confirmed 2026-12-02 (Ludlow NFL filings: full game inclusive of overtime).
    assert home["settlement_supported"] is True and home["settlement_gap"] is None
    assert D(home["evaluated_quantity"]) == D(10) / D(home["ask"])  # the $10 position
    assert "kalshi_ticker" not in home


def test_an_unconfirmed_league_records_but_cannot_settle():
    market = canonical()
    fees = load_venue_fees()["novig"]
    closed = type(fees)(**{**fees.__dict__, "settlement_confirmed_leagues": ("NBA",)})
    rows = novig_rows(
        pairs_for(market), collected(market), NOW, Risk(reference_max_age_seconds=120), closed
    )
    assert rows and all(r["settlement_supported"] is False for r in rows)
    assert all("not confirmed" in r["settlement_gap"] for r in rows)


def test_an_inverted_mapping_is_flagged_not_traded():
    market = canonical()
    rows = novig_rows(
        pairs_for(market, home_odds=900, away_odds=-1150),
        collected(market),
        NOW,
        Risk(reference_max_age_seconds=120),
        load_venue_fees()["novig"],
    )
    assert rows and all(r["mapping_ok"] is False for r in rows)
    assert all(D(r["mapping_midpoint_gap"]) > D("0.5") for r in rows)


def test_markets_without_a_book_produce_no_rows():
    market = canonical("TOTAL", D("39.5"))
    rows = novig_rows(
        pairs_for(market),
        collected(market),
        NOW,
        Risk(reference_max_age_seconds=120),
        load_venue_fees()["novig"],
    )
    assert rows == []


def test_the_mapping_audit_re_derives_novig_sides_independently():
    from research.mapping_audit import check_venue_row

    market = next(m for m in FIXTURE["markets"] if m["marketId"] == FIXTURE["book"]["marketId"])
    rows = novig_rows(
        pairs_for(canonical()),
        collected(canonical()),
        NOW,
        Risk(reference_max_age_seconds=120),
        load_venue_fees()["novig"],
    )
    for row in rows:
        assert check_venue_row(row, market) == []
    swapped = {**rows[0], "side": "HOME" if rows[0]["side"] == "AWAY" else "AWAY"}
    assert [c for c, _ in check_venue_row(swapped, market)] == ["VSIDE"]
    wrong_line = {**rows[0], "strike": "8.5"}
    assert [c for c, _ in check_venue_row(wrong_line, market)] == ["VLINE"]
    far = {**rows[0], "mapping_midpoint_gap": "0.40"}
    assert [c for c, _ in check_venue_row(far, None)] == ["VMID"]


def test_a_one_sided_novig_book_cannot_verify_the_mapping():
    market = canonical()
    one_sided = json.loads(json.dumps(collected(market)))
    book = one_sided[0]["books"][FIXTURE["book"]["marketId"]]
    first = next(iter(book["orders"]))
    book["orders"] = {first: book["orders"][first]}
    rows = novig_rows(
        pairs_for(market),
        one_sided,
        NOW,
        Risk(reference_max_age_seconds=120),
        load_venue_fees()["novig"],
    )
    assert rows and all(r["mapping_ok"] is False for r in rows)
    assert all(r["mapping_midpoint_gap"] is None for r in rows)


def test_novig_rows_carry_the_kalshi_contract_or_refuse_to_settle():
    market = canonical()
    args = (pairs_for(market), collected(market), NOW, Risk(reference_max_age_seconds=120))
    fees = load_venue_fees()["novig"]
    rows = novig_rows(*args, fees, [kalshi_row(market)])
    assert {r["settlement_ref_ticker"] for r in rows} == {"KXNFLSPREAD-26DEC06DALSEA-SEA7"}
    bare = novig_rows(*args, fees)
    assert all(r["settlement_supported"] is False for r in bare)
    assert all("equivalent Kalshi contract" in r["settlement_gap"] for r in bare)


def test_novig_nfl_moneyline_is_refused():
    from research.venue_census import venue_gap

    fees = load_venue_fees()["novig"]
    assert "NFL tie" in venue_gap("Novig", canonical("MONEY", None), fees, ("t", "HOME"))
    assert venue_gap("Novig", canonical(), fees, ("t", "HOME")) is None


async def test_novig_reads_are_spaced_and_a_429_stops_the_cycle(monkeypatch):
    import httpx

    from nfr.venues import novig as novig_module
    from nfr.venues.novig import NovigClient, NovigRateLimited
    from research.venue_census import collect_novig

    slept = []

    async def fake_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(novig_module.asyncio, "sleep", fake_sleep)
    calls = []

    def handler(request):
        calls.append((request.url.path, request.url.params.get("marketType")))
        if request.url.path.endswith("/events"):
            return httpx.Response(200, json={"items": [FIXTURE["event"]]})
        if request.url.params.get("marketType") == "MONEY":
            items = [m for m in FIXTURE["markets"] if m["marketType"] == "MONEY"]
            return httpx.Response(200, json={"items": items})
        return httpx.Response(429, json={"code": "RATE_LIMIT_EXCEEDED"})

    class Budget:
        def reserve(self, line):
            pass

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        errors = []
        collected = await collect_novig(NovigClient(http), Budget(), pairs_for(canonical()), errors)
    assert slept and all(0 < s <= novig_module.MIN_REQUEST_SPACING_SECONDS for s in slept)
    assert [c[1] for c in calls] == [None, "MONEY", "SPREAD"]  # the 429 ends the cycle
    assert not any(path.endswith("/book") for path, _ in calls)
    assert errors[-1]["error"] == "Novig read HTTP 429" and collected == []
    with pytest.raises(NovigRateLimited):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            await NovigClient(http).book("x")


async def test_prices_come_from_the_listing_with_no_book_reads():
    import httpx

    from nfr.venues.novig import NovigClient
    from research.venue_census import collect_novig

    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path.endswith("/events"):
            return httpx.Response(200, json={"items": [FIXTURE["event"]]})
        kind = request.url.params["marketType"]
        return httpx.Response(
            200, json={"items": [m for m in FIXTURE["markets"] if m["marketType"] == kind]}
        )

    class Budget:
        def reserve(self, line):
            pass

    market = canonical()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = NovigClient(http)
        client.spacing = 0
        collected = await collect_novig(client, Budget(), pairs_for(market), [])
    assert len(calls) == 4 and not any(c.endswith("/book") for c in calls)
    rows = novig_rows(
        pairs_for(market),
        collected,
        NOW,
        Risk(reference_max_age_seconds=120),
        load_venue_fees()["novig"],
        [kalshi_row(market)],
    )
    home = next(r for r in rows if r["side"] == "HOME")
    assert D(home["ask"]) == D(1) - D("0.055")  # 1 - the other side's listed best bid
    assert D(home["ask_size_contracts"]) == D(34600) / 100


def test_listing_book_skips_unusable_bids():
    from research.venue_census import listing_book

    book = listing_book(
        {
            "marketId": "m",
            "outcomes": [
                {"outcomeId": "a", "bid": {"price": "0.4", "qty": 500}},
                {"outcomeId": "b", "bid": {"price": "0.5", "qty": "346.5"}},
                {"bid": {"price": "0.5", "qty": 10}},
                {"outcomeId": "c", "bid": {"price": "0.5", "qty": "x"}},
                {"outcomeId": "d"},
            ],
        }
    )
    assert book["orders"] == {"a": [{"price": "0.4", "qty": 500}]}
