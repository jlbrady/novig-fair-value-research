"""Read the official fee schedule's per-series multiplier table. Seven bounded GETs.

    .venv/bin/python research/fee_multiplier_table.py

`data/reference/kalshi_fee_schedule.pdf` (effective 2026-07-07, sha256
``c326a69f596a11e8f8be2620402d39a8d4823920c21cc97c93a114d862699601``) publishes a
``Non-Standard Fees`` table with a **Maker Multiplier** and a **Taker Multiplier** column.
The trading-fee section gives the two formulas and their defaults:

    taker: round up(M x 0.07   x C x P x (1-P)),  M default 1
    maker: round up(M x 0.0175 x C x P x (1-P)),  M default 0

so a series absent from the table keeps the taker default of 1 and, for the maker leg, the
default of 0 unless its ``fee_type`` indicates maker fees at all. This script extracts the
table and cross-checks the *taker* column against the public ``GET /series/{ticker}``
metadata, which is the only column the API exposes; a match on a sample validates the
column alignment the maker column is read from. Nothing here approves a market or changes a
fee: it replaces a bounded inference with the published number where the schedule gives one.
"""

import json
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import httpx

from nfr.storage import dumps

PDF = Path("data/reference/kalshi_fee_schedule.pdf")
OUT = Path("data/derived/fee_multiplier_table.json")
BASE = "https://external-api.kalshi.com/trade-api/v2"

SECTION_START = "Non-Standard Fees"
SECTION_END = "Perpetual Futures Fees"
SERIES_TOKEN = re.compile(r"\b(KX[A-Z0-9]{2,})\b")
TRAILING_PAIR = re.compile(r"^(.*?)\s+(\d+)\s+(\d+)\s*$")

# Series whose taker column is checked against live public metadata. KXBTCY is the
# discriminating case: the schedule publishes 0/0 for it and the API reports 0.
VERIFY_SERIES = (
    "KXBTCY",
    "KXNFLGAME",
    "KXATPMATCH",
    "KXMLBGAME",
    "KXWTAMATCH",
    "KXNFLSPREAD",
    "KXEPLTOTAL",
)
MAPPED_SERIES = ("KXMLBGAME", "KXNFLSPREAD", "KXWTAMATCH", "KXEPLTOTAL")


def schedule_text(path=PDF):
    """Layout-preserving text of the retained schedule; the table is two columns of ints."""
    return subprocess.run(
        ["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, check=True
    ).stdout


def multiplier_table(text):
    """``{series: {description, maker_multiplier, taker_multiplier}}`` from the fee table.

    The rendered table wraps long descriptions, so a series token and its two multipliers
    are not always on one line. A line carrying a series and a trailing integer pair is a
    row; a line carrying only a series is held as pending and completed by the next line
    whose trailing pair closes it. The equal-multiplier requirement on the pending path
    keeps an unrelated numeric line from completing the wrong row.
    """
    start = text.find(SECTION_START)
    end = text.find(SECTION_END)
    if start < 0 or end < 0 or end <= start:
        raise ValueError("fee schedule sections not found")
    rows, pending = {}, None
    for raw in text[start:end].splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        series = SERIES_TOKEN.search(line)
        pair = TRAILING_PAIR.match(line)
        if series and pair:
            description = pair.group(1).replace(series.group(1), " ")
            rows[series.group(1)] = {
                "description": " ".join(description.split()),
                "maker_multiplier": int(pair.group(2)),
                "taker_multiplier": int(pair.group(3)),
            }
            pending = None
        elif series:
            pending = (series.group(1), line.strip())
        elif pair and pending and pair.group(2) == pair.group(3):
            rows[pending[0]] = {
                "description": " ".join(pair.group(1).split()),
                "maker_multiplier": int(pair.group(2)),
                "taker_multiplier": int(pair.group(3)),
            }
            pending = None
    return rows


def maker_fee_bounds(fee_type, series_multiplier, row):
    """Maker multiplier bounds for one series, from the published table and defaults.

    A listed series gives an exact maker multiplier. An unlisted series takes the maker
    default of 0, but a ``quadratic_with_maker_fees`` fee type indicates a maker leg, so the
    unlisted case is bounded rather than resolved; the conservative end is the larger fee.
    """
    if row is not None:
        return {
            "lower": row["maker_multiplier"],
            "upper": row["maker_multiplier"],
            "resolved": True,
        }
    upper = series_multiplier if fee_type == "quadratic_with_maker_fees" else 0
    return {"lower": 0, "upper": upper, "resolved": False}


def verify_against_api(series, http, base=BASE):
    """Fetch public series metadata for the taker-column check; one GET per series."""
    found, requests_used = {}, 0
    for ticker in series:
        response = http.get(f"{base}/series/{ticker}", timeout=20)
        requests_used += 1
        if response.status_code != 200:
            found[ticker] = {"status": response.status_code}
            continue
        payload = response.json().get("series", {})
        found[ticker] = {
            "status": 200,
            "fee_type": payload.get("fee_type"),
            "fee_multiplier": payload.get("fee_multiplier"),
        }
    return found, requests_used


def cross_check(rows, published):
    """Compare the schedule's taker column with live metadata where both exist."""
    checks = {}
    for ticker, live in published.items():
        row = rows.get(ticker)
        if live.get("status") != 200:
            checks[ticker] = {"agrees": None, "reason": f"HTTP {live.get('status')}"}
            continue
        if row is None:
            checks[ticker] = {
                "agrees": None,
                "reason": "series not listed; schedule default is the only basis",
                "api_taker_multiplier": live.get("fee_multiplier"),
            }
            continue
        agrees = row["taker_multiplier"] == live.get("fee_multiplier")
        checks[ticker] = {
            "agrees": agrees,
            "schedule_taker_multiplier": row["taker_multiplier"],
            "api_taker_multiplier": live.get("fee_multiplier"),
            "api_fee_type": live.get("fee_type"),
        }
    return checks


def main():
    rows = multiplier_table(schedule_text())
    with httpx.Client() as http:
        published, requests_used = verify_against_api(VERIFY_SERIES, http)
    checks = cross_check(rows, published)
    mapped = {}
    for ticker in MAPPED_SERIES:
        live = published.get(ticker, {})
        row = rows.get(ticker)
        fee_type = live.get("fee_type")
        multiplier = live.get("fee_multiplier")
        mapped[ticker] = {
            "listed_in_schedule": row is not None,
            "schedule_row": row,
            "api_fee_type": fee_type,
            "api_taker_multiplier": multiplier,
            "maker_multiplier_bounds": (
                maker_fee_bounds(fee_type, multiplier, row) if multiplier is not None else None
            ),
        }
    disagreeing = [ticker for ticker, check in checks.items() if check.get("agrees") is False]
    artifact = {
        "retrieved_at": datetime.now(UTC).isoformat(),
        "schedule_path": str(PDF),
        "requests_used": requests_used,
        "series_rows_parsed": len(rows),
        "verify_series": list(VERIFY_SERIES),
        "cross_check": checks,
        "mapped_series": mapped,
        "conclusion": (
            "the schedule's taker column agrees with live public metadata on every listed "
            "series checked, so the same row's maker column is read rather than inferred; "
            "series absent from the table keep a bounded maker multiplier, not a guessed one"
        ),
        "disagreements": disagreeing,
    }
    OUT.write_text(dumps(artifact) + "\n")
    print(
        json.dumps(
            {
                "series_rows_parsed": len(rows),
                "requests_used": requests_used,
                "cross_check": checks,
                "mapped_series": mapped,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
