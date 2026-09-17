from pathlib import Path

import pytest

from nfr.replay import replay
from nfr.storage import dumps

FIXTURES = Path("tests/fixtures")


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*.json")))
def test_replay_is_deterministic(path):
    if path.stem in {"odds_api", "kalshi_book", "owls_response"}:
        return
    assert dumps(replay(path)) == dumps(replay(path))


@pytest.mark.parametrize(
    "name,reason",
    [
        ("already_repriced", "EDGE_BELOW_THRESHOLD"),
        ("stale_external", "INVALID_REFERENCE:stale/future external data"),
        ("incorrect_mapping", "UNVALIDATED_MAPPING"),
        ("source_disagreement", "INVALID_REFERENCE:source disagreement"),
        ("disconnect", "BOOK_DISCONNECTED"),
        ("lifecycle_transition", "NOT_OPEN_PREGAME"),
        ("suspension", "NOT_OPEN_PREGAME"),
        ("close", "NOT_OPEN_PREGAME"),
        ("illegal_tick", "ILLEGAL_TICK_OR_CROSSED_BOOK"),
        ("missing_snapshot", "BOOK_INITIALIZING"),
    ],
)
def test_stops(name, reason):
    records = replay(FIXTURES / (name + ".json"))
    assert reason in records[-2]["reasons"]
    assert records[-2]["decision"] == "NO_TRADE"


def test_sharp_moves_first_kalshi_follows():
    records = replay(FIXTURES / "sharp_moves_first.json")
    assert records[0]["decision"] == "TRADE_CANDIDATE"
    assert records[2]["best_ask"] > records[0]["best_ask"]
    assert records[2]["raw_edge"] < records[0]["raw_edge"]


def test_persisted_history_contains_candidates_and_rejections(tmp_path):
    from nfr.storage import Store

    records = replay(FIXTURES / "sharp_moves_first.json", Store(tmp_path))
    lines = (tmp_path / "derived/opportunities.jsonl").read_text().splitlines()
    assert len(lines) == len(records)
    assert any("TRADE_CANDIDATE" in line for line in lines)
    assert any("NO_TRADE" in line for line in lines)
    assert (tmp_path / "raw/snapshot.jsonl").exists()
    assert (tmp_path / "normalized/quotes.jsonl").exists()
