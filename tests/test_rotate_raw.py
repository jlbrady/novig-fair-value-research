"""scripts/rotate_raw.sh recovers from a failed run instead of chaining segment names.

2026-11-19: the disk filled, gzip failed after the live file was renamed, and every later
hourly run renamed that segment again (``kalshi_rest-<t1>-<t2>-...jsonl``), leaving a
partial ``.gz.tmp`` behind each time.
"""

import gzip
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from nfr.storage import iter_jsonl_lines, iter_raw_lines

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "rotate_raw.sh"

pytestmark = pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("bash", "flock", "gzip")),
    reason="needs bash, flock and gzip",
)


def run(data, **env):
    return subprocess.run(
        ["bash", str(SCRIPT), str(data)],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": "/usr/bin:/bin", "MIN_BYTES": "4", "FREE_RESERVE_BYTES": "0", **env},
    )


def test_recovers_a_chained_segment_and_rotates_only_live_files(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    chained = "kalshi_rest-20261118T231701Z-20261119T001701Z-20261119T011701Z.jsonl"
    (raw / chained).write_bytes(b"old1\nold2\n")
    (raw / "kalshi_rest-20261118T231701Z.jsonl.gz.tmp").write_bytes(b"partial")
    (raw / "kalshi_rest-20261118T231701Z-20261119T001701Z.jsonl.gz.tmp").write_bytes(b"x")
    (raw / "kalshi_rest.jsonl").write_bytes(b"new1\n")
    derived = tmp_path / "derived"
    derived.mkdir()
    (derived / "board_census_rows.jsonl").write_bytes(b"row1\nrow2\n")

    result = run(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr

    names = sorted(p.name for p in raw.iterdir())
    assert "kalshi_rest-20261118T231701Z.jsonl.gz" in names
    assert not [n for n in names if n.endswith(".tmp")]
    # A chained name holds more than one segment timestamp. (Counting "2026" also matched
    # a fresh segment stamped at 20:26 UTC, e.g. kalshi_rest-20261205T202651Z.)
    assert not [n for n in names if len(re.findall(r"\d{8}T\d{6}Z", n)) > 1]
    assert "kalshi_rest.jsonl" not in names  # rotated: over MIN_BYTES
    assert list(iter_raw_lines(raw, "kalshi_rest")) == [b"old1\n", b"old2\n", b"new1\n"]
    assert list(iter_jsonl_lines(derived / "board_census_rows.jsonl")) == [b"row1\n", b"row2\n"]
    assert not (derived / "board_census_rows.jsonl").exists()
    status = json.loads((tmp_path / "ops" / "rotation.json").read_text())
    assert status["exit_code"] == 0 and status["finished_at"]

    # A second run finds only compressed segments and renames nothing.
    before = sorted(p.name for p in raw.iterdir())
    assert run(tmp_path).returncode == 0
    assert sorted(p.name for p in raw.iterdir()) == before


def test_skips_compression_without_free_space_and_keeps_the_segment(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "owls_insight.jsonl").write_bytes(b"a\nb\n")

    result = run(tmp_path, FREE_RESERVE_BYTES=str(10**18))
    assert result.returncode == 1
    assert "skipped" in result.stdout
    assert json.loads((tmp_path / "ops" / "rotation.json").read_text())["exit_code"] == 1
    plain = [p for p in raw.iterdir() if p.suffix == ".jsonl"]
    assert len(plain) == 1 and plain[0].name.startswith("owls_insight-")
    assert not list(raw.glob("*.gz*"))

    # The next run, with space, finishes that segment under its own name.
    assert run(tmp_path).returncode == 0
    assert [p.name for p in raw.iterdir()] == [plain[0].name + ".gz"]
    assert gzip.decompress((raw / (plain[0].name + ".gz")).read_bytes()) == b"a\nb\n"
