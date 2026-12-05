"""Whole-number (push-capable) lines: ProphetX only, paper and live (owner request 2026-12-05).

A whole-number line refunds the stake on a push. Its fair is Pinnacle's de-vigged price on the
same whole-number line, P(win | no push); the expected profit per contract is
(1 - P(push)) x (fair - ask) - fee; it settles from the two adjacent Kalshi contracts.
"""

import json
from datetime import timedelta
from decimal import Decimal

import pytest

from nfr.config import Risk
from nfr.live.multi_venue import live_size, option_from_summary, trade_options
from nfr.paper_best import settle_prophetx_best, whole_line_result
from nfr.paper_demo import market_eligibility
from nfr.persistence import db
from nfr.providers import normalize
from nfr.sports import profile
from nfr.venues.fees import load_venue_fees
from research import venue_census
from research.venue_census import adjacent_lines, prophetx_rows, push_settlement_refs
from tests.test_backfill_trade_closes import START as NBA_START
from tests.test_backfill_trade_closes import read
from tests.venues.test_best_venue import AFTER, best_trades, run_scan, venue
from tests.venues.test_prophetx import NOW, canonical, pairs_for, snapshot

D = Decimal


@pytest.fixture
def store(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'whole.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    db.init_db(url)
    return url


HARD, EASY = "KXMLBTOTAL-26SEP18BOSNYY-8.5", "KXMLBTOTAL-26SEP18BOSNYY-7.5"


def whole_row(ask="0.4800", push="0.10", **kw):
    """A ProphetX MLB Over 8 row, with its push model and adjacent Kalshi contracts."""

    values = {
        "market_type": "TOTAL",
        "strike": "8",
        "yes_side": "OVER",
        "side": "OVER",
        "push_line": True,
        "push_probability": push,
        "settlement_ref_ticker": HARD,
        "settlement_ref_yes_side": "OVER",
        "settlement_ref_push_ticker": EASY,
        "settlement_ref_push_yes_side": "OVER",
    }
    values.update(kw)
    return venue("prophetx", ask, **values)


# -- the pricer's view never changes --------------------------------------------------------


def test_whole_number_alternates_are_push_lines_and_never_priced_quotes():
    at = NBA_START - timedelta(minutes=5)
    data = json.loads(
        read(at, 224.5, -110, alternates=[(224, -105, -115), (223.5, -120, 100)])["payload"]
    )["data"]
    args = (data, at, at, "raw-1", profile("NBA"))
    kwargs = {"provider": "owls_insight", "odds_format": "american"}
    plain, _ = normalize(*args, **kwargs)
    push: list = []
    quotes, _ = normalize(*args, **kwargs, push_lines=push)
    assert quotes == plain
    assert sorted({str(q.market.strike) for q in quotes}) == ["223.5", "224.5"]
    assert {str(q.market.strike) for q in push} == {"224"}
    assert all(q.provider_metadata["line_source"] == "alternate" for q in push)
    assert all(q.provider_metadata["push_line"] for q in push)


def test_eligibility_admits_a_whole_number_line_only_when_asked_and_flagged():
    row = whole_row()
    assert "push/split" in market_eligibility(row)  # the frozen Kalshi strategy: never
    assert market_eligibility(row, allow_whole_lines=True) is None
    assert "push/split" in market_eligibility({**row, "push_line": False}, allow_whole_lines=True)
    quarter = {**row, "strike": "8.25"}
    assert "push/split" in market_eligibility(quarter, allow_whole_lines=True)


# -- settlement contracts and rows ----------------------------------------------------------


def test_adjacent_lines_are_harder_and_easier_for_the_first_side():
    assert adjacent_lines("TOTAL", D(8)) == {"harder": D("8.5"), "easier": D("7.5")}
    # HOME -4 must win by 5 (covers -4.5) to win; covering only +... -3.5 is a push.
    assert adjacent_lines("SPREAD", D(-4)) == {"harder": D("-4.5"), "easier": D("-3.5")}
    assert adjacent_lines("SPREAD", D(4)) == {"harder": D("3.5"), "easier": D("4.5")}


def test_settlement_contracts_come_from_the_census_matcher_at_the_adjacent_lines(monkeypatch):
    market = canonical(strike=D("206"))
    seen = []

    def fake_proposals(quotes, markets):
        out = []
        for q in quotes:
            if q.market.key in {m.key for m in seen}:
                continue
            seen.append(q.market)
            ticker = f"KXNBATOTAL-206-{q.market.strike}"
            out.append(
                {"market": q.market, "kalshi_market": {"ticker": ticker}, "yes_side": "OVER"}
            )
        return out

    monkeypatch.setattr("nfr.sports.proposals", fake_proposals)
    refs = push_settlement_refs(pairs_for(market), [])
    assert {str(m.strike) for m in seen} == {"206.5", "205.5"}
    [(identity, found)] = refs.items()
    assert identity == venue_census.market_identity(market)
    assert found == {
        "harder": ("KXNBATOTAL-206-206.5", "OVER"),
        "easier": ("KXNBATOTAL-206-205.5", "OVER"),
    }
    # Only one adjacent contract: no settlement source at all.
    monkeypatch.setattr(
        "nfr.sports.proposals", lambda quotes, markets: fake_proposals(quotes[:2], markets)
    )
    seen.clear()
    assert push_settlement_refs(pairs_for(market), []) == {}


def push_pairs_for(market, **odds):
    pairs = pairs_for(market, **odds)
    for quotes in pairs.values():
        for i, q in enumerate(quotes):
            meta = {**q.provider_metadata, "push_line": True, "main_line": str(market.strike)}
            quotes[i] = q.model_copy(update={"provider_metadata": meta})
    return pairs


def test_a_prophetx_whole_number_row_prices_the_push():
    market = canonical(strike=D("206"))
    identity = venue_census.market_identity(market)
    refs = {identity: {"harder": ("HARD", "OVER"), "easier": ("EASY", "OVER")}}
    rows = prophetx_rows(
        {},
        snapshot(),
        NOW,
        Risk(reference_max_age_seconds=120),
        load_venue_fees()["prophetx"],
        [],
        push_pairs=push_pairs_for(market),
        push_refs=refs,
    )
    # The pricer's pairs carried no event: the push pairs still match the ProphetX event.
    assert [r["side"] for r in rows] == ["OVER", "UNDER"]
    over = rows[0]
    assert over["push_line"] is True and over["settlement_gap"] is None
    assert over["settlement_ref_ticker"] == "HARD" and over["settlement_ref_push_ticker"] == "EASY"
    push = D(over["push_probability"])
    assert D("0.01") < push < D("0.04")  # an NBA total lands on one number ~2-3% of games
    fair, ask, fee = (D(over[k]) for k in ("robust_fair_probability", "ask", "fee_per_contract"))
    assert D(over["net_edge"]) == (1 - push) * (fair - ask) - fee
    # Without the adjacent contracts the row says why it cannot settle.
    unsettled = prophetx_rows(
        {},
        snapshot(),
        NOW,
        Risk(reference_max_age_seconds=120),
        load_venue_fees()["prophetx"],
        [],
        push_pairs=push_pairs_for(market),
        push_refs={},
    )
    assert "adjacent Kalshi contracts" in unsettled[0]["settlement_gap"]


# -- paper entry ------------------------------------------------------------------------------


def test_the_paper_position_prices_the_push_and_records_everything_live_needs(store):
    result = run_scan([whole_row()], store)
    assert result["opened"] == 1, result["decisions"]
    [trade] = best_trades(store)
    no_push = D("0.9")
    fee = D("0.02") * (D("0.56") * no_push) * (1 - D("0.48"))
    assert trade.entry_fee_per_contract == fee
    assert trade.entry_expected_return == no_push * (D("0.56") - D("0.48")) - fee
    ref = trade.venue_ref
    assert ref["push_probability"] == "0.10" and ref["robust_fair"] == "0.5600"
    assert ref["settlement_ref_push_ticker"] == EASY


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"push_probability": None}, "no validated push probability"),
        ({"settlement_ref_push_ticker": None}, "adjacent Kalshi contracts"),
        ({"push_line": False}, "push/split"),
    ],
)
def test_a_whole_number_line_without_its_model_or_contracts_refuses(store, overrides, reason):
    result = run_scan([whole_row(**overrides)], store)
    assert result["opened"] == 0
    assert reason in result["decisions"][0]["reason"]


