"""Integration tests: the $1 best-venue paper strategy across Kalshi, Novig and ProphetX."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from nfr.budget import RequestBudget
from nfr.paper_best import (
    BEST_MAX_OPEN,
    BEST_STRATEGY_ID,
    Candidate,
    assess_candidate,
    process_best,
    rank_key,
    settle_novig_best,
)
from nfr.paper_demo import PAPER_STRATEGY_ID, process_scan_rows, settle_open_paper_trades
from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow
from nfr.services.record import record_scan
from nfr.venues.fees import VenueFees, load_venue_fees
from tests.test_paper_demo import qualifying_row

D = Decimal
NOW = datetime(2026, 9, 18, 12, 5, tzinfo=UTC)


def venue_fees(*, novig_verified=True, leagues=("MLB",)):
    base = load_venue_fees()
    return {
        "kalshi": base["kalshi"],
        "novig": VenueFees(
            venue="novig",
            model="quadratic_taker",
            coefficient=D(0),
            rounding=D("0.00001"),
            fee_verified=novig_verified,
            source="test",
            schedule_version="novig-test",
            settlement_confirmed_leagues=leagues,
        ),
        "prophetx": VenueFees(
            venue="prophetx",
            model="commission_on_net_winnings",
            rate=D("0.02"),
            fee_verified=True,
            source="test",
            schedule_version="prophetx-test",
            settlement_confirmed_leagues=leagues,
        ),
    }


@pytest.fixture
def store(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'best.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    db.init_db(url)
    return url


def kalshi(ask="0.5000", **kw):
    return qualifying_row(ask=ask, fair_probability="0.5600", fee_multiplier="1", **kw)


def venue(name, ask, market="m1", event="e1", **kw):
    row = qualifying_row(ask=ask, fair_probability="0.5600", **kw)
    row.pop("kalshi_ticker", None)
    row.update(
        {
            "venue": name,
            "venue_ticker": f"{name}-{market}",
            "venue_event_ticker": f"{name}-{event}",
            "venue_outcome_id": f"{name}-{market}-home",
        }
    )
    # The equivalent Kalshi contract both venues can settle from.
    row.setdefault("settlement_ref_ticker", f"KXMLBGAME-26SEP18BOSNYY-{event}-{market}")
    row.setdefault("settlement_ref_yes_side", row.get("yes_side") or "HOME")
    if name == "prophetx":
        row.setdefault("venue_quote_age_seconds", "20")  # snapshot prices
    return row


def run_scan(rows, store, now=NOW, fees=None):
    for row in rows:
        row.setdefault("ingested_at", "2026-09-18T12:00:01+00:00")
    summary = record_scan(rows).model_dump(mode="json")
    return process_best(
        rows, summary["outcomes"], now=now, database_url=store, fees_by_venue=fees or venue_fees()
    )


def best_trades(store):
    with db.session_scope(store) as session:
        return list(
            session.scalars(
                select(DemoTradeRow).where(DemoTradeRow.strategy_id == BEST_STRATEGY_ID)
            )
        )


# -- the spec's worked example ---------------------------------------------------------------


def test_the_single_most_lucrative_venue_opens_and_the_others_are_alternatives(store):
    rows = [kalshi("0.5000"), venue("novig", "0.5200"), venue("prophetx", "0.5100")]
    result = run_scan(rows, store)
    assert result["opened"] == 1
    [trade] = best_trades(store)
    assert trade.venue == "prophetx"
    # $10 stake: Q = 10 / 0.51 = 19.60 (to the cent of payout), stake 9.996.
    assert trade.quantity == D("19.60") and trade.stake == D("19.60") * D("0.51")
    assert trade.fee_basis == "expected_commission_at_robust_fair"
    assert trade.entry_expected_return == D("0.044512")
    assert trade.execution_assumption == "assumed_taker_fill_at_observed_ask"
    assert trade.is_simulated is True and trade.entry_observation_id
    profits = {a["venue"]: D(a["expected_profit"]) for a in trade.entry_alternatives}
    # Kalshi: 20 contracts × (0.56 − 0.50 − 0.0175 fee at Q=20); Novig: 19.23 × 0.04.
    assert profits == {"kalshi": D("0.8500"), "novig": D("0.7692")}
    assert D(trade.venue_ref["expected_profit"]) == D("19.60") * D("0.044512")
    by_venue = {d["venue"]: d for d in result["decisions"]}
    assert by_venue["prophetx"]["outcome"] == "opened"
    assert by_venue["kalshi"]["outcome"] == by_venue["novig"]["outcome"] == "rejected"


def test_position_profit_not_ev_per_contract_decides(store):
    # Kalshi and Novig both earn 0.04 per contract; Kalshi's lower ask buys 20 contracts vs 19.23.
    run_scan([venue("novig", "0.5200"), kalshi("0.5000")], store)
    [trade] = best_trades(store)
    assert trade.venue is not None and trade.venue == "kalshi"


def test_kalshi_uses_whole_contracts_and_the_real_ten_dollar_fee(store):
    run_scan([kalshi("0.5000")], store)
    [trade] = best_trades(store)
    assert trade.quantity == 20 and trade.stake == D("10.0000")
    # Kalshi's fee at 20 contracts: ceil(0.07 × 20 × 0.25 to the cent) = $0.35.
    assert trade.entry_fee_per_contract == D("0.0175") and trade.entry_fees_total == D("0.35")


def test_ties_break_by_liquidity_then_venue_order():
    def make(venue, liquidity):
        return Candidate(
            index=0,
            venue=venue,
            qualified=True,
            reason="",
            expected_profit=D("0.05"),
            liquidity=D(liquidity),
        )

    assert min([make("novig", 10), make("kalshi", 5)], key=rank_key).venue == "novig"
    trio = [make("prophetx", 5), make("novig", 5), make("kalshi", 5)]
    assert min(trio, key=rank_key).venue == "kalshi"


# -- one position per event across venues ----------------------------------------------------


def test_a_better_price_later_on_another_venue_never_adds_or_switches(store):
    run_scan([venue("novig", "0.5200")], store)
    later = run_scan([kalshi("0.4000")], store, now=NOW + timedelta(minutes=5))
    assert later["opened"] == 0
    assert [t.venue for t in best_trades(store)] == ["novig"]
    assert "one position per event" in later["decisions"][0]["reason"]


def test_another_side_or_line_in_the_same_scan_does_not_open_a_second(store):
    rows = [kalshi("0.5000"), kalshi("0.5000", side="AWAY")]
    rows += [venue("novig", "0.5100", market="m2")]
    assert run_scan(rows, store)["opened"] == 1


def test_a_start_time_change_cannot_reopen_the_game_through_a_venue_key(store):
    run_scan([venue("novig", "0.5200")], store)
    moved = "2026-10-02T00:05:00+00:00"  # provider moved the start: a new event identity
    later = run_scan(
        [venue("novig", "0.5000", scheduled_start=moved), kalshi("0.4500", scheduled_start=moved)],
        store,
        now=NOW + timedelta(minutes=5),
    )
    assert later["opened"] == 0 and len(best_trades(store)) == 1


def test_a_kalshi_position_blocks_the_same_game_after_a_start_change(store):
    run_scan([kalshi("0.5000")], store)
    moved = "2026-10-02T00:05:00+00:00"
    later = run_scan(
        [kalshi("0.4500", scheduled_start=moved)], store, now=NOW + timedelta(minutes=5)
    )
    assert later["opened"] == 0


# -- gates ------------------------------------------------------------------------------------


def test_an_unverified_fee_schedule_refuses_entry(store):
    result = run_scan([venue("novig", "0.5200")], store, fees=venue_fees(novig_verified=False))
    assert result["opened"] == 0 and "not verified" in result["decisions"][0]["reason"]


def test_an_unconfirmed_league_lifecycle_refuses_entry(store):
    result = run_scan([venue("novig", "0.5200")], store, fees=venue_fees(leagues=("NBA",)))
    assert result["opened"] == 0 and "not confirmed" in result["decisions"][0]["reason"]


def test_a_mapping_audit_midpoint_gap_rejects_the_market(store):
    row = venue("novig", "0.5200", mapping_ok=False, mapping_midpoint_gap="0.31")
    result = run_scan([row], store)
    assert result["opened"] == 0 and "mapping audit" in result["decisions"][0]["reason"]


def test_the_committed_config_opens_only_leagues_read_from_the_filings(store):
    # MLB: Novig's (Ludlow) MLB terms include extra innings; ProphetX's MLB filing was not read.
    result = run_scan(
        [venue("novig", "0.5200"), venue("prophetx", "0.5100")], store, fees=load_venue_fees()
    )
    by_venue = {d["venue"]: d for d in result["decisions"]}
    assert result["opened"] == 1 and by_venue["novig"]["outcome"] == "opened"
    assert "prophetx settlement rules for MLB are not confirmed" in by_venue["prophetx"]["reason"]


def test_not_enough_displayed_size_refuses(store):
    result = run_scan([venue("novig", "0.5200", ask_size_contracts="1.5")], store)
    assert result["opened"] == 0 and "size" in result["decisions"][0]["reason"]


# -- caps -------------------------------------------------------------------------------------


def test_fifty_open_across_venues(store):
    rows = [
        kalshi(index=i)
        if i % 2
        else venue("novig", "0.5200", event=f"e{i}", market=f"m{i}", index=i)
        for i in range(BEST_MAX_OPEN + 3)
    ]
    assert run_scan(rows, store)["opened"] == BEST_MAX_OPEN


@pytest.mark.parametrize("best_first", [False, True])
def test_caps_are_independent_of_ssd_paper_ev(store, best_first):
    row = kalshi("0.5000", ingested_at="2026-09-18T12:00:01+00:00")
    if best_first:
        assert run_scan([dict(row)], store)["opened"] == 1
    assert process_scan_rows([dict(row)], now=NOW, database_url=store)["opened"] == 1
    if not best_first:
        assert run_scan([dict(row)], store)["opened"] == 1  # same contract, held independently
    with db.session_scope(store) as session:
        strategies = sorted(t.strategy_id for t in session.scalars(select(DemoTradeRow)))
    assert strategies == sorted([PAPER_STRATEGY_ID, BEST_STRATEGY_ID])


# -- settlement --------------------------------------------------------------------------------


class NovigResults:
    def __init__(self, status, outcome):
        self.status, self.outcome = status, outcome

    async def settled_market(self, market_id):
        return {
            "status": self.status,
            "outcomes": [{"outcomeId": "novig-m1-home", "status": self.outcome}],
        }


AFTER = datetime(2026, 10, 2, 6, tzinfo=UTC)


@pytest.mark.parametrize(
    ("status", "outcome", "trade_status", "pnl"),
    [
        ("SETTLED", "WIN", "won", D("19.23") - D("19.23") * D("0.52")),
        ("SETTLED", "LOSS", "lost", -(D("19.23") * D("0.52"))),
        ("SETTLED", "PUSH", "open", None),
        ("CLOSED", "TBD", "open", None),
    ],
)
async def test_novig_positions_settle_from_novig_results_only(
    store, status, outcome, trade_status, pnl
):
    run_scan([venue("novig", "0.5200")], store)
    counts = await settle_novig_best(NovigResults(status, outcome), database_url=store, now=AFTER)
    [trade] = best_trades(store)
    assert trade.status == trade_status
    if pnl is not None:
        assert trade.net_pnl == pnl and trade.settlement_source == "novig_market_result"
    if outcome == "PUSH":
        assert trade.settlement_status == "unresolved" and counts["unresolved"] == 1


class KalshiOnly:
    def __init__(self):
        self.read = []

    async def market(self, ticker):
        self.read.append(ticker)
        return {
            "market": {
                "status": "finalized",
                "result": "yes",
                "settlement_ts": "2026-10-02T02:00:00Z",
            }
        }


async def test_kalshi_settlement_never_reads_a_venue_market(store):
    run_scan([venue("novig", "0.5200")], store)
    client = KalshiOnly()
    await settle_open_paper_trades(
        client, database_url=store, now=AFTER, strategy_ids=(PAPER_STRATEGY_ID, BEST_STRATEGY_ID)
    )
    assert client.read == [] and best_trades(store)[0].status == "open"


async def test_kalshi_positions_of_the_best_strategy_settle_with_the_ten_dollar_fee(store):
    run_scan([kalshi("0.5000")], store)
    await settle_open_paper_trades(
        KalshiOnly(), database_url=store, now=AFTER, strategy_ids=(BEST_STRATEGY_ID,)
    )
    [trade] = best_trades(store)
    assert trade.status == "won" and trade.net_pnl == D(20) - D(10) - D("0.35")


# -- budget: venue reads never touch the Owls line ---------------------------------------------


class FakeNovig:
    def __init__(self):
        self.calls = 0

    async def events(self, league):
        self.calls += 1
        return []


async def test_collecting_novig_reserves_only_its_own_line():
    from nfr.domain import Event, Market
    from research.venue_census import collect_novig

    market = Market(
        event=Event(league="NBA", scheduled_start=NOW, home_team="A", away_team="B"),
        market_type="MONEY",
    )
    quote = type("Q", (), {"market": market})()
    budget = RequestBudget({"owls": 6, "kalshi_rest": 40, "novig_rest": 2}, 300)
    await collect_novig(FakeNovig(), budget, {market.key: [quote]}, [])
    assert budget.counts.get("owls", 0) == 0 and budget.counts.get("kalshi_rest", 0) == 0
    assert budget.counts["novig_rest"] == 1


def test_the_runner_adds_a_venue_line_only_when_asked(tmp_path):
    from nfr.runner import AUTHORIZED_LIMITS, load_limits

    assert load_limits(tmp_path / "none.yaml") == AUTHORIZED_LIMITS
    with_novig = load_limits(tmp_path / "none.yaml", ("novig",))
    assert with_novig["owls"] == AUTHORIZED_LIMITS["owls"]
    assert with_novig["kalshi_rest"] == AUTHORIZED_LIMITS["kalshi_rest"]
    assert with_novig["novig_rest"] == 7_200
    with pytest.raises(ValueError):
        load_limits(tmp_path / "none.yaml", ("prophetx",))


def test_assess_candidate_is_pure_and_explains_itself():
    candidate = assess_candidate(venue("novig", "0.9990"), 0, now=NOW, fees_by_venue=venue_fees())
    assert candidate.qualified is False and candidate.reason


async def test_unresolved_novig_positions_are_not_read_again(store):
    run_scan([venue("novig", "0.5200")], store)
    client = NovigResults("SETTLED", "PUSH")
    calls = []
    original = client.settled_market

    async def counted(market_id):
        calls.append(market_id)
        return await original(market_id)

    client.settled_market = counted
    await settle_novig_best(client, database_url=store, now=AFTER)
    await settle_novig_best(client, database_url=store, now=AFTER)
    assert len(calls) == 1 and best_trades(store)[0].settlement_status == "unresolved"


async def test_a_novig_market_unsettled_after_48h_is_unresolved(store):
    run_scan([venue("novig", "0.5200")], store)
    client = NovigResults("OPEN", "TBD")
    counts = await settle_novig_best(client, database_url=store, now=AFTER)
    assert counts["pending"] == 1
    counts = await settle_novig_best(client, database_url=store, now=AFTER + timedelta(days=2))
    assert counts["unresolved"] == 1 and best_trades(store)[0].settlement_status == "unresolved"


def test_a_zero_kalshi_fee_multiplier_is_not_treated_as_missing():
    fees = venue_fees()
    row = {**kalshi("0.5000"), "fee_multiplier": "0"}
    free = assess_candidate(row, 0, now=NOW, fees_by_venue=fees)
    charged = assess_candidate(kalshi("0.5000"), 0, now=NOW, fees_by_venue=fees)
    assert free.fee_per_contract == 0 and charged.fee_per_contract > 0


def test_a_blocked_event_names_the_block_for_every_qualified_venue(store):
    run_scan([kalshi("0.5000")], store)
    result = run_scan([kalshi("0.5000"), venue("novig", "0.5200")], store)
    reasons = {d["venue"]: d["reason"] for d in result["decisions"]}
    assert result["opened"] == 0
    assert all("already held" in reason for reason in reasons.values()), reasons


def test_best_venue_needs_half_a_cent_per_contract_after_fees():
    """Owner, 2026-12-07 (1.2.0): the 0.5c minimum, as for ssd-paper-ev (fair 0.56, no fee)."""
    fees = venue_fees()
    thin = assess_candidate(venue("novig", "0.5560"), 0, now=NOW, fees_by_venue=fees)
    assert thin.qualified is False and "below the 0.5c minimum" in thin.reason
    enough = assess_candidate(venue("novig", "0.5550"), 0, now=NOW, fees_by_venue=fees)
    assert enough.qualified is True
