import gzip
import json
import os
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from pydantic import BaseModel


def encode(value):
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, (Decimal, datetime)):
        return str(value) if isinstance(value, Decimal) else value.isoformat()
    raise TypeError(type(value).__name__)


def dumps(value):
    return json.dumps(value, default=encode, sort_keys=True, separators=(",", ":"), allow_nan=False)


class Store:
    """Append-only, single-writer JSONL. Persist raw before parsing; fsync on each record."""

    def __init__(self, root: Path):
        self.root = root

    def append(self, stream, value):
        path = self.root / (stream + ".jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write(dumps(value) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def raw(self, provider, payload, received, metadata=None):
        record = {
            "provider": provider,
            "payload": payload,
            "received_timestamp": received,
            "metadata": metadata or {},
        }
        rid = sha256(dumps(record).encode()).hexdigest()
        self.append("raw/" + provider, {"id": rid, **record})
        return rid


def raw_segments(raw_dir, stream):
    """Every file of a raw stream in time order: rotated ``<stream>-<UTC>.jsonl.gz`` segments
    (see ``scripts/rotate_raw.sh``), then the live ``<stream>.jsonl``."""

    raw_dir = Path(raw_dir)
    compressed = sorted(raw_dir.glob(f"{stream}-*.jsonl.gz"))
    done = {path.with_suffix("") for path in compressed}
    # A renamed segment not yet compressed is read as-is; once its .gz exists (the rotation
    # is about to delete it) only the .gz is read, so no line is counted twice.
    pending = [p for p in sorted(raw_dir.glob(f"{stream}-*.jsonl")) if p not in done]
    live = raw_dir / f"{stream}.jsonl"
    return [*sorted([*compressed, *pending]), *([live] if live.exists() else [])]


def jsonl_segments(path):
    """Every file of the rotated JSONL log whose live file is ``path``, in time order."""

    path = Path(path)
    return raw_segments(path.parent, path.name.removesuffix(".jsonl"))


def iter_jsonl_lines(path):
    """Yield every stored line (bytes) of a rotated JSONL log across all its segments."""

    for segment in jsonl_segments(path):
        opener = gzip.open if segment.suffix == ".gz" else open
        with opener(segment, "rb") as handle:
            yield from handle


def iter_raw_lines(raw_dir, stream):
    """Yield every stored record line (bytes) of a raw stream across all segments."""

    for path in raw_segments(raw_dir, stream):
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rb") as handle:
            yield from handle
