"""Unit tests: venue conversions, Novig normalization (real public fixture), signing, fees."""

import base64
import json
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from nfr.config import Strategy
from nfr.kalshi import fee_per_contract
from nfr.safety import LiveTradingDisabled
from nfr.venues.fees import VenueFees, fee_for, load_venue_fees, settlement_fee
from nfr.venues.novig import (
    NovigClient,
    NovigReadError,
    NovigSigner,
    book_asks,
    event_start,
    event_teams,
    home_abbreviation,
    load_novig_signer,
    outcome_payout,
    outcome_sides,
    spread_home_outcome,
)
from nfr.venues.odds import american_to_probability, stake_to_contracts
from nfr.venues.prophetx import selection_ask

D = Decimal
FIXTURE = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures" / "novig" / "nfl_dal_sea.json").read_text()
)


def fees(model, **kw):
    return VenueFees(
        venue="x", model=model, fee_verified=True, source="", schedule_version="t", **kw
    )


# -- conversions ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("odds", "price"),
    [
        (-150, D("0.6")),
        (150, D("0.4")),
        (-100, D("0.5")),
        (100, D("0.5")),
        ("-132", D("132") / D("232")),
    ],
)
def test_american_odds_to_price(odds, price):
    assert american_to_probability(odds) == price


@pytest.mark.parametrize("odds", [0, 50, -99, "x"])
def test_invalid_american_odds(odds):
    with pytest.raises((ValueError, ArithmeticError)):
        american_to_probability(odds)


def test_stake_to_contracts():
    assert stake_to_contracts(D(1), D("0.5")) == 2
    assert stake_to_contracts(D(10), D("0.4")) == 25
    with pytest.raises(ValueError):
        stake_to_contracts(D(1), D(1))


def test_prophetx_size_is_a_stake_at_the_price():
    # Docs example: price -132, value 1387.08 -> stake $1,387.08 to win $1,050.82.
    ask = selection_ask({"price": -132, "value": "1387.08", "strike_id": "s1"}, "HOME")
    assert ask.ask == D(132) / D(232)
    assert ask.size_contracts == D("1387.08") / (D(132) / D(232))
    profit = ask.size_contracts - D("1387.08")
    assert abs(profit - D("1050.82")) < D("0.01")
    assert selection_ask({"price": -132, "value": 0, "strike_id": "s"}, "HOME") is None
    assert selection_ask({"price": 20, "value": 5, "strike_id": "s"}, "HOME") is None


# -- Novig normalization on the real public fixture -----------------------------------------


def test_event_teams_and_start_from_the_description():
    event = FIXTURE["event"]
    assert event_teams(event) == ("Dallas Cowboys", "Seattle Seahawks")
    assert event_start(event) == datetime.fromtimestamp(event["startsTs"] / 1000, UTC)
    assert event_teams({"description": "no at sign"}) is None


def by_type(kind):
    return [m for m in FIXTURE["markets"] if m["marketType"] == kind]


def test_spread_home_side_is_the_outcome_carrying_the_strike():
    market = by_type("SPREAD")[0]  # strike 7.5: "SEA +7.5" is home
    home = spread_home_outcome(market)
    assert next(o["name"] for o in market["outcomes"] if o["outcomeId"] == home) == "SEA +7.5"
    assert home_abbreviation(by_type("SPREAD")) == "SEA"


def test_outcome_sides_never_use_array_position():
    money = by_type("MONEY")[0]
    sides = outcome_sides(money, "SEA")
    named = {o["name"]: sides[o["outcomeId"]] for o in money["outcomes"]}
    assert named == {"SEA": "HOME", "DAL": "AWAY"}
    reversed_money = {**money, "outcomes": list(reversed(money["outcomes"]))}
    assert outcome_sides(reversed_money, "SEA") == sides
    total = by_type("TOTAL")[0]
    assert sorted(outcome_sides(total, None).values()) == ["OVER", "UNDER"]
    assert outcome_sides(money, None) is None  # no home abbreviation: fail closed
    assert outcome_sides(money, "XXX") is None


def test_bids_only_book_gives_ask_as_one_minus_the_other_bid():
    market = next(m for m in FIXTURE["markets"] if m["marketId"] == FIXTURE["book"]["marketId"])
    sides = outcome_sides(market, "SEA")
    asks = book_asks(FIXTURE["book"], sides)
    home_id = next(k for k, v in sides.items() if v == "HOME")
    away_id = next(k for k, v in sides.items() if v == "AWAY")
    best_away = max(D(level["price"]) for level in FIXTURE["book"]["orders"][away_id])
    best_home = max(D(level["price"]) for level in FIXTURE["book"]["orders"][home_id])
    assert asks["HOME"].ask == 1 - best_away
    assert asks["AWAY"].ask == 1 - best_home
    away_qty = sum(
        level["qty"]
        for level in FIXTURE["book"]["orders"][away_id]
        if D(level["price"]) == best_away
    )
    assert asks["HOME"].size_contracts == D(away_qty) / 100  # qty unit = $0.01 of payout


