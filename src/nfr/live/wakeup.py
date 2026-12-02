"""Wake the live executor the moment the runner writes a paper trade (no venue access).

The runner and the executor share the data volume. After the paper step opens a trade, the
runner rewrites a small flag file (:func:`notify`); the executor checks its modification time
every :data:`WAKE_POLL_SECONDS` between cycles (:func:`stamp`) and runs a cycle at once when
it changes, instead of waiting out its full interval (up to 5 s; 2026-12-02 latency review).
Nothing is trusted from the file: the executor still reads the signals from the database and
applies every gate. A missing or unreadable flag only means the executor falls back to its
normal interval.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

WAKE_POLL_SECONDS = 0.25
FLAG_RELATIVE = Path("runner") / "live" / "new_paper_signal"


def flag_path(data_dir: str | Path | None = None) -> Path:
    return Path(data_dir or os.environ.get("DATA_DIR") or "data") / FLAG_RELATIVE


def notify(data_dir: str | Path | None = None) -> None:
    """Mark that a paper trade was just written (atomic replace; never raises)."""

    path = flag_path(data_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(datetime.now(UTC).isoformat() + "\n")
        os.replace(temporary, path)
    except OSError:
        pass


def stamp(data_dir: str | Path | None = None) -> int | None:
    """The flag's modification time in ns, or None if it does not exist."""

    try:
        return flag_path(data_dir).stat().st_mtime_ns
    except OSError:
        return None
