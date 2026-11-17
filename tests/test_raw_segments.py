"""Raw archive readers see each record once while rotation is mid-flight (bug hunt M5)."""

import gzip

from nfr.storage import iter_raw_lines, raw_segments


def test_a_segment_is_read_once_while_its_compressed_copy_is_being_finalized(tmp_path):
    segment = tmp_path / "kalshi_rest-20261115T010000Z.jsonl"
    segment.write_bytes(b"a\nb\n")
    # rotate_raw.sh compresses to .gz.tmp first: invisible to readers
    (tmp_path / "kalshi_rest-20261115T010000Z.jsonl.gz.tmp").write_bytes(b"partial")
    (tmp_path / "kalshi_rest.jsonl").write_bytes(b"c\n")
    assert list(iter_raw_lines(tmp_path, "kalshi_rest")) == [b"a\n", b"b\n", b"c\n"]

    # renamed to .gz, plain file not yet deleted: only the .gz is read
    with gzip.open(tmp_path / "kalshi_rest-20261115T010000Z.jsonl.gz", "wb") as handle:
        handle.write(b"a\nb\n")
    (tmp_path / "kalshi_rest-20261115T010000Z.jsonl.gz.tmp").unlink()
    assert [p.name for p in raw_segments(tmp_path, "kalshi_rest")] == [
        "kalshi_rest-20261115T010000Z.jsonl.gz",
        "kalshi_rest.jsonl",
    ]
    assert list(iter_raw_lines(tmp_path, "kalshi_rest")) == [b"a\n", b"b\n", b"c\n"]
