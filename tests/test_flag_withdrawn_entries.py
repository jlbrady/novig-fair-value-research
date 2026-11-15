"""Post-hoc audit of paper entries priced from withdrawn Pinnacle alternate lines."""

from decimal import Decimal as D

from scripts.flag_withdrawn_entries import classify

HOME, AWAY = "Cleveland Cavaliers", "Dallas Mavericks"


def spread_market(home_alts, away_alts, main=8):
    return {
        "key": "spreads",
        "last_seen": "2026-11-15T00:16:44Z",
        "outcomes": [
            {"name": HOME, "point": main, "alternateLines": home_alts},
            {"name": AWAY, "point": -main, "alternateLines": away_alts},
        ],
    }


def test_dal_cle_withdrawn_line_is_flagged():
    market = spread_market(
        [{"point": -4.5, "price": 140, "last_seen": "2026-11-14T09:44:20Z"}],
        [{"point": 4.5, "price": -170, "last_seen": "2026-11-15T00:16:44Z"}],
    )
    assert classify(market, "SPREAD", D("-4.5"), HOME, AWAY) == "withdrawn"


def test_fresh_alternate_main_and_missing_lines():
    market = spread_market(
        [{"point": 7.5, "price": 108, "last_seen": "2026-11-15T00:16:30Z"}],
        [{"point": -7.5, "price": -122, "last_seen": "2026-11-15T00:16:44Z"}],
    )
    assert classify(market, "SPREAD", D("7.5"), HOME, AWAY) == "alternate"
    assert classify(market, "SPREAD", D(8), HOME, AWAY) == "main"
    assert classify(market, "SPREAD", D("6.5"), HOME, AWAY) == "missing"


def test_totals_compare_both_sides_at_the_same_point():
    market = {
        "key": "totals",
        "last_seen": "2026-11-15T00:16:44Z",
        "outcomes": [
            {
                "name": "Over",
                "point": 229,
                "alternateLines": [
                    {"point": 226.5, "price": 120, "last_seen": "2026-11-14T20:00:00Z"}
                ],
            },
            {
                "name": "Under",
                "point": 229,
                "alternateLines": [
                    {"point": 226.5, "price": -140, "last_seen": "2026-11-15T00:16:44Z"}
                ],
            },
        ],
    }
    assert classify(market, "TOTAL", D("226.5"), HOME, AWAY) == "withdrawn"
