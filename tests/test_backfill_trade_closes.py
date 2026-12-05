"""Backfilled closes replay saved Owls reads through the production normaliser. Offline."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from nfr.config import Risk
from nfr.persistence.identity import event_identity_key, public_id
from nfr.storage import dumps
from research.backfill_trade_closes import entry_main_line, replay

START = datetime(2026, 12, 6, 1, 10, tzinfo=UTC)
HOME, AWAY = "Boston Celtics", "New York Knicks"


def read(at, total, over_price, alternates=()):
    """One saved Owls NBA read at ``at``: a total market with optional alternates."""

    stamp = at.isoformat().replace("+00:00", "Z")
    event = {
        "id": "ev-1",
        "sport_key": "basketball_nba",
        "commence_time": START.isoformat().replace("+00:00", "Z"),
        "home_team": HOME,
        "away_team": AWAY,
        "freshness": {"refreshedAt": int(at.timestamp() * 1000), "stale": False},
        "bookmakers": [
            {
                "key": "pinnacle",
                "last_update": stamp,
                "markets": [
                    {
                        "key": "totals",
                        "last_update": stamp,
                        "last_seen": stamp,
                        "outcomes": [
                            {
                                "name": "Over",
                                "price": over_price,
                                "point": total,
                                "alternateLines": [
                                    {"point": p, "price": o, "last_seen": stamp}
                                    for p, o, _ in alternates
                                ],
                            },
                            {
                                "name": "Under",
                                "price": -110,
                                "point": total,
                                "alternateLines": [
                                    {"point": p, "price": u, "last_seen": stamp}
                                    for p, _, u in alternates
                                ],
                            },
                        ],
                    }
                ],
            }
        ],
    }
    payload = {
        "success": True,
        "meta": {"available": True, "freshness": {"ageSeconds": 1, "stale": False}},
        "data": [event],
    }
    return {
        "id": f"raw-{at.timestamp()}",
        "provider": "owls_insight",
        "payload": json.dumps(payload),
        "received_timestamp": at,
        "metadata": {"league": "NBA", "route": "/api/v1/nba/realtime", "status": 200},
    }


def test_replay_keeps_the_last_pre_start_ladder_and_the_entry_main_line(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    entry = START - timedelta(hours=5)
    records = [
        read(entry - timedelta(minutes=10), 221.5, -110),  # the entry's main line
        read(entry + timedelta(minutes=10), 222.5, -110),  # after the entry: ignored for it
        read(START - timedelta(minutes=50), 223.5, -110),
        read(START - timedelta(minutes=2), 224.5, -105, [(222.5, -140, 120)]),
        read(START + timedelta(minutes=1), 230.5, -110),  # after the start: never a close
    ]
    (raw / "owls_insight.jsonl").write_text("".join(dumps(r) + "\n" for r in records))
    wanted = {"NBA": {(HOME, AWAY): [(START, [entry])]}}

    ladders, mains, reads = replay(raw, wanted, Risk(reference_max_age_seconds=90))

    event_id = public_id(event_identity_key("basketball", "NBA", START, HOME, AWAY))
    key = f"{event_id}:TOTAL"
    close = ladders[key]
    assert close.observed_at == START - timedelta(minutes=2)
    assert close.main_strike == Decimal("224.5")
    assert set(close.lines) == {"224.5", "222.5"}
    assert all(line["valid"] for line in close.lines.values())
    assert reads == 3  # the read after the entry and the one after the start were skipped
    assert entry_main_line(mains[key], entry) == Decimal("221.5")
    assert entry_main_line(mains[key], entry - timedelta(hours=2)) is None


def test_a_whole_number_main_line_is_a_close_anchor_but_never_a_priced_quote(tmp_path):
    from nfr.providers import normalize
    from nfr.sports import profile

    at = START - timedelta(minutes=2)
    data = json.loads(read(at, 224, -105)["payload"])["data"]
    args = (data, at, at, "raw-1", profile("NBA"))
    kwargs = {"provider": "owls_insight", "odds_format": "american"}
    plain_quotes, plain_failures = normalize(*args, **kwargs)
    push: list = []
    quotes, failures = normalize(*args, **kwargs, push_lines=push)
    # The pricer's view is unchanged: the 224 total is still refused and never quoted.
    assert quotes == plain_quotes
    assert failures == plain_failures
    assert not [q for q in quotes if q.market.market_type == "TOTAL"]
    assert {q.side for q in push} == {"OVER", "UNDER"}
    assert all(q.market.strike == Decimal(224) for q in push)
    assert all(q.provider_metadata["push_line"] for q in push)

    # The replay keeps it in the closing ladder, marked, as the game's main line.
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "owls_insight.jsonl").write_text(dumps(read(at, 224, -105)) + "\n")
    wanted = {"NBA": {(HOME, AWAY): [(START, [START - timedelta(hours=3)])]}}
    ladders, _mains, _reads = replay(raw, wanted, Risk(reference_max_age_seconds=90))
    event_id = public_id(event_identity_key("basketball", "NBA", START, HOME, AWAY))
    close = ladders[f"{event_id}:TOTAL"]
    assert close.main_strike == Decimal(224)
    assert close.lines["224"]["push"] is True
    assert close.lines["224"]["valid"] is True
