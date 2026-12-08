"""Pinnacle closing ladders of any games, rebuilt from the saved Owls reads (zero requests).

    nice -n 19 python research/replay_closing_ladders.py games.json ladders.json

``games.json``: a list of ``{"league", "home", "away", "start"}``. Writes the closing ladder
of each game's moneyline, spread and total (the last read in the hour before the start) in
the ``reference_ladders`` shape, for ``research/replay_research_strategies.py --ladders``.
It is ``research/backfill_trade_closes.replay``, the production normaliser and ladder builder,
for games no paper trade held (the runner kept ladders only from 2026-12-05). Nothing is
written to the database.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from nfr.config import Risk, Settings
from research.backfill_trade_closes import replay


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("games", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args(argv)
    wanted: dict[str, dict] = defaultdict(lambda: defaultdict(list))
    for game in json.loads(args.games.read_text()):
        start = datetime.fromisoformat(game["start"])
        wanted[game["league"]][(game["home"], game["away"])].append((start, []))
    ladders, _, reads = replay(Settings().data_dir / "raw", wanted, Risk())
    out = [
        {
            "ladder_id": key,
            "event_id": key.rsplit(":", 1)[0],
            "market_type": key.rsplit(":", 1)[1],
            "observed_at": ladder.observed_at.isoformat(),
            "main_strike": str(ladder.main_strike) if ladder.main_strike is not None else None,
            "game_total": str(ladder.game_total) if ladder.game_total is not None else None,
            "lines": ladder.lines,
        }
        for key, ladder in ladders.items()
    ]
    args.out.write_text(json.dumps(out, default=str))
    print(
        json.dumps(
            {"games": sum(len(g) for g in wanted.values()), "reads": reads, "ladders": len(out)}
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
