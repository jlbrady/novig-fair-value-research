from research.alias_proposals import event_start, participants, propose


def kalshi(ticker, title):
    return {"event_ticker": ticker, "title": title}


def provider(home, away, commence):
    return {"home_team": home, "away_team": away, "commence_time": commence}


def test_event_start_parses_eastern_ticker_time():
    start = event_start("KXMLBGAME-26SEP172138MINLAA")
    assert start.isoformat() == "2026-09-17T21:38:00-04:00"
    assert start.astimezone(__import__("datetime").timezone.utc).isoformat() == (
        "2026-09-18T01:38:00+00:00"
    )


def test_participants_orders_away_first():
    assert participants("Minnesota vs Los Angeles A") == ("Minnesota", "Los Angeles A")
    assert participants("no separator") is None


def test_propose_pairs_by_exact_start_and_flags_reviewed_agreement():
    events = [kalshi("KXMLBGAME-26SEP172138MINLAA", "Minnesota vs Los Angeles A")]
    board = [provider("Los Angeles Angels", "Minnesota Twins", "2026-09-18T01:38:00Z")]
    result = propose(events, board, "MLB")
    assert len(result["proposals"]) == 2
    statuses = {p["provider"]: p["status"] for p in result["proposals"]}
    assert statuses["Minnesota Twins"] == "MATCHES_REVIEWED_ALIAS"
    assert statuses["Los Angeles Angels"] == "MATCHES_REVIEWED_ALIAS"
    assert result["disagreements"] == []


def test_propose_skips_ambiguous_start_without_proposing():
    events = [kalshi("KXMLBGAME-26SEP181840CHCCIN", "Chicago C vs Cincinnati")]
    board = [
        provider("Chicago Cubs", "Cincinnati Reds", "2026-09-18T22:40:00Z"),
        provider("Chicago White Sox", "Detroit Tigers", "2026-09-18T22:40:00Z"),
    ]
    result = propose(events, board, "MLB")
    assert result["proposals"] == []
    assert result["unmatched"][0]["reason"] == "no unique provider event at the same start"
