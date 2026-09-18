"""Family screen: structural facts must not be upgraded into qualification."""

import json
from decimal import Decimal

from research.family_screen import (
    classify,
    dedupe_markets,
    known_series,
    load_requirements,
    main,
    saved_pages,
    staleness_requirements,
    summarize_series,
)


def market(series, structure, bid, ask, depth="100.00", volume="10.00", oi="5.00"):
    return {
        "ticker": f"{series}-26SEP18TEST",
        "price_level_structure": structure,
        "yes_bid_dollars": bid,
        "yes_ask_dollars": ask,
        "yes_bid_size_fp": depth,
        "yes_ask_size_fp": depth,
        "volume_fp": volume,
        "open_interest_fp": oi,
    }


def requirements_file(tmp_path, maker="0.049375", allowance="0.045"):
    path = tmp_path / "passive.json"
    path.write_text(
        json.dumps(
            {
                "allowance_stack_total": allowance,
                "conservative_bound": {"required_raw_edge": maker},
                "measured_dislocation": {
                    "ticker": "KXNFLSPREAD-26SEP17DETBUF-BUF6",
                    "move": "0.0172913928296242578071885056",
                },
            }
        )
    )
    return path


def test_summarize_reports_null_not_string_none_for_missing_spread():
    summary = summarize_series(
        [
            market("KXWIDE", "linear_cent", "0.00", "1.00"),  # no two-sided book
            market("KXWIDE", "linear_cent", "0.40", "0.60", depth="200.00"),
        ]
    )
    row = summary["KXWIDE"]
    assert row["markets"] == 2
    assert row["two_sided_markets"] == 1
    assert row["two_sided_fraction"] == "0.500"
    assert row["median_spread"] == "0.20"
    # (100 + 100) and (200 + 200) on the two markets, median 300
    assert row["median_displayed_depth"] == "300.00"
    assert row["total_volume_contracts"] == "20"

    empty = summarize_series([market("KXDARK", "linear_cent", "0.00", "1.00")])
    assert empty["KXDARK"]["median_spread"] is None
    assert empty["KXDARK"]["p90_spread"] is None


def test_summarize_counts_tick_structures():
    summary = summarize_series(
        [
            market("KXMIX", "linear_cent", "0.40", "0.41"),
            market("KXMIX", "deci_cent", "0.400", "0.401"),
        ]
    )
    assert summary["KXMIX"]["tick_structures"] == {"linear_cent": 1, "deci_cent": 1}


def test_wide_spreads_raise_the_required_staleness():
    requirements = {"maker_conservative": Decimal("0.049375")}
    summary = {
        "KXTIGHT": {"median_spread": "0.0100", "two_sided_markets": 5},
        "KXWIDE": {"median_spread": "0.1300", "two_sided_markets": 5},
        "KXDARK": {"median_spread": None, "two_sided_markets": 0},
    }
    rows = staleness_requirements(summary, requirements)
    assert set(rows) == {"KXTIGHT", "KXWIDE"}
    assert Decimal(rows["KXTIGHT"]["required_mid_staleness"]) == Decimal("0.054375")
    assert Decimal(rows["KXWIDE"]["required_mid_staleness"]) == Decimal("0.114375")
    assert Decimal(rows["KXWIDE"]["required_mid_staleness"]) > Decimal(
        rows["KXTIGHT"]["required_mid_staleness"]
    )


def test_classify_never_qualifies_an_unmatched_series():
    requirements = {"maker_conservative": Decimal("0.049375")}
    summary = {
        "KXMATCHED": {"median_spread": "0.0600", "two_sided_markets": 3},
        "KXUNMATCHED": {"median_spread": "0.0600", "two_sided_markets": 3},
        "KXTIGHT": {"median_spread": "0.0100", "two_sided_markets": 3},
        "KXDARK": {"median_spread": None, "two_sided_markets": 0},
    }
    verdicts = classify(summary, {"KXMATCHED"}, requirements)
    assert verdicts["KXMATCHED"]["state"] == "qualifies_structurally"
    assert verdicts["KXUNMATCHED"]["state"] == "wide_but_unmatched_source"
    assert "NO_MATCHED_SHARP_SOURCE" in verdicts["KXUNMATCHED"]["reasons"]
    assert verdicts["KXTIGHT"]["state"] == "cannot_qualify_on_structure"
    assert "NO_TWO_SIDED_BOOK" in verdicts["KXDARK"]["reasons"]


