import base64
import json
from decimal import Decimal as D
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from nfr.config import Providers, Risk, Strategy
from nfr.domain import BookState, utc
from nfr.fair_value import estimate
from nfr.kalshi import Book, Signer, fee_per_contract, ticks_from_market
from nfr.mapping import match, parse_market
from nfr.providers import american_to_decimal, normalize

T = utc("2026-09-17T18:00:00Z")


def test_fixed_point_complement_and_delta():
    b = Book("SYNTH-NFL-MARKET")
    b.snapshot(json.loads(Path("tests/fixtures/kalshi_book.json").read_text()), T)
    assert b.prices("yes") == (D(".5"), D(".52"), D(10))
    frame = {
        "type": "orderbook_delta",
        "sid": 1,
        "seq": 2,
        "msg": {
            "market_ticker": b.market_id,
            "side": "no",
            "price_dollars": ".48",
            "delta_fp": "-2.50",
        },
    }
    b.apply(frame, T)
    assert b.prices("yes")[2] == D("7.50")
    with pytest.raises(ValueError):
        b.apply(frame, T)
    assert b.state == BookState.INVALID


@pytest.mark.parametrize(
    "change",
    [
        {"sid": 2},
        {"seq": 4},
        {
            "msg": {
                "market_ticker": "SYNTH-NFL-MARKET",
                "side": "no",
                "price_dollars": ".48",
                "delta_fp": "-20",
            }
        },
    ],
)
def test_sequence_and_negative_level_fail_closed(change):
    b = Book("SYNTH-NFL-MARKET")
    b.snapshot(json.loads(Path("tests/fixtures/kalshi_book.json").read_text()), T)
    frame = {
        "type": "orderbook_delta",
        "sid": 1,
        "seq": 2,
        "msg": {
            "market_ticker": b.market_id,
            "side": "no",
            "price_dollars": ".48",
            "delta_fp": "1",
        },
    }
    frame.update(change)
    with pytest.raises(ValueError):
        b.apply(frame, T)
    assert b.state == BookState.INVALID


def test_rsa_signing_ignores_query_and_uses_digest_salt():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    headers = Signer("test-id", key).headers("GET", "/trade-api/v2/markets?limit=1", 123)
    key.public_key().verify(
        base64.b64decode(headers["KALSHI-ACCESS-SIGNATURE"]),
        b"123GET/trade-api/v2/markets",
        padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32),
        hashes.SHA256(),
    )


def test_fee_nonzero_pregame_and_unknown_model():
    assert fee_per_contract(D(".5"), D(1), Strategy()) == D(".02")
    assert fee_per_contract(D(".5"), D(100), Strategy()) == D(".0175")
    assert fee_per_contract(D(".5"), D(1), Strategy(fee_type="flat")) is None


@pytest.mark.parametrize(
    "mutation", [{"strike": D("3.5")}, {"period": "FIRST_HALF"}, {"participant_id": "p"}]
)
def test_reviewed_mapping_mismatch(mutation):
    fixture = json.loads(Path("tests/fixtures/owls_spread_lead_lag.json").read_text())
    market, side, approved = parse_market(fixture["kalshi_market"], fixture["review"])
    altered = market.model_copy(update=mutation)
    assert not match(market, altered, "E", "M", side, approved, "hash").validated


def test_changed_contract_rules_fail_review():
    f = json.loads(Path("tests/fixtures/owls_spread_lead_lag.json").read_text())
    f["kalshi_market"]["rules_primary"] += " changed"
    assert not parse_market(f["kalshi_market"], f["review"])[2]


def test_tick_ranges_not_global_table():
    assert ticks_from_market({"price_ranges": [{"start": ".01", "end": ".99", "step": ".01"}]}) == {
        D(i) / 100 for i in range(1, 100)
    }
    with pytest.raises(ValueError):
        ticks_from_market({"price_ranges": []})


def test_probability_and_american_conversion():
    f = json.loads(Path("tests/fixtures/owls_response.json").read_text())
    qs, _ = normalize(
        f["data"],
        T,
        T,
        "test",
        Providers(markets=("spreads",), rules_confirmed=True),
        provider="owls_insight",
        odds_format="american",
        metadata=f["meta"],
    )
    home, away = (estimate(qs, s, T, Risk()) for s in ("HOME", "AWAY"))
    assert abs(home.probability + away.probability - 1) < D("1e-24")
    assert american_to_decimal(-200) == D("1.5")
    assert not estimate(qs * 2, "HOME", T, Risk()).valid


def test_yes_can_represent_away_without_swapping_canonical_probability(tmp_path):
    from nfr.replay import replay

    fixture = json.loads(Path("tests/fixtures/sharp_moves_first.json").read_text())
    fixture["review"]["yes_side"] = "AWAY"
    path = tmp_path / "away_yes.json"
    path.write_text(json.dumps(fixture))
    records = replay(path)
    home, away = records[:2]
    assert home["kalshi_contract_side"] == "no"
    assert away["kalshi_contract_side"] == "yes"
    assert home["best_ask"] == D(".5")
    assert away["best_ask"] == D(".52")


@pytest.mark.parametrize(
    "change",
    [{"fee_verified": False}, {"fee_series_ticker": "OTHER"}, {"fee_event_ticker": "OTHER"}],
)
def test_fee_review_required_for_exact_series(tmp_path, change):
    from nfr.replay import replay

    fixture = json.loads(Path("tests/fixtures/sharp_moves_first.json").read_text())
    fixture["strategy_config"].update(change)
    path = tmp_path / "unreviewed_fee.json"
    path.write_text(json.dumps(fixture))
    records = replay(path)
    assert records
    assert all(r["decision"] == "NO_TRADE" and "UNVERIFIED_FEE" in r["reasons"] for r in records)


def test_event_fee_update_invalidates_book():
    book = Book("SYNTH-NFL-MARKET", "SYNTH-EVENT")
    book.snapshot(json.loads(Path("tests/fixtures/kalshi_book.json").read_text()), T)
    book.apply({"type": "event_fee_update", "msg": {"event_ticker": "SYNTH-EVENT"}}, T)
    assert book.state == BookState.INITIALIZING
    assert book.event_status == "UNKNOWN"


def test_positive_gross_edge_is_rejected_after_taker_fee():
    from nfr.replay import replay
    from nfr.signals import evaluate

    record = replay(Path("tests/fixtures/sharp_moves_first.json"))[0]
    book = Book(record["kalshi_market_ticker"])
    book.snapshot(
        json.loads(Path("tests/fixtures/kalshi_book.json").read_text()), record["timestamp"]
    )
    book.bootstrap_lifecycle("active", "OPEN_PREGAME")
    strategy = record["strategy_config"]
    buffers = (
        record["fair_value"].uncertainty
        + strategy.latency_allowance
        + strategy.adverse_selection_allowance
        + strategy.model_risk_allowance
    )
    fair = record["fair_value"].model_copy(
        update={"probability": record["best_ask"] + buffers + strategy.required_net_edge + D(".01")}
    )
    decision = evaluate(
        fair,
        record["mapping"],
        book,
        "HOME",
        set(record["ticks"]),
        record["timestamp"],
        record["risk_config"],
        strategy,
    )
    assert decision["raw_edge"] - buffers > strategy.required_net_edge
    assert decision["fee_per_contract"] == D(".02")
    assert decision["estimated_net_edge"] == D("-.005")
    assert decision["decision"] == "NO_TRADE"
    assert "EDGE_BELOW_THRESHOLD" in decision["reasons"]