def test_a_side_needs_a_bid_on_the_other_outcome():
    asks = book_asks({"orders": {"a": [{"price": "0.5", "qty": 100}]}}, {"a": "HOME", "b": "AWAY"})
    # Only "a" has bids: AWAY can be bought at 1 - 0.5; HOME has nothing to cross.
    assert set(asks) == {"AWAY"} and asks["AWAY"].ask == D("0.5")
    assert asks["AWAY"].size_contracts == 1


@pytest.mark.parametrize(
    ("market_status", "outcome_status", "expected"),
    [
        ("SETTLED", "WIN", ("settled", D(1))),
        ("SETTLED", "LOSS", ("settled", D(0))),
        ("SETTLED", "PUSH", ("unresolved", None)),
        ("SETTLED", "0.420", ("unresolved", None)),
        ("CLOSED", "WIN", ("pending", None)),
        ("OPEN", "TBD", ("pending", None)),
    ],
)
def test_only_win_or_loss_on_a_settled_market_settles(market_status, outcome_status, expected):
    market = {"status": market_status, "outcomes": [{"outcomeId": "o", "status": outcome_status}]}
    assert outcome_payout(market, "o") == expected
    assert outcome_payout(market, "missing") == ("unresolved", None)


# -- Novig signing (GET only) and client -----------------------------------------------------


def test_ed25519_signature_over_the_canonical_string():
    key = Ed25519PrivateKey.generate()
    headers = NovigSigner("kid", key).headers(
        "GET", "/v3/history/markets/m1", timestamp_ms=1700000000000
    )
    canonical = "\n".join(
        ["NOVIG-V3", "1700000000000", "GET", "/v3/history/markets/m1", "", sha256(b"").hexdigest()]
    ).encode()
    key.public_key().verify(base64.b64decode(headers["Novig-Signature"]), canonical)
    assert headers["Novig-Key-Id"] == "kid" and headers["Novig-Timestamp"] == "1700000000000"


def test_p256_signature_is_der_ecdsa_sha256():
    key = ec.generate_private_key(ec.SECP256R1())
    headers = NovigSigner("kid", key).headers("GET", "/v3/history/markets/m1", timestamp_ms=1)
    canonical = "\n".join(
        ["NOVIG-V3", "1", "GET", "/v3/history/markets/m1", "", sha256(b"").hexdigest()]
    )
    key.public_key().verify(
        base64.b64decode(headers["Novig-Signature"]), canonical.encode(), ec.ECDSA(hashes.SHA256())
    )


def test_novig_signer_refuses_writes_queries_and_other_curves():
    signer = NovigSigner("kid", Ed25519PrivateKey.generate())
    for method in ("POST", "DELETE", "PUT", "PATCH"):
        with pytest.raises(LiveTradingDisabled):
            signer.headers(method, "/v3/history/markets/m1")
    with pytest.raises(ValueError):
        signer.headers("GET", "/v3/history/markets?x=1")
    with pytest.raises(TypeError):
        NovigSigner("kid", ec.generate_private_key(ec.SECP384R1()))


def test_load_novig_signer(tmp_path):
    assert load_novig_signer({})[0] is None
    pem = tmp_path / "novig.pem"
    pem.write_bytes(
        Ed25519PrivateKey.generate().private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    signer, problem = load_novig_signer({"NOVIG_KEY_ID": "k", "NOVIG_KEY_PATH": str(pem)})
    assert problem is None and signer.key_id == "k"
    assert "not found" in load_novig_signer({"NOVIG_KEY_ID": "k", "NOVIG_KEY_PATH": "/nope"})[1]


class RawStore:
    def __init__(self):
        self.records = []

    def raw(self, provider, payload, received, metadata=None):
        self.records.append((provider, metadata))


async def test_client_reads_public_routes_with_get_only_and_captures_raw():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"items": [FIXTURE["event"]]})

    store = RawStore()
    client = NovigClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)), store)
    events = await client.events("NFL")
    assert events == [FIXTURE["event"]]
    request = seen[0]
    assert request.method == "GET" and request.url.path == "/v3/public/catalog/events"
    assert request.url.params["status"] == "OPEN_PREGAME"
    assert "Novig-Signature" not in request.headers
    assert store.records == [("novig_rest", {"route": "/v3/public/catalog/events", "status": 200})]


async def test_settled_market_uses_signed_history_only_with_a_key():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"status": "SETTLED"})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    await NovigClient(http).settled_market("m1")
    assert seen[-1].url.path == "/v3/public/catalog/markets/m1"
    await NovigClient(http, signer=NovigSigner("k", Ed25519PrivateKey.generate())).settled_market(
        "m1"
    )
    assert seen[-1].url.path == "/v3/history/markets/m1"
    assert "Novig-Signature" in seen[-1].headers and seen[-1].method == "GET"


