"""Forward-information analysis: pairing, sign logic, clustered intervals. Offline."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from research.forward_information import (
    cluster_bootstrap,
    pair_polls,
    pair_time_series,
    summarize,
)

START = datetime(2026, 9, 18, 1, 0, 0, tzinfo=UTC)


def row(minute, mid, fair):
    return {"ts": START + timedelta(minutes=minute), "mid": Decimal(mid), "fair": Decimal(fair)}


def pair(gap, dfut, dfair=None):
    return {
        "gap": Decimal(gap),
        "dfut": Decimal(dfut),
        "dfair": Decimal(dfair if dfair is not None else "0"),
        "mid_minus_fair": Decimal(gap) * -1,
    }


def test_poll_pairs_use_the_requested_lag_and_the_correct_signs():
    rows = [row(0, "0.50", "0.52"), row(1, "0.50", "0.52"), row(2, "0.51", "0.52")]
    pairs = pair_polls(rows, 2)
    assert len(pairs) == 1
    # fair 0.52 vs mid 0.50 -> the side looks cheap by 0.02 and the venue mid rose 0.01.
    assert pairs[0]["gap"] == Decimal("0.02")
    assert pairs[0]["dfut"] == Decimal("0.01")


def test_time_pairs_stay_inside_the_tolerance_band():
    rows = [row(0, "0.50", "0.52"), row(1, "0.60", "0.52"), row(10, "0.55", "0.52")]
    pairs = pair_time_series(rows, horizon_seconds=600, min_factor=0.5, max_factor=4.0)
    # Each starting observation pairs with the first later one inside the band: the opening row
    # skips the too-close one-minute row and pairs ten minutes out; the one-minute row pairs nine
    # minutes out.
    assert [pair["elapsed"] for pair in pairs] == [600.0, 540.0]

    gap_pairs = pair_time_series([row(0, "0.50", "0.52"), row(10, "0.55", "0.52")], 600)
    # 600s * 4 = 2400s maximum; a ten-minute spacing still qualifies.
    assert len(gap_pairs) == 1
    assert gap_pairs[0]["elapsed"] == 600
    assert pair_time_series([row(0, "0.50", "0.52"), row(30, "0.55", "0.52")], 60) == []


def test_summary_counts_convergence_and_requirement_sized_moves():
    converging = [pair("0.03", "0.01") for _ in range(4)]
    summary = summarize(converging)
    assert summary["mean_toward_fair"] == 0.01
    assert summary["sign_agreement"] == 1.0
    assert summary["count_toward_ge_0_049"] == 0

    big = [pair("0.02", "0.05"), pair("0.02", "0.07")]
    big_summary = summarize(big)
    assert big_summary["count_toward_ge_0_049"] == 2
    assert big_summary["count_toward_ge_0_063"] == 1
    assert big_summary["mean_toward_fair_max"] == 0.07

    away = summarize([pair("0.03", "-0.01"), pair("-0.03", "0.02")])
    # Both pairs move away from the reference, so the mean toward-fair movement is negative.
    assert away["mean_toward_fair"] == -0.015
    assert away["sign_agreement"] == 0.0


def test_summary_ignores_unchanged_mid_in_the_hit_rate_but_reports_it():
    pairs = [pair("0.03", "0"), pair("0.03", "0.01"), pair("0.03", "-0.01")]
    summary = summarize(pairs)
    assert summary["share_venue_mid_unchanged"] == 0.3333
    assert summary["sign_agreement"] == 0.5
    assert summary["sign_agreement_n"] == 2


def test_bootstrap_is_deterministic_and_clusters_by_side():
    sides = []
    for index in range(6):
        for _ in range(5):
            sides.append((pair("0.03", "0.01"), f"side-{index}"))

    first = cluster_bootstrap([p for p, _ in sides], sides, iterations=200)
    second = cluster_bootstrap([p for p, _ in sides], sides, iterations=200)
    assert first == second
    assert first["sides"] == 6
    assert first["mean_toward_fair_ci95"] == [0.01, 0.01]


def test_empty_summary_is_zero_not_an_error():
    assert summarize([]) == {"pairs": 0}