def test_the_push_scales_the_expected_profit_and_never_flips_its_sign():
    # On ProphetX the commission is charged on wins only, so it scales with (1 - P(push)) too:
    # EV = (1 - P(push)) x [(fair - ask) - 2% x fair x (1 - ask)].
    from nfr.paper_best import assess_candidate
    from tests.venues.test_best_venue import NOW as SCAN_NOW
    from tests.venues.test_best_venue import venue_fees

    def ev(push):
        row = whole_row(push=push)
        return assess_candidate(row, 0, now=SCAN_NOW, fees_by_venue=venue_fees()).ev_per_contract

    assert ev("0.50") == ev("0") / 2
    assert ev("0.90") > 0


# -- paper settlement -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("market_type", "selection", "hard", "easy", "expected"),
    [
        ("TOTAL", "OVER", "yes", "yes", "won"),
        ("TOTAL", "OVER", "no", "yes", "push"),
        ("TOTAL", "OVER", "no", "no", "lost"),
        ("TOTAL", "UNDER", "no", "no", "won"),
        ("TOTAL", "UNDER", "no", "yes", "push"),
        ("TOTAL", "OVER", "yes", "no", None),  # impossible: never guessed
        ("TOTAL", "OVER", "scalar", "yes", None),
    ],
)
def test_whole_line_results(market_type, selection, hard, easy, expected):
    assert whole_line_result(market_type, selection, (hard, "OVER"), (easy, "OVER")) == expected


