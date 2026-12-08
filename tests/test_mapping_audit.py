"""research.mapping_audit catches inverted or misattached mappings in every market family."""

from research.mapping_audit import check_row, proposition

START = "2026-12-06T18:00:00+00:00"


def row(**overrides):
    base = {
        "league": "NFL",
        "market_type": "MONEY",
        "strike": None,
        "yes_side": "HOME",
        "side": "HOME",
        "home_team": "Buffalo Bills",
        "away_team": "Detroit Lions",
        "scheduled_start": START,
    }
    return base | overrides


def rule(text):
    return {"rules_primary": text + " originally scheduled for Dec 6, 2026, then Yes."}


GAME = "the Buffalo vs Detroit Pro Football game"


def checks(r, c):
    return {check for check, _ in check_row(r, c)}


def test_moneyline_correct_and_inverted():
    assert checks(row(), rule(f"If Buffalo wins {GAME}")) == set()
    assert "PROP" in checks(row(), rule(f"If Detroit wins {GAME}"))


def test_spread_line_team_and_anchor():
    good = row(market_type="SPREAD", strike="-3.5", yes_side="HOME", side="AWAY")
    assert checks(good, rule(f"If Buffalo wins by more than 3.5 points in {GAME}")) == set()
    assert "PROP" in checks(good, rule(f"If Buffalo wins by more than 4.5 points in {GAME}"))
    assert "PROP" in checks(good, rule(f"If Detroit wins by more than 3.5 points in {GAME}"))


def test_every_total_wording_parses():
    for text in (
        "If over 45.5 total points are scored in",
        "If Buffalo and Detroit collectively score more than 45.5 points in",
        "If the teams collectively score more than 45.5 points in",
        "If over 45.5 goals are scored in",
    ):
        assert proposition(text + " x")["kind"] == "over", text
    total = row(market_type="TOTAL", strike="45.5", yes_side="OVER", side="UNDER")
    assert checks(total, rule(f"If over 45.5 total points are scored in {GAME}")) == set()
    assert "PROP" in checks(total, rule(f"If over 46.5 total points are scored in {GAME}"))


def test_soccer_draw_and_no_side():
    soccer = row(
        league="EPL",
        home_team="Arsenal",
        away_team="Bournemouth",
        yes_side="DRAW",
        side="NOT_DRAW",
    )
    tie = rule("If Tie is the result of the Arsenal vs Bournemouth professional EPL soccer game")
    assert checks(soccer, tie) == set()
    win = rule("If Arsenal wins the Arsenal vs Bournemouth professional EPL soccer game")
    assert "PROP" in checks(soccer, win)
    assert "SIDE" in checks(soccer | {"side": "HOME"}, tie)


def test_wrong_game_or_date_is_flagged():
    assert "EVENT" in checks(row(), rule("If Buffalo wins the Buffalo vs Miami Pro Football game"))
    late = row(scheduled_start="2026-12-13T18:00:00+00:00")
    assert "DATE" in checks(late, rule(f"If Buffalo wins {GAME}"))


def test_tennis_rules_name_players_by_surname():
    tennis = row(league="ATP", home_team="Daniil Medvedev", away_team="Flavio Cobolli")
    text = "If Daniil Medvedev wins the Medvedev vs Cobolli professional tennis match"
    assert checks(tennis, rule(text)) == set()


def test_settled_trades_use_the_kalshi_reference_side(tmp_path):
    """A ProphetX/Novig position settled from the equivalent Kalshi contract is judged by that
    contract's YES side (2026-12-03: four correct ProphetX settlements were flagged because the
    venue market's own YES side is often the other team)."""

    import json
    import sqlite3

    from research.mapping_audit import audit_trades

    path = tmp_path / "a.db"
    c = sqlite3.connect(path)
    c.execute("create table markets (market_id, yes_side, venue_ticker)")
    c.execute(
        "create table demo_trades (demo_trade_id, market_id, selection, status, settlement_note,"
        " strategy_version, settlement_status, settlement_source, venue_ref)"
    )
    c.execute("insert into markets values ('m1', 'AWAY', '1704785879:219:ML')")
    ref = json.dumps({"settlement_ref_ticker": "KX-ATL", "settlement_ref_yes_side": "HOME"})
    note = "ProphetX position settled from Kalshi KX-ATL result=no (same game, type and line)"
    rows = [
        ("ok", "lost", ref),  # HOME held, Kalshi HOME-yes result no -> lost: correct
        ("bad", "won", ref),  # same facts, recorded as won: a real mismatch
        ("noref", "lost", "{}"),
    ]
    for trade, status, venue_ref in rows:
        c.execute(
            "insert into demo_trades values (?, 'm1', 'HOME', ?, ?, '1.1.0', 'resolved',"
            " 'kalshi_equivalent_contract_result', ?)",
            (trade, status, note, venue_ref),
        )
    c.commit()
    problems = {p["trade"] for p in audit_trades(path)["problems"]}
    assert problems == {"bad", "noref"}


