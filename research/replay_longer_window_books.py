"""Replay raw WS frames and compare every recorded ladder; terminal close is inferred."""

import json
from collections import Counter
from datetime import timedelta
from pathlib import Path

from nfr.domain import utc
from nfr.kalshi import Book, SubscriptionBooks
from nfr.storage import dumps


def main():
    root = Path("data")
    s = json.loads((root / "derived/latest_longer_window.json").read_text())
    start, end = utc(s["started_at"]), utc(s["completed_at"])
    books = {
        m["kalshi_market_ticker"]: Book(m["kalshi_market_ticker"], m["kalshi_event_ticker"])
        for m in s["mappings"]
    }
    for book in books.values():
        book.bootstrap_lifecycle("active", "OPEN_PREGAME")
    router = SubscriptionBooks(books.values())
    timeline = []
    for line in (root / "raw/kalshi_ws.jsonl").read_text().splitlines():
        r = json.loads(line)
        stamp = utc(r["received_timestamp"])
        if start - timedelta(seconds=30) <= stamp <= end:
            timeline.append((stamp, 0, json.loads(r["payload"])))
    for line in (root / "derived/longer_window_opportunities.jsonl").read_text().splitlines():
        r = json.loads(line)
        stamp = utc(r["timestamp"])
        if start <= stamp <= end:
            timeline.append((stamp, 1, r))
    timeline.sort(key=lambda r: (r[0], r[1]))
    frames, checked, mismatches, inferred_disconnect = Counter(), 0, 0, False
    for stamp, kind, record in timeline:
        if kind == 0:
            router.apply(record, stamp)
            frames[record.get("type", "unknown")] += 1
        else:
            if record["book_state"] == "DISCONNECTED" and not inferred_disconnect:
                router.disconnect()
                inferred_disconnect = True
            book = books[record["kalshi_market_ticker"]]
            mismatches += (
                dumps(book.records()) != dumps(record["book_levels"])
                or book.state != record["book_state"]
            )
            checked += 1
    result = {
        "raw_frames": dict(frames),
        "checked_decisions": checked,
        "book_mismatches": mismatches,
        "terminal_disconnect_inferred_from_decisions": inferred_disconnect,
        "limitation": "terminal close inferred; mapping pregame state bootstrapped from saved checks; no fill/source-event replay",
    }
    (root / "derived/longer_window_raw_book_replay.json").write_text(dumps(result) + "\n")
    print(dumps(result))
    if mismatches:
        raise ValueError("raw book replay mismatch")


if __name__ == "__main__":
    main()
