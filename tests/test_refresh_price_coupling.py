from datetime import UTC, datetime, timedelta

from research.refresh_price_coupling import bucket_for, coupling


def rows(prices, refresh_minutes, start_offset_hours=0.5):
    base = datetime(2026, 9, 17, 23, 0, tzinfo=UTC)
    start = base + timedelta(hours=start_offset_hours)
    return [
        {
            "at": base + timedelta(seconds=30 * index),
            "start": start,
            "refresh": base + timedelta(minutes=minutes),
            "prices": (("HOME", price), ("AWAY", "-105")),
        }
        for index, (price, minutes) in enumerate(zip(prices, refresh_minutes, strict=True))
    ]


def test_coupling_counts_price_changes_only_when_refresh_advances():
    series = {("MLB", "A", "B", "start", "MONEY", None): rows(["100", "100", "105"], [5, 10, 15])}
    result = coupling(series)
    assert result["refresh_frozen_price_changed"] == 0
    assert result["refresh_advanced_price_changed"] == 1
    assert result["pairs"] == 2


def test_coupling_registers_an_invariant_violation():
    """If a price ever moved while the clock was frozen the counter must catch it."""
    series = {("MLB", "A", "B", "start", "MONEY", None): rows(["100", "105"], [5, 5])}
    result = coupling(series)
    assert result["refresh_frozen_price_changed"] == 1


def test_coupling_ignores_frozen_and_unchanged_pairs():
    series = {("MLB", "A", "B", "start", "MONEY", None): rows(["100", "100"], [5, 5])}
    result = coupling(series)
    assert result["refresh_frozen_price_unchanged"] == 1
    assert result["refresh_frozen_price_changed"] == 0


def test_time_to_start_buckets():
    assert bucket_for(-5) == "started"
    assert bucket_for(600) == "<0.5h"
    assert bucket_for(2700) == "0.5-1h"
    assert bucket_for(7200) == "1-3h"
    assert bucket_for(40000) == ">3h"
