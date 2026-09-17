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
