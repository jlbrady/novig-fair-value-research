"""Does the sharp reference lead the venue, or only describe the venue's own price?

Primary research question 20 (Signal Validity): a priced gap is only interesting if the venue
moves toward the fresh reference afterwards. If instead the venue moves first and the reference
follows, every observed "edge" is the reference catching up to the venue, and no amount of fee
work can rescue the framing.

Two saved datasets, both read-only and offline:

* ``data/derived/longer_window_opportunities.jsonl`` - receipt-timed decision rows from the
  bounded capture windows, with a per-contract-side ``best_bid``/``best_ask`` and a de-vigged
  ``fair_value`` carrying ``valid`` and ``probability``.
* ``data/derived/board_census_rows.jsonl`` - 24 whole-board polls, per matched contract side.

For every side we form

    gap  = fair - venue_mid          (positive: the side looks cheap to buy)
    dfut = venue_mid(t+h) - venue_mid(t)

and ask whether ``dfut`` has the same sign as ``gap`` more often than chance, and how large the
mean movement toward the reference is in per-$1-payout units. Confidence intervals resample
*contract sides*, not rows, because consecutive observations of one contract are not
independent trials.

Offline and deterministic (fixed bootstrap seed). No network requests.
"""

import argparse
import json
import random
import statistics
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from nfr.storage import iter_jsonl_lines

LONGER_WINDOW = Path("data/derived/longer_window_opportunities.jsonl")
CENSUS_ROWS = Path("data/derived/board_census_rows.jsonl")
OUT = Path("data/derived/forward_information.json")
SEED = 20260918


def dec(value):
    return None if value is None else Decimal(str(value))


def parse_ts(value):
    return datetime.fromisoformat(value)


def side_quotes(row):
    """Executable side bid/ask for the row's contract side, from the venue's yes/no book."""
    yes_bid, yes_ask = dec(row.get("venue_yes_bid")), dec(row.get("venue_yes_ask"))
    no_bid, no_ask = dec(row.get("venue_no_bid")), dec(row.get("venue_no_ask"))
    if None in (yes_bid, yes_ask, no_bid, no_ask):
        return None, None
    if row.get("side") == row.get("yes_side"):
        return yes_bid, yes_ask
    return no_bid, no_ask


def load_census_series(path=CENSUS_ROWS):
    """Per contract side, the poll sequence with a valid reference and a two-sided book."""
    series = defaultdict(list)
    # Every rotated segment (scripts/rotate_raw.sh), then the live file.
    for line in iter_jsonl_lines(path):
        row = json.loads(line)
        if not row.get("fair_valid") or row.get("fair_probability") is None:
            continue
        bid, ask = side_quotes(row)
        if bid is None:
            continue
        series[(row["kalshi_ticker"], row["side"])].append(
            {
                "ts": parse_ts(row["poll_started_at"]),
                "mid": (bid + ask) / 2,
                "fair": dec(row["fair_probability"]),
            }
        )
    for rows in series.values():
        rows.sort(key=lambda item: item["ts"])
    return series


def load_longer_window_series(path=LONGER_WINDOW):
    """Per contract side, the receipt-timed sequence with a valid reference and a two-sided book."""
    series = defaultdict(list)
    with Path(path).open() as handle:
        for line in handle:
            row = json.loads(line)
            fair = row.get("fair_value") or {}
            if not fair.get("valid") or row.get("best_bid") is None or row.get("best_ask") is None:
                continue
            side = row.get("kalshi_contract_side")
            probability = dec(fair.get("probability"))
            if side == "no":
                probability = Decimal(1) - probability
            series[(row["kalshi_market_ticker"], side)].append(
                {
                    "ts": parse_ts(row["timestamp"]),
                    "mid": (dec(row["best_bid"]) + dec(row["best_ask"])) / 2,
                    "fair": probability,
                }
            )
    for rows in series.values():
        rows.sort(key=lambda item: item["ts"])
    return series