def test_a_spread_settles_through_contracts_whose_yes_side_is_either_team():
    # HOME +4: harder +3.5 is "away wins by more than 3.5" (YES = AWAY), easier +4.5 likewise.
    # Away wins by exactly 4: +3.5 YES, +4.5 NO -> HOME covers only +4.5 -> push.
    assert whole_line_result("SPREAD", "HOME", ("yes", "AWAY"), ("no", "AWAY")) == "push"
    assert whole_line_result("SPREAD", "HOME", ("no", "AWAY"), ("no", "AWAY")) == "won"
    assert whole_line_result("SPREAD", "AWAY", ("yes", "AWAY"), ("yes", "AWAY")) == "won"


class KalshiResults:
    def __init__(self, results, settled="2026-10-02T02:00:00Z"):
        self.results, self.settled, self.read = results, settled, []

    async def market(self, ticker):
        self.read.append(ticker)
        return {
            "market": {
                "status": "finalized",
                "result": self.results[ticker],
                "settlement_ts": self.settled,
            }
        }


@pytest.mark.parametrize(
    ("hard", "easy", "status"),
    [("yes", "yes", "won"), ("no", "yes", "push"), ("no", "no", "lost")],
)
async def test_paper_settles_from_both_adjacent_contracts(store, hard, easy, status):
    run_scan([whole_row()], store)
    client = KalshiResults({HARD: hard, EASY: easy})
    counts = await settle_prophetx_best(client, database_url=store, now=AFTER)
    [trade] = best_trades(store)
    assert sorted(client.read) == sorted([HARD, EASY])
    assert counts["settled"] == 1
    assert trade.status == status
    assert trade.settlement_source == "kalshi_adjacent_contract_results"
    if status == "push":
        assert trade.net_pnl == 0  # the stake comes back and no commission is charged
    if status == "lost":
        assert trade.net_pnl == -trade.stake


async def test_a_pair_is_never_split_across_passes(store):
    run_scan([whole_row()], store)
    client = KalshiResults({HARD: "no", EASY: "yes"})
    counts = await settle_prophetx_best(client, database_url=store, now=AFTER, max_markets=1)
    assert client.read == [] and counts["settled"] == 0
    [trade] = best_trades(store)
    assert trade.status == "open"


# -- live -------------------------------------------------------------------------------------


def whole_summary(**kw):
    values = {
        "qualified": True,
        "venue": "prophetx",
        "ask": "0.4000",
        "ev_per_contract": "0.1400",
        "fee_per_contract": "0.0052",
        "ticker": "px-1",
        "side": "OVER",
        "market_type": "TOTAL",
        "strike": "8",
        "outcome_id": "strike-1",
        "ask_american": "150",
        "settlement_ref_ticker": HARD,
        "venue_quote_age_seconds": "5",
        "push_line": True,
        "push_probability": "0.10",
        "robust_fair": "0.5600",
    }
    values.update(kw)
    return values


def test_live_uses_the_conditional_fair_and_the_push():
    option = option_from_summary(
        whole_summary(), selection="OVER", yes_side="OVER", market_type="TOTAL", strike="8"
    )
    assert option.robust_fair == D("0.5600") and option.push_probability == D("0.10")
    size = live_size(option, load_venue_fees()["prophetx"])
    assert size.reason is None, size.reason
    assert size.ev_per_contract == D("0.9") * (D("0.56") - D("0.40")) - size.fee_per_contract
    # The commission is expected at P(win) = 0.56 x 0.9, never on a push.
    win_fee = size.fee_per_contract * size.contracts / (D("0.56") * D("0.9"))
    assert win_fee == win_fee.quantize(D("0.01"))


def test_live_never_prices_a_whole_number_line_without_its_push_model():
    for missing in ("push_probability", "robust_fair"):
        assert (
            option_from_summary(
                whole_summary(**{missing: None}),
                selection="OVER",
                yes_side="OVER",
                market_type="TOTAL",
                strike="8",
            )
            is None
        )


def test_the_paper_trades_own_live_option_carries_the_push(store):
    run_scan([whole_row()], store)
    [trade] = best_trades(store)

    class MarketStub:
        venue_ticker, yes_side, market_type, strike = None, "OVER", "TOTAL", D(8)

    [option] = trade_options(trade, MarketStub())
    assert option.whole_line and option.push_probability == D("0.10")
    assert option.robust_fair == D("0.5600")
    # Without the push model on record the trade offers no live option at all.
    trade.venue_ref = {**trade.venue_ref, "robust_fair": None}
    assert trade_options(trade, MarketStub()) == []