async def test_client_errors_and_route_validation():
    client = NovigClient(
        httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(403)))
    )
    with pytest.raises(NovigReadError):
        await client.book("m")
    with pytest.raises(ValueError):
        await client.get("https://evil/v3/x")
    with pytest.raises(NovigReadError):
        await client.get("/v3/history/markets/m", signed=True)  # no key


# -- fees at the $1 size and the spec's worked examples -------------------------------------


def test_kalshi_fee_at_one_dollar_is_two_cents_a_contract():
    quote = fee_for(fees("kalshi_quadratic"), price=D("0.50"), quantity=D(2))
    assert quote.per_contract == D("0.02") and quote.per_contract * 2 == D("0.04")
    # The census keeps its $10 evaluation value: 20 contracts at 0.50 -> 1.75c.
    assert fee_per_contract(D("0.50"), D(20), Strategy()) == D("0.0175")


def test_novig_ev_example_with_a_zero_fee_schedule():
    quote = fee_for(
        fees("quadratic_taker", coefficient=D(0)), price=D("0.52"), quantity=D(1) / D("0.52")
    )
    ev = D("0.55") - D("0.52") - quote.per_contract
    assert ev == D("0.03")
    q = D(1) / D("0.52")
    assert round(q, 3) == D("1.923") and round(q * ev, 4) == D("0.0577")


def test_novig_fee_with_the_official_dec_1_schedule():
    quote = fee_for(
        fees("quadratic_taker", coefficient=D("0.03"), rounding=D("0.00001")),
        price=D("0.52"),
        quantity=D("1.92"),
    )
    # 0.03 x 0.52 x 0.48 x 1.92 = 0.01437696 -> rounded up to $0.01438 for the fill.
    assert quote.per_contract * D("1.92") == D("0.01438")


def test_prophetx_expected_commission_ev_and_break_even():
    px = fees("commission_on_net_winnings", rate=D("0.02"))
    quote = fee_for(px, price=D("0.50"), quantity=D(2), robust_fair=D("0.55"))
    assert quote.per_contract == D("0.0055") and quote.basis == "expected_commission_at_robust_fair"
    assert D("0.55") - D("0.50") - quote.per_contract == D("0.0445")
    p, r = D("0.50"), D("0.02")
    q_star = p / (p + (1 - p) * (1 - r))
    assert round(q_star, 4) == D("0.5051")
    at_break_even = fee_for(px, price=p, quantity=D(2), robust_fair=q_star)
    assert abs(q_star - p - at_break_even.per_contract) < D("1e-20")


def test_prophetx_settlement_charges_the_actual_commission():
    px = fees("commission_on_net_winnings", rate=D("0.02"))
    stake, q = D(1), D(1) / D("0.50")
    win_payout = q * 1
    assert win_payout == D(2)
    win_fee = settlement_fee(px, stake=stake, payout=win_payout, quoted_total=D(0))
    assert win_fee == D("0.02") and win_payout - stake - win_fee == D("0.98")
    loss_fee = settlement_fee(px, stake=stake, payout=D(0), quoted_total=D(0))
    assert loss_fee == 0 and D(0) - stake - loss_fee == D("-1")


def test_the_committed_fee_config_gates_novig_and_prophetx():
    loaded = load_venue_fees()
    assert loaded["kalshi"].fee_verified and loaded["kalshi"].league_confirmed("NBA")
    assert loaded["kalshi"].whole_contracts
    assert loaded["novig"].fee_verified and loaded["novig"].coefficient == D("0.03")
    novig_leagues = {"NFL", "NBA", "NHL", "NCAAF", "NCAAB", "MLB", "ATP", "WTA", "EPL", "UCL"}
    assert set(loaded["novig"].settlement_confirmed_leagues) == novig_leagues
    assert loaded["prophetx"].fee_verified and loaded["prophetx"].rate == D("0.02")
    assert set(loaded["prophetx"].settlement_confirmed_leagues) == {
        "NFL",
        "NBA",
        "NHL",
        "NCAAF",
        "NCAAB",
    }
    for league in ("MLB", "ATP", "WTA", "EPL", "UCL", "WNBA"):
        assert not loaded["prophetx"].league_confirmed(league)


def test_fee_inputs_out_of_range_are_refused():
    assert fee_for(fees("kalshi_quadratic"), price=D(1), quantity=D(1)) is None
    assert (
        fee_for(fees("quadratic_taker", coefficient=D("0.03")), price=D("0.5"), quantity=D(0))
        is None
    )
    assert (
        fee_for(fees("commission_on_net_winnings", rate=D("0.02")), price=D("0.5"), quantity=D(1))
        is None
    )
    assert fee_for(fees("unknown"), price=D("0.5"), quantity=D(1)) is None


def test_event_start_refuses_bad_timestamps():
    assert event_start({"startsTs": "x"}) is None
    assert event_start({}) is None