def pair_time_series(rows, horizon_seconds, min_factor=0.5, max_factor=4.0):
    """Pairs (now, later) with the first later observation inside the horizon window.

    The tolerance band stops a pair from spanning a capture gap and pretending to be a
    continuous forward measurement.
    """
    pairs = []
    for index, now in enumerate(rows):
        for later in rows[index + 1 :]:
            elapsed = (later["ts"] - now["ts"]).total_seconds()
            if elapsed < horizon_seconds * min_factor:
                continue
            if elapsed > horizon_seconds * max_factor:
                break
            pairs.append(
                {
                    "gap": now["fair"] - now["mid"],
                    "dfut": later["mid"] - now["mid"],
                    "dfair": later["fair"] - now["fair"],
                    "elapsed": elapsed,
                }
            )
            break
    return pairs


def pair_polls(rows, horizon_polls):
    """Pairs (poll i, poll i+h) within one contract side's poll sequence."""
    pairs = []
    for index, now in enumerate(rows):
        later_index = index + horizon_polls
        if later_index >= len(rows):
            break
        later = rows[later_index]
        pairs.append(
            {
                "gap": now["fair"] - now["mid"],
                "dfut": later["mid"] - now["mid"],
                "dfair": later["fair"] - now["fair"],
            }
        )
    return pairs


def _sign(value):
    return (value > 0) - (value < 0)