def test_staleness_flag_reports_the_reviewed_mapping_not_two_sidedness():
    """A two-sided book is not evidence of a sharp counterpart.

    The family screen has no way to know whether an external source prices a series, so the
    per-series ``matched_to_sharp_source`` flag must agree with ``classify``. An earlier
    revision set it from ``two_sided_markets > 0``, which labelled 47 of 48 scanned series as
    matched and would have let a future reader treat macro, claims and minor-cup series as
    having a sharp source.
    """
    requirements = {"maker_conservative": Decimal("0.049375")}
    summary = {
        "KXMATCHED": {"median_spread": "0.0100", "two_sided_markets": 5},
        "KXUNMATCHED": {"median_spread": "0.0600", "two_sided_markets": 5},
    }
    rows = staleness_requirements(summary, requirements, {"KXMATCHED"})
    assert rows["KXMATCHED"]["matched_to_sharp_source"] is True
    assert rows["KXUNMATCHED"]["matched_to_sharp_source"] is False
    # default remains conservative: no argument means no series is claimed as matched
    assert (
        staleness_requirements(summary, requirements)["KXMATCHED"]["matched_to_sharp_source"]
        is False
    )


def test_saved_pages_rebuild_the_scan_without_requests(tmp_path):
    root = tmp_path / "data"
    (root / "raw").mkdir(parents=True)
    page = {
        "markets": [market("KXSAVED", "linear_cent", "0.40", "0.41")],
        "cursor": None,
    }
    records = [
        {
            "provider": "kalshi_rest",
            "payload": json.dumps(page),
            "received_timestamp": "2026-09-18T00:00:00+00:00",
            "metadata": {"route": "/markets", "status": 200, "purpose": "family_screen"},
        },
        # a different purpose and a failed page must both be ignored
        {
            "provider": "kalshi_rest",
            "payload": json.dumps(page),
            "received_timestamp": "2026-09-18T00:00:00+00:00",
            "metadata": {"route": "/markets", "status": 200, "purpose": "other"},
        },
        {
            "provider": "kalshi_rest",
            "payload": json.dumps(page),
            "received_timestamp": "2026-09-18T00:00:00+00:00",
            "metadata": {"route": "/markets", "status": 429, "purpose": "family_screen"},
        },
    ]
    (root / "raw" / "kalshi_rest.jsonl").write_text("\n".join(json.dumps(r) for r in records))

    markets = saved_pages(root)
    assert [m["ticker"] for m in markets] == ["KXSAVED-26SEP18TEST"]


def test_duplicate_pages_collapse_and_the_later_copy_wins():
    """A repeated page must not multiply counts, volume or open interest."""
    early = market("KXDUP", "linear_cent", "0.40", "0.41", depth="100.00")
    later = market("KXDUP", "linear_cent", "0.40", "0.41", depth="200.00")
    assert [m["ticker"] for m in dedupe_markets([early, later])] == ["KXDUP-26SEP18TEST"]
    # records are read in append order, so the last occurrence is the latest observation
    assert dedupe_markets([early, later])[0]["yes_bid_size_fp"] == "200.00"
    assert dedupe_markets([later, early])[0]["yes_bid_size_fp"] == "100.00"


def test_known_series_is_read_from_the_reviewed_mappings():
    matched, leagues = known_series()
    assert "KXNFLSPREAD" in matched
    assert leagues["KXNFLSPREAD"] == "NFL"


def test_load_requirements_derives_the_taker_bar(tmp_path):
    requirements = load_requirements(requirements_file(tmp_path))
    assert requirements["allowance_stack"] == Decimal("0.045")
    assert requirements["maker_conservative"] == Decimal("0.049375")
    # 0.07 x 0.5 x 0.5 taker fee at the reference price plus the allowance stack
    assert requirements["taker_conservative"] == Decimal("0.0625")


class StubResponse:
    status_code = 200
    text = '{"markets": [], "cursor": null}'

    def json(self):
        return {
            "markets": [market("KXSTUB", "linear_cent", "0.40", "0.41")],
            "cursor": None,
        }


class StubHttp:
    def __init__(self):
        self.calls = 0

    def get(self, url, params=None, timeout=None):
        self.calls += 1
        return StubResponse()

    def close(self):
        return None


class StubStore:
    def __init__(self):
        self.records = []

    def raw(self, provider, payload, received, metadata=None):
        self.records.append((provider, payload, metadata))
        return "stub"


def test_main_writes_the_screen_from_a_bounded_scan(tmp_path):
    out = tmp_path / "screen.json"
    http, store = StubHttp(), StubStore()
    result = main(
        pages=2,
        out=out,
        http=http,
        store=store,
        passive_path=requirements_file(tmp_path),
    )
    assert json.loads(out.read_text())["markets_scanned"] == 1
    # one page returns no cursor, so the scan stops after a single request
    assert http.calls == 1
    assert result["requests_used"] == 1
    assert result["verdicts"]["KXSTUB"]["state"] == "cannot_qualify_on_structure"
    # raw payload is persisted before parsing
    assert store.records[0][0] == "kalshi_rest"
