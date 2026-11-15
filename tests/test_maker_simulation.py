"""Offline maker-bid simulation: bid choice, conservative fill rule, scoring."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from research.maker_simulation import (
    MAKER_COEFFICIENT,
    TAKER_COEFFICIENT,
    Observation,
    Side,
    Snapshot,
    choose_bid,
    fill_time,
    order_fee_per_contract,
    simulate_side,
)

T0 = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)
START = T0 + timedelta(hours=3)


def test_maker_fee_is_a_quarter_of_taker_before_cent_rounding():
    # $10 at 50c = 20 contracts: maker 0.0175*20*0.25 = 0.0875 -> $0.09; taker 0.35 -> $0.35
    assert order_fee_per_contract(D("0.50"), MAKER_COEFFICIENT) == D("0.0045")
    assert order_fee_per_contract(D("0.50"), TAKER_COEFFICIENT) == D("0.0175")


def test_bid_is_highest_cent_below_ask_with_positive_expected_profit():
    # fair 0.52: 0.51 -> 0.52-0.51-0.0045 > 0, so bid one cent under a 0.52 ask
    assert choose_bid(D("0.52"), D("0.52")) == D("0.51")
    # with a 1c margin it must back off until fair - b - fee > 0.01
    assert choose_bid(D("0.52"), D("0.52"), D("0.01")) == D("0.50")
    assert choose_bid(D("0.30"), D("0.31"), D("0.5")) is None


def snap(minutes, volume, last=None, ask="0.55"):
    return Snapshot(T0 + timedelta(minutes=minutes), D("0.48"), D(ask), last and D(last), D(volume))


def test_fill_requires_a_print_strictly_below_the_bid_after_placement():
    history = [snap(0, 10, "0.50"), snap(5, 10, "0.49"), snap(10, 12, "0.50"), snap(15, 14, "0.49")]
    # volume up with last 0.50 == bid at minute 10: not a fill (queue unknown)
    # volume up with last 0.49 < bid at minute 15: fill
    assert fill_time(D("0.50"), T0, START, history) == T0 + timedelta(minutes=15)
    # cancelled before the qualifying print: no fill
    assert fill_time(D("0.50"), T0, T0 + timedelta(minutes=12), history) is None


def test_ask_through_the_bid_is_a_fill_and_stale_prints_are_not():
    history = [snap(0, 10, "0.40"), snap(5, 10, "0.40", ask="0.49")]
    assert fill_time(D("0.50"), T0, START, history) == T0 + timedelta(minutes=5)
    # an old last price below the bid without new volume is not a fill
    assert fill_time(D("0.50"), T0, START, [snap(0, 10, "0.40"), snap(5, 10, "0.40")]) is None


def test_simulated_order_is_scored_against_the_close_and_compared_to_taker():
    side = Side("KX-T", "yes", "evt", "NBA", "SPREAD", "main", START)
    side.observations = [
        Observation(T0, D("0.52"), D("0.53"), D("0.52"), True),
        Observation(START - timedelta(minutes=5), D("0.53"), D("0.54"), D("0.53"), True),
    ]
    history = [snap(0, 10, "0.51"), snap(30, 12, "0.50")]
    result = simulate_side(side, history, START + timedelta(hours=1), D(0))

    assert result["bid"] == "0.51" and result["filled_at"] is not None
    assert result["status"] == "closed"
    # 0.54 close - 0.51 bid - maker fee at 51c ($0.09 on 19.6 contracts = 0.459c)
    assert D(result["maker_net_clv"]) == D("0.54") - D("0.51") - order_fee_per_contract(
        D("0.51"), MAKER_COEFFICIENT
    )
    # taker at the 0.52 ask: 0.54 - 0.52 - taker fee at 52c
    assert D(result["taker_net_clv"]) == D("0.54") - D("0.52") - order_fee_per_contract(
        D("0.52"), TAKER_COEFFICIENT
    )


def test_raw_reader_walks_rotated_gzip_segments_then_the_live_file(tmp_path):
    import gzip

    from nfr.storage import iter_raw_lines
    from research.maker_simulation import raw_lines

    with gzip.open(tmp_path / "kalshi_rest-20261115T010000Z.jsonl.gz", "wb") as handle:
        handle.write(b'{"n": 1}\n{"n": 2}\n')
    with gzip.open(tmp_path / "kalshi_rest-20261115T020000Z.jsonl.gz", "wb") as handle:
        handle.write(b'{"n": 3}\n')
    (tmp_path / "kalshi_rest.jsonl").write_bytes(b'{"n": 4}\n')
    (tmp_path / "owls_insight.jsonl").write_bytes(b'{"n": 99}\n')

    expected = [b'{"n": 1}\n', b'{"n": 2}\n', b'{"n": 3}\n', b'{"n": 4}\n']
    assert list(raw_lines(tmp_path)) == expected
    assert list(iter_raw_lines(tmp_path, "kalshi_rest")) == expected


def test_placed_after_restricts_placement_but_not_the_lifecycle():
    side = Side("KX-T", "yes", "evt", "NBA", "SPREAD", "main", START)
    side.observations = [
        Observation(T0, D("0.52"), D("0.53"), D("0.52"), True),
        Observation(T0 + timedelta(minutes=20), D("0.52"), D("0.53"), D("0.52"), True),
        Observation(START - timedelta(minutes=5), D("0.53"), D("0.54"), D("0.53"), True),
    ]
    history = [snap(0, 10, "0.51"), snap(30, 12, "0.50")]
    later = simulate_side(
        side, history, START + timedelta(hours=1), D(0), T0 + timedelta(minutes=10)
    )
    assert later["placed_at"] == (T0 + timedelta(minutes=20)).isoformat()
    assert simulate_side(side, history, START, D(0), START) is None


# --- maker-sim-v1: fresh_reference policy ----------------------------------------------


def obs(minutes, fair="0.56", ask="0.52", valid=True):
    return Observation(T0 + timedelta(minutes=minutes), D(ask), D(fair), D(fair), valid)


def test_v1_cancels_a_bid_whose_line_vanishes_so_a_later_print_is_not_a_fill():
    from research.maker_simulation import simulate_side_v0, simulate_side_v1

    side = Side("KX-T", "yes", "evt", "NBA", "SPREAD", "alternate", START)
    side.observations = [obs(0), obs(1)]  # the line then disappears from the feed
    history = [snap(0, 10, "0.52"), snap(60, 20, "0.40")]  # picked off an hour later
    now = START + timedelta(hours=1)

    [v0] = simulate_side_v0(side, history, now, D("0.005"))
    assert v0["filled_at"] is not None and v0["status"] == "censored"
    assert v0["reference_age_at_fill"] == 59 * 60

    [v1] = simulate_side_v1(side, history, now, D("0.005"))
    assert v1["filled_at"] is None and v1["end_reason"] == "cancel_stale"
    assert v1["cancelled_at"] == (T0 + timedelta(minutes=3)).isoformat()


def test_v1_requotes_after_a_cancel_and_scores_every_fill_with_a_kalshi_fallback():
    from research.maker_simulation import every_fill_summary, simulate_side_v1

    side = Side("KX-T", "yes", "evt", "NBA", "SPREAD", "main", START)
    # placed at 0, line vanishes, comes back at 30 and the requoted bid fills at 31
    side.observations = [obs(0), obs(30), obs(31)]
    history = [
        snap(0, 10, "0.52"),
        snap(31, 12, "0.45"),
        Snapshot(START - timedelta(minutes=10), D("0.50"), D("0.54"), D("0.52"), D(12)),
    ]
    now = START + timedelta(minutes=1)
    first, second = simulate_side_v1(side, history, now, D("0.005"))
    assert first["end_reason"] == "cancel_stale" and first["filled_at"] is None
    assert second["filled_at"] == (T0 + timedelta(minutes=31)).isoformat()
    # no valid observation within 30 minutes of the start: Pinnacle close censored,
    # scored against the Kalshi mid (0.50 + 0.54) / 2 instead
    assert second["status"] == "censored" and second["score_source"] == "kalshi_mid"
    fee = order_fee_per_contract(D("0.51"), MAKER_COEFFICIENT)
    assert D(second["scored_net_clv"]) == D("0.52") - D("0.51") - fee
    summary = every_fill_summary([first, second])
    assert summary["fills_started"] == 1 and summary["fills_by_score_source"] == {"kalshi_mid": 1}
    assert summary["end_reasons"] == {"cancel_stale": 1, "filled": 1}
