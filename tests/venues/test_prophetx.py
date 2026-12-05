"""ProphetX paper pricing: payload normalization (real fixture), census rows, entry rules and
settlement from the equivalent Kalshi contract. No network: ProphetX's reader is not in code."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from nfr.config import Risk
from nfr.domain import Event, Market
from nfr.paper_best import BEST_STRATEGY_ID, settle_prophetx_best
from nfr.paper_demo import PAPER_STRATEGY_ID, settle_open_paper_trades
from nfr.persistence import db
from nfr.venues.fees import load_venue_fees
from nfr.venues.prophetx import (
    SNAPSHOT_MAX_AGE_SECONDS,
    is_womens,
    normalize_event,
    read_snapshot,
    selection_ask,
    write_snapshot,
)
from research.venue_census import (
    kalshi_references,
    match_prophetx_events,
    prophetx_line,
    prophetx_rows,
)
from tests.regression.kalshi_snapshot import _quote
from tests.venues.test_best_venue import AFTER, best_trades, run_scan, venue

D = Decimal
FIXTURE = json.loads(
    (
        Path(__file__).resolve().parents[1] / "fixtures" / "prophetx" / "nba_main_lines.json"
    ).read_text()
)
RAW = FIXTURE["events"][0]  # Charlotte Hornets at Boston Celtics, 2026-12-03T00:30Z
START = datetime(2026, 12, 3, 0, 30, tzinfo=UTC)
NOW = START - timedelta(hours=3)


def normalized():
    return normalize_event(RAW["event"], RAW["markets"])


def snapshot(now=NOW, events=None):
    return {
        "fetched_at": (now - timedelta(seconds=20)).isoformat(),
        "leagues": {"NBA": [normalized()] if events is None else events},
    }


TOTAL_LINE = D("206")


@pytest.fixture
def store(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'prophetx.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    db.init_db(url)
    return url


def canonical(market_type="TOTAL", strike=TOTAL_LINE, home="Boston Celtics", start=START):
    event = Event(
        league="NBA", scheduled_start=start, home_team=home, away_team="Charlotte Hornets"
    )
    return Market(event=event, market_type=market_type, strike=strike)


def pairs_for(market, first=-110, second=-110):
    sides = ("OVER", "UNDER") if market.market_type == "TOTAL" else ("HOME", "AWAY")
    return {
        market.key: [_quote(market, sides[0], first, NOW), _quote(market, sides[1], second, NOW)]
    }


def kalshi_row(market, ticker="KXNBATOTAL-26DEC02CHABOS-206", yes_side="OVER"):
    return {
        "league": market.event.league,
        "home_team": market.event.home_team,
        "away_team": market.event.away_team,
        "scheduled_start": market.event.scheduled_start.isoformat(),
        "market_type": market.market_type,
        "strike": str(market.strike) if market.strike is not None else None,
        "kalshi_ticker": ticker,
        "yes_side": yes_side,
    }


def rows_for(market, kalshi=True, snap=None, **odds):
    return prophetx_rows(
        pairs_for(market, **odds),
        snapshot() if snap is None else snap,
        NOW,
        Risk(reference_max_age_seconds=120),
        load_venue_fees()["prophetx"],
        [kalshi_row(market)] if kalshi else [],
    )


# -- normalization of the real payload ---------------------------------------------------------


def test_moneyline_sides_come_from_the_competitor_ids():
    money = [line for line in normalized()["lines"] if line["market_type"] == "MONEY"]
    assert len(money) == 1
    sides = money[0]["sides"]
    assert sides["HOME"]["price"] == "-580" and sides["AWAY"]["price"] == "550"
    assert sides["HOME"]["name"] == "Boston Celtics"


def test_the_spread_strike_is_the_home_handicap_and_sides_mirror():
    for line in [x for x in normalized()["lines"] if x["market_type"] == "SPREAD"]:
        home, away = line["sides"]["HOME"], line["sides"]["AWAY"]
        if home and away:
            assert D(home["strike"]) == D(line["strike"]) == -D(away["strike"])
    assert any(x["strike"] == "-14.5" for x in normalized()["lines"])


def test_totals_map_over_and_under_by_name():
    line = next(x for x in normalized()["lines"] if x["strike"] == "206")
    assert line["market_type"] == "TOTAL"
    assert line["sides"]["OVER"]["price"] == "-115" and line["sides"]["UNDER"]["price"] == "110"


def test_a_side_with_no_price_is_none_not_a_guess():
    line = next(x for x in normalized()["lines"] if x["strike"] == "-19")
    assert line["sides"] == {"HOME": None, "AWAY": None}


def test_main_lines_only_and_both_competitors_required():
    kinds = {x["market_type"] for x in normalized()["lines"]}
    assert kinds == {"MONEY", "SPREAD", "TOTAL"}
    lone = {**RAW["event"], "competitors": RAW["event"]["competitors"][:1]}
    assert normalize_event(lone, RAW["markets"]) is None


def test_the_price_is_the_taker_price_and_value_a_stake():
    ask = selection_ask({"price": -115, "value": "1443.25", "strike_id": "x"}, "OVER")
    assert ask.ask == D(115) / D(215)
    assert ask.size_contracts == D("1443.25") / (D(115) / D(215))
    assert selection_ask({"price": 0, "value": 5, "strike_id": "x"}, "OVER") is None
    assert selection_ask({"price": -115, "value": 0, "strike_id": "x"}, "OVER") is None
    assert selection_ask(None, "OVER") is None


def test_womens_games_are_excluded_by_name():
    assert is_womens({"name": "Notre Dame Women at Villanova Women"})
    assert not is_womens(RAW["event"])


# -- snapshot ---------------------------------------------------------------------------------


def test_snapshot_round_trip_and_staleness(tmp_path):
    path = tmp_path / "prophetx_snapshot.json"
    write_snapshot(snapshot(), path)
    assert read_snapshot(path, now=NOW)["leagues"]["NBA"][0]["home_team"] == "Boston Celtics"
    late = NOW + timedelta(seconds=SNAPSHOT_MAX_AGE_SECONDS)
    assert read_snapshot(path, now=late) is None
    assert read_snapshot(tmp_path / "missing.json", now=NOW) is None
    (tmp_path / "torn.json").write_text("{")
    assert read_snapshot(tmp_path / "torn.json", now=NOW) is None


# -- census rows ------------------------------------------------------------------------------


def test_exact_match_by_teams_league_start_and_line():
    market = canonical()
    assert list(match_prophetx_events({market.key: market}, snapshot())) == [
        market.event.canonical_event_id
    ]
    assert match_prophetx_events({"k": canonical(home="Boston")}, snapshot()) == {}
    far = canonical(start=START + timedelta(hours=3))
    assert match_prophetx_events({"k": far}, snapshot()) == {}
    venue_event = normalized()
    assert prophetx_line(canonical(strike=D("206.5")), venue_event) is None
    assert prophetx_line(canonical("MONEY", None), venue_event)["market_type"] == "MONEY"


def test_a_doubleheader_pairing_is_dropped():
    twin = {**normalized(), "event_id": 1, "scheduled": "2026-12-03T01:30:00Z"}
    events = [normalized(), twin]
    assert match_prophetx_events({"k": canonical()}, snapshot(events=events)) == {}


def test_rows_price_both_sides_and_carry_the_kalshi_settlement_contract():
    rows = rows_for(canonical())
    assert [r["side"] for r in rows] == ["OVER", "UNDER"]
    over = rows[0]
    assert over["venue"] == "prophetx" and D(over["ask"]) == D(115) / D(215)
    assert over["ask_american"] == "-115"
    assert over["settlement_ref_ticker"] == "KXNBATOTAL-26DEC02CHABOS-206"
    assert over["settlement_ref_yes_side"] == "OVER"
    assert over["settlement_supported"] is True and over["settlement_gap"] is None
    assert D(over["venue_quote_age_seconds"]) == 20
    assert over["mapping_ok"] is True
    assert over["fee_basis"] == "expected_commission_at_robust_fair"
    assert "kalshi_ticker" not in over


def test_no_kalshi_equivalent_means_no_settlement_source():
    rows = rows_for(canonical(), kalshi=False)
    assert rows and all(r["settlement_supported"] is False for r in rows)
    assert "no single equivalent Kalshi contract" in rows[0]["settlement_gap"]


def test_two_kalshi_tickers_for_one_line_are_ambiguous():
    market = canonical()
    refs = kalshi_references([kalshi_row(market), kalshi_row(market, ticker="OTHER")])
    assert list(refs.values()) == [None]
    same = kalshi_references([kalshi_row(market), kalshi_row(market)])
    assert list(same.values()) == [("KXNBATOTAL-26DEC02CHABOS-206", "OVER")]


def test_an_inverted_or_one_sided_quote_is_a_mapping_failure():
    inverted = rows_for(canonical(), first=-900, second=600)
    assert all(r["mapping_ok"] is False for r in inverted)
    snap = snapshot()
    line = next(x for x in snap["leagues"]["NBA"][0]["lines"] if x["strike"] == "206")
    line["sides"]["UNDER"] = None
    rows = rows_for(canonical(), snap=snap)
    assert rows[0]["mapping_ok"] is False and rows[0]["mapping_midpoint_gap"] is None


def test_unconfirmed_leagues_and_nfl_moneyline_are_refused():
    event = Event(league="NFL", scheduled_start=START, home_team="Boston Celtics", away_team="X")
    from research.venue_census import prophetx_gap

    fees = load_venue_fees()["prophetx"]
    assert "NFL tie" in prophetx_gap(Market(event=event, market_type="MONEY"), fees, ("t", "HOME"))
    mlb = Event(league="MLB", scheduled_start=START, home_team="A", away_team="B")
    assert "not confirmed" in prophetx_gap(Market(event=mlb, market_type="MONEY"), fees, None)


def test_a_missing_snapshot_yields_no_rows():
    market = canonical()
    assert (
        prophetx_rows(pairs_for(market), None, NOW, Risk(), load_venue_fees()["prophetx"], []) == []
    )


# -- entry rules in the best-venue strategy ----------------------------------------------------


def test_stale_prophetx_prices_refuse(store):
    result = run_scan([venue("prophetx", "0.5100", venue_quote_age_seconds="91")], store)
    assert result["opened"] == 0 and "quote age" in result["decisions"][0]["reason"]


def test_prophetx_without_a_settlement_contract_refuses(store):
    result = run_scan([venue("prophetx", "0.5100", settlement_ref_ticker=None)], store)
    assert result["opened"] == 0
    assert "equivalent Kalshi contract" in result["decisions"][0]["reason"]


def test_a_one_sided_venue_quote_is_named_as_such(store):
    row = venue("prophetx", "0.5100", mapping_ok=False, mapping_midpoint_gap=None)
    result = run_scan([row], store)
    assert "did not quote both sides" in result["decisions"][0]["reason"]


def test_the_position_records_its_settlement_contract(store):
    run_scan([venue("prophetx", "0.5100")], store)
    [trade] = best_trades(store)
    assert trade.venue_ref["settlement_ref_ticker"] == "KXMLBGAME-26SEP18BOSNYY-e1-m1"
    assert trade.venue_ref["settlement_ref_yes_side"] == "HOME"
    assert trade.venue_ref["venue_quote_age_seconds"] == "20"


# -- settlement from the equivalent Kalshi contract --------------------------------------------


class KalshiResult:
    def __init__(self, status="finalized", result="yes", settled="2026-10-02T02:00:00Z"):
        self.payload = {"status": status, "result": result, "settlement_ts": settled}
        self.read = []

    async def market(self, ticker):
        self.read.append(ticker)
        return {"market": self.payload}


Q = D("19.60")  # $10 / 0.51 to the cent of payout
STAKE = Q * D("0.51")


@pytest.mark.parametrize(
    ("client", "status", "pnl"),
    [
        # 2% of 9.604 net = 0.19208, charged as $0.19 (rounded to the cent).
        (KalshiResult(result="yes"), "won", Q - STAKE - D("0.19")),
        (KalshiResult(result="no"), "lost", -STAKE),
        (KalshiResult(status="active", result=""), "open", None),
    ],
)
async def test_prophetx_settles_from_the_kalshi_contract_with_commission(
    store, client, status, pnl
):
    run_scan([venue("prophetx", "0.5100")], store)
    counts = await settle_prophetx_best(client, database_url=store, now=AFTER)
    [trade] = best_trades(store)
    assert client.read == ["KXMLBGAME-26SEP18BOSNYY-e1-m1"]
    assert trade.status == status
    if pnl is not None:
        assert trade.net_pnl == pnl
        assert trade.settlement_source == "kalshi_equivalent_contract_result"
    else:
        assert counts["pending"] == 1


async def test_an_away_position_wins_on_a_kalshi_no(store):
    row = venue("prophetx", "0.5100", side="AWAY", settlement_ref_yes_side="HOME")
    run_scan([row], store)
    await settle_prophetx_best(KalshiResult(result="no"), database_url=store, now=AFTER)
    [trade] = best_trades(store)
    assert trade.selection == "AWAY" and trade.status == "won"


@pytest.mark.parametrize(
    "client",
    [
        KalshiResult(result="scalar"),
        KalshiResult(settled="2026-10-05T02:00:00Z"),  # > 48 h after the start: postponed
    ],
)
async def test_scalar_or_late_kalshi_results_are_unresolved(store, client):
    run_scan([venue("prophetx", "0.5100")], store)
    counts = await settle_prophetx_best(client, database_url=store, now=AFTER)
    [trade] = best_trades(store)
    assert trade.status == "open" and trade.settlement_status == "unresolved"
    assert counts["unresolved"] == 1


async def test_a_closed_market_without_a_result_turns_unresolved_after_48h(store):
    run_scan([venue("prophetx", "0.5100")], store)
    client = KalshiResult(status="closed", result="")
    await settle_prophetx_best(client, database_url=store, now=AFTER)
    assert best_trades(store)[0].settlement_status != "unresolved"
    await settle_prophetx_best(client, database_url=store, now=AFTER + timedelta(days=2))
    assert best_trades(store)[0].settlement_status == "unresolved"


async def test_prophetx_settlement_ignores_other_venues_and_kalshi_ignores_prophetx(store):
    run_scan([venue("novig", "0.5200", event="n1", market="n1", index=1)], store)
    client = KalshiResult()
    counts = await settle_prophetx_best(client, database_url=store, now=AFTER)
    assert client.read == [] and counts["settled"] == 0
    run_scan([venue("prophetx", "0.5100")], store)
    await settle_open_paper_trades(
        client, database_url=store, now=AFTER, strategy_ids=(PAPER_STRATEGY_ID, BEST_STRATEGY_ID)
    )
    assert client.read == []  # the Kalshi pass reads Kalshi markets only


async def test_the_budget_bounds_prophetx_settlement_reads(store):
    from nfr.budget import RequestBudget

    run_scan([venue("prophetx", "0.5100")], store)
    budget = RequestBudget({"kalshi_rest": 0}, 60)
    client = KalshiResult()
    counts = await settle_prophetx_best(client, budget=budget, database_url=store, now=AFTER)
    assert client.read == [] and counts["errors"] == 1


# -- the census step (research.board_census._venue_and_best_step) ------------------------------


async def _census_step(tmp_path, monkeypatch, store, *, with_snapshot):
    from research import board_census as bc

    monkeypatch.setenv("PAPER_ARTIFACT_DIR", str(tmp_path))
    monkeypatch.setattr(bc, "VENUE_ROWS", tmp_path / "venue_census_rows.jsonl")
    if with_snapshot:
        write_snapshot(snapshot(), tmp_path / "prophetx_snapshot.json")
    market = canonical()
    errors, venue_runs, best_runs, step_errors = [], [], [], []
    await bc._venue_and_best_step(
        None,
        None,
        None,
        pairs_for(market),
        [kalshi_row(market)],
        None,
        NOW,
        Risk(reference_max_age_seconds=120),
        ("prophetx",),
        False,
        store,
        errors,
        venue_runs,
        best_runs,
        step_errors,
        0,
    )
    return errors, venue_runs, step_errors


async def test_the_census_reads_prophetx_from_the_snapshot_without_a_request(
    tmp_path, monkeypatch, store
):
    errors, venue_runs, step_errors = await _census_step(
        tmp_path, monkeypatch, store, with_snapshot=True
    )
    assert step_errors == [] and errors == []
    assert venue_runs == [{"rows": 2, "persisted": 2, "candidate_games": 1, "novig_source": None}]
    written = (tmp_path / "venue_census_rows.jsonl").read_text().splitlines()
    assert [json.loads(line)["venue"] for line in written] == ["prophetx", "prophetx"]


async def test_a_missing_snapshot_is_reported_and_never_fails_the_cycle(
    tmp_path, monkeypatch, store
):
    errors, venue_runs, step_errors = await _census_step(
        tmp_path, monkeypatch, store, with_snapshot=False
    )
    assert step_errors == []
    assert errors == [{"venue": "prophetx", "error": "snapshot missing or stale"}]
    assert venue_runs[0]["rows"] == 0


async def test_a_market_that_never_finalizes_is_unresolved_after_48h_and_frees_its_read(store):
    run_scan([venue("prophetx", "0.5100")], store)
    client = KalshiResult(status="active", result="", settled=None)
    await settle_prophetx_best(client, database_url=store, now=AFTER + timedelta(days=2))
    assert best_trades(store)[0].settlement_status == "unresolved"
    await settle_prophetx_best(client, database_url=store, now=AFTER + timedelta(days=3))
    assert len(client.read) == 1  # an unresolved position is not read again


async def test_novig_positions_settle_from_the_kalshi_contract_without_commission(store):
    from nfr.paper_best import settle_from_kalshi_equivalent

    run_scan([venue("novig", "0.5200")], store)
    client = KalshiResult(result="yes")
    counts = await settle_from_kalshi_equivalent(client, database_url=store, now=AFTER)
    [trade] = best_trades(store)
    assert counts["settled"] == 1 and trade.status == "won"
    assert trade.settlement_source == "kalshi_equivalent_contract_result"
    assert "commission" not in trade.settlement_note
    # Novig's taker fee was charged at the fill (0 in the test schedule): P&L = payout - stake.
    assert trade.net_pnl == trade.quantity - trade.stake - trade.entry_fees_total


async def test_the_first_finalized_result_wins_and_the_second_reader_skips(store):
    from nfr.paper_best import settle_from_kalshi_equivalent, settle_novig_best
    from tests.venues.test_best_venue import NovigResults

    run_scan([venue("novig", "0.5200")], store)
    await settle_from_kalshi_equivalent(KalshiResult(result="yes"), database_url=store, now=AFTER)
    won = best_trades(store)[0]
    counts = await settle_novig_best(NovigResults("SETTLED", "LOSS"), database_url=store, now=AFTER)
    assert counts == {"settled": 0, "unresolved": 0, "pending": 0, "errors": 0}
    assert best_trades(store)[0].net_pnl == won.net_pnl  # the first result stands


async def test_novig_waits_two_hours_after_kalshi_so_novigs_own_record_goes_first(store):
    from nfr.paper_best import settle_from_kalshi_equivalent

    run_scan([venue("novig", "0.5200")], store)
    early = datetime(2026, 10, 2, 3, 30, tzinfo=UTC)  # 1.5 h after Kalshi finalized
    counts = await settle_from_kalshi_equivalent(KalshiResult(), database_url=store, now=early)
    assert counts["pending"] == 1 and best_trades(store)[0].status == "open"
    counts = await settle_from_kalshi_equivalent(KalshiResult(), database_url=store, now=AFTER)
    assert counts["settled"] == 1  # 4 h after Kalshi finalized


async def test_a_novig_position_without_a_kalshi_reference_is_left_to_novig(store):
    from nfr.paper_best import settle_from_kalshi_equivalent

    run_scan([venue("novig", "0.5200")], store)
    from nfr.persistence import db as _db
    from nfr.persistence.models import DemoTradeRow

    with _db.session_scope(store) as session:
        trade = session.query(DemoTradeRow).one()
        trade.venue_ref = {k: v for k, v in trade.venue_ref.items() if k != "settlement_ref_ticker"}
    client = KalshiResult()
    counts = await settle_from_kalshi_equivalent(client, database_url=store, now=AFTER)
    assert client.read == [] and counts["unresolved"] == 0
    assert best_trades(store)[0].settlement_status != "unresolved"


async def test_a_bad_record_is_an_error_not_a_silent_skip(store, monkeypatch):
    from nfr import paper_best

    run_scan([venue("prophetx", "0.5100")], store)

    def broken(*args, **kwargs):
        raise ValueError("settlement price must be a contract price in [0, 1]")

    monkeypatch.setattr(paper_best.trading, "settle_demo_trade", broken)
    counts = await settle_prophetx_best(KalshiResult(), database_url=store, now=AFTER)
    assert counts["errors"] == 1 and "settled_elsewhere" not in counts


def test_both_sides_of_a_market_share_one_mapping_verdict(monkeypatch):
    import research.venue_census as census

    real = census.estimate

    def first_valid_only(quotes, side, now, risk):
        fair = real(quotes, side, now, risk)
        return fair if side == "OVER" else fair.model_copy(update={"valid": False})

    monkeypatch.setattr(census, "estimate", first_valid_only)
    rows = rows_for(canonical())
    assert [r["side"] for r in rows] == ["OVER", "UNDER"]
    assert rows[0]["mapping_ok"] is rows[1]["mapping_ok"] is True
    assert rows[0]["mapping_midpoint_gap"] == rows[1]["mapping_midpoint_gap"]


# -- the executor-side reader (fake HTTP; no network) -------------------------------------------


class FakeResponse:
    def __init__(self, status, data):
        self.status_code, self._data = status, data

    def json(self):
        return {"data": self._data}


class FakeProphetX:
    """Serves the real fixture; records every call."""

    def __init__(self, *, expire_in=1200, statuses=None):
        self.calls, self.expire_in, self.statuses = [], expire_in, statuses or {}

    async def post(self, url, json):
        self.calls.append(("POST", url.rsplit("/partner", 1)[1]))
        return FakeResponse(
            200, {"access_token": "tok", "access_expire_time": 1_796_000_000 + self.expire_in}
        )

    async def get(self, url, params, headers):
        path = url.rsplit("/partner", 1)[1]
        self.calls.append(("GET", path))
        assert headers == {"Authorization": "Bearer tok"}
        if path in self.statuses:
            return FakeResponse(self.statuses[path], None)
        if path == "/mm/get_tournaments":
            return FakeResponse(200, {"tournaments": [{"name": "NBA", "id": 132}]})
        if path == "/mm/get_sport_events":
            return FakeResponse(200, {"sport_events": [e["event"] for e in FIXTURE["events"]]})
        return FakeResponse(
            200, {str(e["event"]["event_id"]): e["markets"] for e in FIXTURE["events"]}
        )


def reader_for(http):
    from nfr.venues.prophetx import ProphetXReader

    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    reader = ProphetXReader(
        http, {"access_key": "a", "secret_key": "s"}, sleep=sleep, clock=lambda: 1_796_000_000
    )
    return reader, slept


async def test_the_reader_logs_in_once_and_reads_three_endpoints_paced():
    http = FakeProphetX()
    reader, slept = reader_for(http)
    data = await reader.snapshot(now=NOW)
    assert http.calls == [
        ("POST", "/auth/login"),
        ("GET", "/mm/get_tournaments"),
        ("GET", "/mm/get_sport_events"),
        ("GET", "/v4/mm/get_multiple_markets"),
    ]
    # One request a second for the whole key (every endpoint, the login included): each wait
    # is at least one spacing beyond the previous request's slot.
    assert len(slept) == len(http.calls) - 1
    assert all(b - a >= 1.09 for a, b in zip([0.0, *slept], slept, strict=False))
    events = data["leagues"]["NBA"]
    assert [e["home_team"] for e in events][:1] == ["Boston Celtics"]
    text = json.dumps(data)
    assert "tok" not in text and '"s"' not in text and "secret" not in text


async def test_an_expiring_session_logs_in_again_and_a_401_drops_it():
    http = FakeProphetX(expire_in=60)  # inside the refresh margin: every read re-logs in
    reader, _ = reader_for(http)
    await reader.snapshot(now=NOW)
    assert sum(1 for c in http.calls if c[0] == "POST") >= 2
    http = FakeProphetX(statuses={"/mm/get_sport_events": 401})
    reader, _ = reader_for(http)
    data = await reader.snapshot(now=NOW)
    assert data["errors"] and reader._token is None


async def test_the_reader_refuses_any_path_outside_the_read_list():
    from nfr.venues.prophetx import ProphetXReadError

    reader, _ = reader_for(FakeProphetX())
    for path in ("/v4/mm/submit_order", "/v4/mm/cancel_all_orders", "/partner/wallet/deposit"):
        with pytest.raises(ProphetXReadError):
            await reader._get(path, {})


async def test_a_429_raises_so_the_loop_backs_off_instead_of_writing_an_empty_snapshot():
    # 2026-12-04 review: reported per league, a 429 was retried every pass (3 s) and the
    # empty snapshot looked fresh. It now raises; snapshot_loop waits SNAPSHOT_RETRY_SECONDS.
    from nfr.venues.prophetx import ProphetXRateLimited

    http = FakeProphetX(statuses={"/v4/mm/get_multiple_markets": 429})
    reader, _ = reader_for(http)
    with pytest.raises(ProphetXRateLimited):
        await reader.snapshot(now=NOW)


async def test_every_price_read_failing_raises_rather_than_an_empty_fresh_snapshot():
    from nfr.venues.prophetx import ProphetXRateLimited, ProphetXReadError

    http = FakeProphetX(statuses={"/v4/mm/get_multiple_markets": 500})
    reader, _ = reader_for(http)
    with pytest.raises(ProphetXReadError) as raised:
        await reader.snapshot(now=NOW)
    assert not isinstance(raised.value, ProphetXRateLimited)


def test_the_reader_is_on_with_a_key_file_and_off_only_by_the_owner_switch(tmp_path, monkeypatch):
    from nfr.venues import prophetx

    key = tmp_path / "prophetx.json"
    monkeypatch.setenv("PROPHETX_KEY_PATH", str(key))
    assert prophetx.load_reader(object(), {})[1] == "no ProphetX key file"
    key.write_text(json.dumps({"access_key": "a", "secret_key": "s"}))
    assert prophetx.load_reader(object(), {})[0] is not None
    reader, reason = prophetx.load_reader(object(), {"PROPHETX_PAPER_PRICES": "0"})
    assert reader is None and "off" in reason
    key.write_text("{not json")
    assert prophetx.load_reader(object(), {})[1] == "ProphetX key file unreadable"


class FailingLogin(FakeProphetX):
    async def post(self, url, json):
        self.calls.append(("POST", "/auth/login"))
        return FakeResponse(429, None)


async def test_a_failed_login_stops_the_snapshot_paced_with_no_burst_of_retries():
    from nfr.venues.prophetx import ProphetXLoginError

    http = FailingLogin()
    reader, slept = reader_for(http)
    reader._tournaments = {"NBA": 132, "NHL": 234, "NFL": 31}  # cached from a prior snapshot
    reader._tournaments_at = 1_796_000_000
    with pytest.raises(ProphetXLoginError):
        await reader.snapshot(now=NOW)
    assert http.calls == [("POST", "/auth/login")] and slept == []
    # The failed login holds the key's slot: the next request (any endpoint) waits a spacing.
    await reader.pacer.wait()
    assert slept == [pytest.approx(1.1, abs=0.05)]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1_796_000_000 + 1200, 1_796_000_000 + 1200),
        (1200, 1_796_000_000 + 1200),
        (1_796_000_123_000, 1_796_000_123),
    ],
)
def test_session_expiry_units(value, expected):
    from nfr.venues.prophetx import session_expiry

    assert session_expiry(value, 1_796_000_000) == pytest.approx(expected)


def test_a_non_numeric_expiry_is_a_login_error():
    from nfr.venues.prophetx import ProphetXLoginError, session_expiry

    with pytest.raises(ProphetXLoginError):
        session_expiry("2026-12-03T01:00:00Z", 1_796_000_000)


async def test_an_unzoned_event_time_is_skipped_not_fatal():
    http = FakeProphetX()
    original = http.get

    async def get(url, params, headers):
        response = await original(url, params, headers)
        if url.endswith("/mm/get_sport_events"):
            events = [dict(e) for e in response._data["sport_events"]]
            events[0]["scheduled"] = "2026-12-03T01:00:00"
            response._data = {"sport_events": events}
        return response

    http.get = get
    reader, _ = reader_for(http)
    data = await reader.snapshot(now=NOW)
    assert len(data["leagues"]["NBA"]) == len(FIXTURE["events"]) - 1


async def test_the_snapshot_is_stamped_when_it_started():
    reader, _ = reader_for(FakeProphetX())
    before = datetime.now(UTC)
    data = await reader.snapshot(now=NOW)
    assert before <= datetime.fromisoformat(data["fetched_at"]) <= datetime.now(UTC)


async def test_an_urgent_request_goes_ahead_of_queued_routine_reads():
    import asyncio
    import time
    from itertools import pairwise

    from nfr.venues.prophetx import KeyPacer

    pacer = KeyPacer(spacing=0.1)
    sent: list[tuple[str, float]] = []

    async def request(name, urgent=False, delay=0.0):
        await asyncio.sleep(delay)
        await pacer.wait(urgent=urgent)
        sent.append((name, time.monotonic()))

    await asyncio.gather(
        request("a"), request("b"), request("c"), request("order", urgent=True, delay=0.02)
    )
    # The order goes right after the read already under way; the queued reads follow it.
    assert [name for name, _ in sent][:2] == ["a", "order"]
    assert sorted(name for name, _ in sent) == ["a", "b", "c", "order"]
    times = [at for _, at in sent]
    assert all(later - earlier >= 0.09 for earlier, later in pairwise(times))


def test_the_trader_shares_the_readers_pacer():
    from nfr.live.prophetx_trader import ProphetXTrader

    reader, _ = reader_for(FakeProphetX())
    assert ProphetXTrader(None, reader)._pacer is reader.pacer


def test_a_429_is_retried_in_seconds_backing_off_to_the_outage_wait():
    from nfr.venues.prophetx import SNAPSHOT_RETRY_SECONDS, rate_limit_retry_seconds

    assert [rate_limit_retry_seconds(n) for n in range(1, 7)] == [2, 4, 8, 16, 30, 30]
    assert SNAPSHOT_RETRY_SECONDS == 30
