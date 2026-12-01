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
