"""lag-study-v1: the pre-registered decision rules are mechanical."""

from research.lag_study import (
    EDGE_BUCKETS,
    age_limit_verdict,
    by_bucket,
    clustered,
    edge_cap_verdict,
    eligible,
    split_rule,
)


def item(event, clv, edge=0.01, age=10.0):
    return {"event_id": event, "net_clv": clv, "raw_edge": edge, "reference_age": age}


def test_clustered_averages_events_not_items():
    stats = clustered([item("a", 0.02), item("a", 0.0), item("b", -0.01)])
    assert stats["events"] == 2 and abs(stats["mean_by_event"] - 0.0) < 1e-12


def test_split_rule_needs_ten_events_a_negative_mean_and_two_se():
    def group(mean, n, se=0.002):
        return {"events": n, "mean_by_event": mean, "standard_error": se}

    assert not split_rule(group(0.0, 20), group(-0.02, 9))["qualifies"]
    assert not split_rule(group(-0.03, 20), group(-0.02, 20))["qualifies"]  # not below kept
    assert not split_rule(group(0.01, 20), group(0.005, 20))["qualifies"]  # not negative
    assert not split_rule(group(0.0, 20), group(-0.002, 20))["qualifies"]  # < 2 SE
    assert split_rule(group(0.0, 20), group(-0.02, 20))["qualifies"]


def spread(prefix, n, clv, **kw):
    # n events with small, varied CLVs around ``clv``
    return [item(f"{prefix}{k}", clv + (k % 3 - 1) * 0.001, **kw) for k in range(n)]


def test_edge_cap_picks_the_lowest_qualifying_boundary():
    rows = spread("s", 12, 0.0, edge=0.01) + spread("m", 12, -0.03, edge=0.05)
    rows += spread("l", 12, -0.04, edge=0.10)
    assert edge_cap_verdict(rows)["decision"] == "cap_at_4c"
    assert edge_cap_verdict(spread("s", 30, 0.0))["decision"] == "no cap"


def test_age_limit_keeps_120s_without_evidence_and_tightens_with_it():
    fresh = spread("f", 12, 0.0, age=10.0)
    assert age_limit_verdict(fresh + spread("o", 12, 0.0, age=90.0))["decision"] == "keep 120s"
    assert age_limit_verdict(fresh + spread("o", 12, -0.03, age=90.0))["decision"] == "limit_60s"


def test_buckets_and_population():
    labels = list(by_bucket([item("a", 0.0)], "raw_edge", EDGE_BUCKETS, "c"))
    assert labels == ["[0, 2)c", "[2, 4)c", "[4, 8)c", "[8, inf)c"]
    base = {"status": "closed", "net_clv": "0.01"}
    assert eligible({**base, "line_source": "main", "entry_observed_at": "2026-11-10T00:00:00Z"})
    assert not eligible(
        {**base, "line_source": "alternate", "entry_observed_at": "2026-11-14T23:00:00Z"}
    )
    assert eligible(
        {**base, "line_source": "alternate", "entry_observed_at": "2026-11-15T01:00:00Z"}
    )
