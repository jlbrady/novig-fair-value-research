"""Provider coverage: an absent market key closes a family, it does not qualify one."""

import json

from research.provider_market_coverage import main, market_family


def test_market_family_collapses_keys_and_keeps_the_period():
    assert market_family("h2h") == ("h2h", None)
    assert market_family("spreads") == ("spread", None)
    assert market_family("totals") == ("total", None)
    assert market_family("special_1636268302_moneyline_p1") == ("moneyline", "p1")
    assert market_family("special_1636268302_spread_p1_-4.5") == ("spread", "p1")
    assert market_family("special_1636268302_team_total_p0_home_24.5") == ("team_total", "p0")
    assert market_family("special_1636268302_spread_p0_alt_-10.5") == ("spread", "p0")
    assert market_family("special_1636268302_total_p3") == ("total", "p3")
    # a tennis set market is its own family, not a period of the moneyline
    assert market_family("special_1636833812_1st_set_winner") == ("1st_set_winner", None)


class StubResponse:
    status_code = 200

    def __init__(self, payload):
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


def payload(*market_keys):
    return {
        "success": True,
        "data": [
            {
                "id": "1",
                "bookmakers": [
                    {"key": "pinnacle", "markets": [{"key": key} for key in market_keys]}
                ],
            }
        ],
    }


class StubHttp:
    def __init__(self, markets):
        self.markets = markets
        self.calls = 0

    def get(self, url, params=None, headers=None):
        self.calls += 1
        return StubResponse(payload(*self.markets))

    def close(self):
        return None


class StubStore:
    def __init__(self):
        self.records = []

    def raw(self, provider, body, received, metadata=None):
        self.records.append((provider, metadata))
        return "stub"


def test_player_props_and_later_periods_are_absent(tmp_path):
    # a provider board with game, first-half and first-quarter markets but no props or 2H
    markets = [
        "h2h",
        "special_1_spread_p1_-3",
        "special_1_total_p1_23.5",
        "special_1_total_p3_9.5",
    ]
    http, store = StubHttp(markets), StubStore()
    out = tmp_path / "coverage.json"
    result = main(
        targets=("nfl:NFL",),
        out=out,
        http=http,
        store=store,
        key="test-key",
    )
    verdicts = result["wide_family_verdicts"]
    assert verdicts["KXNFLRECYDS"]["possible_source_present"] is False
    assert verdicts["KXNFL2HSPREAD"]["possible_source_present"] is False
    assert verdicts["KXNFL1HSPREAD"]["possible_source_present"] is True
    assert verdicts["KXNFL1HTOTAL"]["possible_source_present"] is True
    assert result["requests_used"] == 1
    assert store.records[0][0] == "owls_insight"
    assert json.loads(out.read_text())["periods_by_target"]["nfl:NFL"] == ["p1", "p3"]


def test_a_provider_prop_family_would_flip_the_verdict(tmp_path):
    markets = ["h2h", "special_1_player_receiving_yards"]
    http, store = StubHttp(markets), StubStore()
    result = main(
        targets=("nfl:NFL",),
        out=tmp_path / "coverage.json",
        http=http,
        store=store,
        key="test-key",
    )
    assert result["wide_family_verdicts"]["KXNFLRECYDS"]["possible_source_present"] is True
