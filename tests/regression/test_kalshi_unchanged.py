"""Regression: the Kalshi path is byte-for-byte unchanged by the Novig/ProphetX work.

The golden file was produced by ``kalshi_snapshot.py`` against commit 5633265 (before the
change). Census rows, ``assess_row`` decisions, ``paper_key`` values and ``process_scan_rows``
output must be identical.
"""

import json
from pathlib import Path

from tests.regression.kalshi_snapshot import snapshot

GOLDEN = Path(__file__).resolve().parents[1] / "fixtures" / "kalshi_regression" / "golden.json"


def test_kalshi_census_assess_paper_key_and_paper_entries_are_unchanged(monkeypatch):
    golden = json.loads(GOLDEN.read_text())
    current = snapshot()
    # Additive diagnostic (2026-12-05, nfr.trade_close): rows record Pinnacle's main line. It
    # feeds no decision; every other field must still match the golden file byte for byte.
    for row in current["census_rows"]:
        assert "main_line" in row
        del row["main_line"]
    for section in ("census_rows", "assess_row", "paper_keys", "process_scan_rows"):
        assert current[section] == golden[section], section
    # The snapshot exercises real decisions, not an empty run.
    assert golden["process_scan_rows"]["opened"] == 1
    assert len(golden["census_rows"]) == 2