def summarize(pairs):
    """Signal-validity statistics for one horizon, in per-$1-payout units."""
    n = len(pairs)
    if not n:
        return {"pairs": 0}
    non_zero_gap = [pair for pair in pairs if pair["gap"] != 0]
    toward = [float(_sign(pair["gap"]) * pair["dfut"]) for pair in non_zero_gap]
    moved = [pair for pair in pairs if pair["dfut"] != 0]
    agree = [pair for pair in moved if _sign(pair["dfut"]) == _sign(pair["gap"])]
    reverse_moved = [pair for pair in pairs if pair["dfair"] != 0]
    venue_leads = [
        pair for pair in reverse_moved if _sign(pair["dfair"]) == _sign(pair["mid_minus_fair"])
    ]
    # A gap only matters economically if the venue later moves toward it by (at least) the
    # recorded requirement. Counting that directly keeps the headline honest: a positive mean
    # drift smaller than one tick is not a tradable move.
    abs_gaps = sorted(abs(float(pair["gap"])) for pair in pairs)
    cutoff = abs_gaps[-max(1, n // 3)]
    top_tercile = {id(pair) for pair in pairs if abs(float(pair["gap"])) >= cutoff}
    top_toward = [
        float(_sign(pair["gap"]) * pair["dfut"]) for pair in non_zero_gap if id(pair) in top_tercile
    ]
    return {
        "pairs": n,
        "pairs_with_nonzero_gap": len(non_zero_gap),
        "share_gap_zero": round(1 - len(non_zero_gap) / n, 4),
        "share_venue_mid_unchanged": round(1 - len(moved) / n, 4),
        "mean_toward_fair": round(statistics.fmean(toward), 6) if toward else None,
        "median_toward_fair": round(statistics.median(toward), 6) if toward else None,
        "mean_toward_fair_max": round(max(toward), 6) if toward else None,
        "mean_toward_fair_top_gap_tercile": (
            round(statistics.fmean(top_toward), 6) if top_toward else None
        ),
        "count_toward_ge_0_049": sum(1 for value in toward if value >= 0.049),
        "count_toward_ge_0_063": sum(1 for value in toward if value >= 0.063),
        "mean_abs_venue_move": round(
            statistics.fmean([abs(float(pair["dfut"])) for pair in pairs]), 6
        ),
        "sign_agreement": round(len(agree) / len(moved), 4) if moved else None,
        "sign_agreement_n": len(moved),
        "venue_leads_agreement": (
            round(len(venue_leads) / len(reverse_moved), 4) if reverse_moved else None
        ),
        "venue_leads_n": len(reverse_moved),
        "mean_gap_signed": round(statistics.fmean([float(pair["gap"]) for pair in pairs]), 6),
        "max_abs_gap": round(max(abs(float(pair["gap"])) for pair in pairs), 6),
    }


def cluster_bootstrap(pairs, sides, iterations=2000, seed=SEED):
    """Bootstrap over contract sides: CI for the mean toward-fair movement and hit rate."""
    by_side = defaultdict(list)
    for pair, side in sides:
        by_side[side].append(pair)
    keys = sorted(by_side)
    if not keys or not pairs:
        return {}
    rng = random.Random(seed)
    means, hits = [], []
    for _ in range(iterations):
        toward, moved, agree = [], 0, 0
        for _ in keys:
            for pair in by_side[rng.choice(keys)]:
                if pair["gap"] == 0:
                    continue
                toward.append(float(_sign(pair["gap"]) * pair["dfut"]))
                if pair["dfut"] != 0:
                    moved += 1
                    agree += int(_sign(pair["dfut"]) == _sign(pair["gap"]))
        if toward:
            means.append(statistics.fmean(toward))
        if moved:
            hits.append(agree / moved)

    def interval(values):
        if not values:
            return None
        values.sort()
        low = values[int(0.025 * (len(values) - 1))]
        high = values[int(0.975 * (len(values) - 1))]
        return [round(low, 6), round(high, 6)]

    return {
        "sides": len(keys),
        "mean_toward_fair_ci95": interval(means),
        "sign_agreement_ci95": interval(hits),
    }


def analyse_series(series, horizons, pair_fn):
    results = {}
    for label, horizon in horizons.items():
        pairs, sides = [], []
        for side_key, rows in sorted(series.items()):
            for pair in pair_fn(rows, horizon):
                pair["mid_minus_fair"] = -pair["gap"]
                pairs.append(pair)
                sides.append((pair, side_key))
        summary = summarize(pairs)
        summary.update(cluster_bootstrap(pairs, sides))
        summary["horizon"] = label
        results[label] = summary
    return results


def render(result):
    lines = [
        "# Forward information of the sharp reference against the venue's own mid",
        "",
        "Offline analysis of saved captures (no requests). See",
        "docs/agent_research/experiments/2026-09-18_forward_information.md.",
        "",
    ]
    for dataset, horizons in result["datasets"].items():
        lines += [f"## {dataset}", ""]
        for label, summary in horizons.items():
            if not summary.get("pairs"):
                lines.append(f"- {label}: no pairs")
                continue
            lines.append(
                f"- {label}: pairs={summary['pairs']} sides={summary.get('sides')} "
                f"gap!=0={1 - summary['share_gap_zero']:.1%} "
                f"mid unchanged={summary['share_venue_mid_unchanged']:.1%} "
                f"mean toward fair={summary['mean_toward_fair']} "
                f"CI={summary.get('mean_toward_fair_ci95')} "
                f"sign agreement={summary['sign_agreement']} "
                f"CI={summary.get('sign_agreement_ci95')}"
            )
        lines.append("")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--longer-window", default=str(LONGER_WINDOW))
    parser.add_argument("--census", default=str(CENSUS_ROWS))
    parser.add_argument("--out", default=str(OUT))
    parser.add_argument("--bootstrap", type=int, default=2000)
    args = parser.parse_args(argv)

    results = {"bootstrap_seed": SEED, "iterations": args.bootstrap, "datasets": {}}
    if Path(args.longer_window).exists():
        series = load_longer_window_series(args.longer_window)
        results["datasets"]["longer_window_capture"] = analyse_series(
            series, {"60s": 60, "300s": 300, "600s": 600}, pair_time_series
        )
    if Path(args.census).exists():
        series = load_census_series(args.census)
        results["datasets"]["board_census_polls"] = analyse_series(
            series, {"1 poll": 1, "3 polls": 3, "6 polls": 6}, pair_polls
        )
    Path(args.out).write_text(json.dumps(results, indent=1) + "\n")
    print(render(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