def test_a_team_whose_name_begins_the_opponents_is_still_named_exactly():
    # Kalshi KXNCAAMBGAME-26DEC05CSUCOLO-COLO: a correct mapping the audit once flagged.
    game = "the Colorado St. vs Colorado men's college basketball game"
    colorado = row(league="NCAAB", home_team="Colorado", away_team="Colorado St")
    assert checks(colorado, rule(f"If Colorado wins {game}")) == set()
    assert "PROP" in checks(colorado, rule(f"If Colorado St. wins {game}"))
    inverted = row(league="NCAAB", home_team="Colorado St", away_team="Colorado")
    assert "PROP" in checks(inverted, rule(f"If Colorado wins {game}"))
    spread = colorado | {"market_type": "SPREAD", "strike": "-6.5", "side": "AWAY"}
    assert checks(spread, rule(f"If Colorado wins by more than 6.5 points in {game}")) == set()
    assert "PROP" in checks(spread, rule(f"If Colorado St. wins by more than 6.5 points in {game}"))


def test_pitt_is_pittsburgh_in_kalshi_rules():
    # Kalshi KXNCAAMBTOTAL-26DEC05TARLPITT-148, a correct mapping the audit once flagged.
    total = row(
        league="NCAAB", market_type="TOTAL", strike="147.5", yes_side="OVER", side="OVER",
        home_team="Pitt", away_team="Tarleton St",
    )  # fmt: skip
    text = "If over 147.5 total points are scored in the Tarleton St. vs Pittsburgh men's game"
    assert checks(total, rule(text)) == set()


def test_only_the_checked_markets_are_kept_in_memory(tmp_path):
    """2026-12-08: keeping every listed Kalshi market grew the daily run to ~800 MB."""

    import gzip as _gzip
    import json as _json

    from research.mapping_audit import kalshi_contracts

    raw = tmp_path / "raw"
    raw.mkdir()
    page = {"markets": [{"ticker": f"KX-{i}"} for i in range(50)]}
    record = {"metadata": {"route": "/markets"}, "payload": _json.dumps(page)}
    with _gzip.open(raw / "kalshi_rest-20261208T000000Z.jsonl.gz", "wt") as handle:
        handle.write(_json.dumps(record) + "\n")
    assert set(kalshi_contracts(raw, 2, {"KX-3", "KX-9"})) == {"KX-3", "KX-9"}
    assert len(kalshi_contracts(raw, 2)) == 50


def test_a_run_over_its_memory_cap_stops_and_records_it(tmp_path, monkeypatch):
    import json as _json

    from research import mapping_audit

    (tmp_path / "derived").mkdir()
    caps = []
    monkeypatch.setattr(mapping_audit, "cap_memory", caps.append)

    def too_big(args):
        raise MemoryError

    monkeypatch.setattr(mapping_audit, "run_audit", too_big)
    assert mapping_audit.main(["--data-dir", str(tmp_path), "--max-memory-mb", "500"]) == 2
    assert caps == [500]
    failure = _json.loads((tmp_path / "derived" / "mapping_audit_failure.json").read_text())
    assert "500 MB memory cap" in failure["error"]
    monkeypatch.setattr(mapping_audit, "run_audit", lambda args: 0)
    assert mapping_audit.main(["--data-dir", str(tmp_path)]) == 0
    assert not (tmp_path / "derived" / "mapping_audit_failure.json").exists()
