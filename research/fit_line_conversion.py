"""Fit and validate ``config/line_conversion.json`` from Pinnacle ladders (``extract_ladders``).

    .venv/bin/python research/fit_line_conversion.py data/derived/ladders.csv[.gz]

Zero provider requests. For every league and market type:

1. Pairs: in each ladder snapshot, the main line (anchor) against every other half-point line
   (target) of the same snapshot. Each pair implies a normal sigma; ``sigma = a + b * game
   total`` is their trimmed least-squares fit.
2. Key-number weights ``w(k)``: the probability Pinnacle puts between adjacent half-point lines
   (``P(X = k)``) over what that normal gives, median over snapshots, kept with >= 30 readings.
3. Validation: 5 folds by game. Each fold's parameters are fitted without its games, and the
   production code (``nfr.line_conversion.convert_probability``) predicts the held-out lines
   from their main line. The error by conversion distance is written next to the parameters;
   ``max_points`` is the furthest distance band before the first one that fails: a band is
   judged only with at least ``MIN_BAND_PAIRS`` held-out pairs, and passes with a mean absolute
   error within ``MAX_BAND_ERROR`` and a mean error (bias) within ``MAX_BAND_BIAS``.
4. Whole-number anchors: snapshots whose main line is a whole number (it can push; its
   de-vigged price is "wins, given no push") are validated the same way, on the same folds
   and parameters, predicting the snapshot's half-point lines from that main line.
   ``push_max_points`` comes from the same band rule. These lines never enter the fit.

Plain Python (the production image has no numpy), so it is slow: a few minutes.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
import random
import statistics
import sys
from collections import defaultdict
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path

from nfr.line_conversion import convert_probability

OUT = Path("config/line_conversion.json")
GROUPS = [
    ("NFL", "SPREAD"), ("NFL", "TOTAL"), ("NCAAF", "SPREAD"), ("NCAAF", "TOTAL"),
    ("NBA", "SPREAD"), ("NBA", "TOTAL"), ("NCAAB", "SPREAD"), ("NCAAB", "TOTAL"),
    ("NHL", "SPREAD"), ("NHL", "TOTAL"),
]  # fmt: skip
FOLDS = 5
TEST_PAIRS_PER_FOLD = 600
BANDS = [(0, 1), (1, 2), (2, 3.5), (3.5, 7), (7, 14)]
MIN_BAND_PAIRS = 100
MAX_BAND_ERROR = 0.02
MAX_BAND_BIAS = 0.005
MIN_WEIGHT_READINGS = 30
NORMAL = statistics.NormalDist()


def _x(market_type, point):
    return -point if market_type == "SPREAD" else point


def load(path):
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt") as handle:
        rows = list(csv.DictReader(handle))
    totals = defaultdict(list)
    for row in rows:
        if row["market"] == "totals" and row["is_main"] == "1":
            totals[row["event"]].append(float(row["main_point"]))
    game_total = {event: statistics.median(values) for event, values in totals.items()}
    snaps, push_mains = defaultdict(list), {}
    for row in rows:
        league = row["league"]
        if league == "NCAA":  # early extracts: tell college sports apart by the game total
            total = game_total.get(row["event"])
            league = None if total is None else ("NCAAB" if total > 100 else "NCAAF")
        point = float(row["point"])
        if league is None:
            continue
        market_type = "TOTAL" if row["market"] == "totals" else "SPREAD"
        key = (league, market_type, row["event"], row["seen"])
        if point % 1 == 0 and row["is_main"] == "1":
            push_mains[key] = (_x(market_type, point), float(row["p_first"]), point)
        if abs(point) % 1 != 0.5:
            continue
        snaps[key].append(
            (_x(market_type, point), float(row["p_first"]), row["is_main"] == "1", point)
        )
    return snaps, game_total, push_mains


def push_pairs_of(snaps, game_total, push_mains):
    """Whole-number main line (anchor) against each half-point line of the same snapshot."""

    out = defaultdict(list)
    for key, (x0, s0, p0) in push_mains.items():
        league, market_type, event, _seen = key
        total = game_total.get(event)
        if total is None or not 0.03 < s0 < 0.97:
            continue
        for x, s, _is_main, point in snaps.get(key, []):
            out[(league, market_type)].append((event, x0, s0, p0, x, s, point, total))
    return out


def fold_of(event):
    return int(hashlib.md5(event.encode()).hexdigest(), 16) % FOLDS


def pairs_of(snaps, game_total):
    out = defaultdict(list)
    for (league, market_type, event, _seen), lines in snaps.items():
        main = [line for line in lines if line[2]]
        total = game_total.get(event)
        if len(main) != 1 or total is None:
            continue
        x0, s0, _, p0 = main[0]
        if not 0.03 < s0 < 0.97:
            continue
        for x, s, is_main, point in lines:
            if not is_main:
                out[(league, market_type)].append((event, x0, s0, p0, x, s, point, total))
    return out


def fit_sigma(pairs):
    """Trimmed least squares of the pair-implied normal sigma on the game total."""

    data = []
    for _, x0, s0, _, x, s, _, total in pairs:
        if not 0.01 < s < 0.99:
            continue
        dz = NORMAL.inv_cdf(1 - s) - NORMAL.inv_cdf(1 - s0)
        if abs(dz) > 0.05:
            sigma = (x - x0) / dz
            if 0.3 < sigma < 60:
                data.append((total, sigma))
    data.sort(key=lambda item: item[1])
    trim = len(data) // 20
    data = data[trim : len(data) - trim] or data
    totals = [t for t, _ in data]
    sigmas = [s for _, s in data]
    mean_t, mean_s = statistics.fmean(totals), statistics.fmean(sigmas)
    var_t = sum((t - mean_t) ** 2 for t in totals)
    b = sum((t - mean_t) * (s - mean_s) for t, s in data) / var_t if var_t else 0.0
    return mean_s - b * mean_t, b, statistics.median(sigmas)


def fit_weights(snaps, game_total, league, market_type, a, b, events):
    spread = market_type == "SPREAD"
    ratios = defaultdict(list)
    for (lg, mt, event, _seen), lines in snaps.items():
        if lg != league or mt != market_type or event not in events:
            continue
        total = game_total.get(event)
        main = [line for line in lines if line[2]]
        if total is None or len(main) != 1:
            continue
        sigma = min(max(a + b * total, 0.3), 60)
        x0, s0 = main[0][0], main[0][1]
        if not 0.01 < s0 < 0.99:
            continue
        mu = x0 - sigma * NORMAL.inv_cdf(1 - s0)
        ordered = sorted(lines)
        for (xa, sa, *_), (xb, sb, *_) in pairwise(ordered):
            if xb - xa != 1:
                continue
            k = round(xa + 0.5)
            expected = NORMAL.cdf((xb - mu) / sigma) - NORMAL.cdf((xa - mu) / sigma)
            if expected > 0.005:
                ratios[abs(k) if spread else k].append((sa - sb) / expected)
    weights = {
        str(k): round(statistics.median(values), 3)
        for k, values in sorted(ratios.items())
        if len(values) >= MIN_WEIGHT_READINGS and (not spread or k != 0)
    }
    return weights


def fit(snaps, game_total, league, market_type, pairs, events):
    a, b, sigma = fit_sigma([p for p in pairs if p[0] in events])
    weights = fit_weights(snaps, game_total, league, market_type, a, b, events)
    return {"a": round(a, 4), "b": round(b, 6), "sigma": round(sigma, 4), "weights": weights}


def _predict(params, market_type, sample, errors):
    for event, _x0, s0, p0, _x, s, point, total in sample:
        predicted = convert_probability(
            params,
            market_type,
            anchor_strike=p0,
            anchor_probability=s0,
            target_strike=point,
            game_total=total,
        )
        if predicted is None:
            continue
        distance = abs(point - p0)
        band = next((band for band in BANDS if band[0] < distance <= band[1]), None)
        if band is not None:
            errors[band].append((predicted - s, s0 - s, event))


def validate(snaps, game_total, league, market_type, pairs, push_pairs=()):
    """(table, max_points) for half-point anchors and the same for whole-number anchors."""

    rng, push_rng = random.Random(0), random.Random(1)
    errors, push_errors = defaultdict(list), defaultdict(list)
    for fold in range(FOLDS):
        train = {p[0] for p in pairs if fold_of(p[0]) != fold}
        test = [p for p in pairs if fold_of(p[0]) == fold]
        if not train or not test:
            continue
        params = fit(snaps, game_total, league, market_type, pairs, train)
        _predict(params, market_type, rng.sample(test, min(len(test), TEST_PAIRS_PER_FOLD)), errors)
        push_test = [p for p in push_pairs if fold_of(p[0]) == fold]
        _predict(
            params,
            market_type,
            push_rng.sample(push_test, min(len(push_test), TEST_PAIRS_PER_FOLD)),
            push_errors,
        )
    return _bands(errors), _bands(push_errors)


def _bands(errors):
    table = {}
    for band in BANDS:
        values = errors.get(band, [])
        if not values:
            continue
        table[f"{band[0]}-{band[1]}"] = {
            "pairs": len(values),
            "games": len({event for *_, event in values}),
            "mean_abs_error": round(statistics.fmean(abs(e) for e, _, _ in values), 5),
            "bias": round(statistics.fmean(e for e, _, _ in values), 5),
            "unconverted_mean_abs_error": round(statistics.fmean(abs(n) for _, n, _ in values), 5),
        }
    max_points = 0.0
    for band in BANDS:
        row = table.get(f"{band[0]}-{band[1]}")
        if row is None or row["pairs"] < MIN_BAND_PAIRS:
            continue  # too few held-out lines at this distance to judge it either way
        if row["mean_abs_error"] > MAX_BAND_ERROR or abs(row["bias"]) > MAX_BAND_BIAS:
            break
        max_points = band[1]
    return table, max_points


def main(argv=None):
    path = Path((argv or sys.argv[1:])[0])
    snaps, game_total, push_mains = load(path)
    pairs = pairs_of(snaps, game_total)
    push_pairs = push_pairs_of(snaps, game_total, push_mains)
    models, seen = {}, [key[3] for key in snaps]
    for league, market_type in GROUPS:
        group = pairs.get((league, market_type), [])
        events = {p[0] for p in group}
        if len(events) < 20:
            print(f"{league}:{market_type}: {len(events)} games, not fitted")
            continue
        (table, max_points), (push_table, push_max_points) = validate(
            snaps, game_total, league, market_type, group, push_pairs.get((league, market_type), [])
        )
        params = fit(snaps, game_total, league, market_type, group, events)
        if max_points == 0:
            print(f"{league}:{market_type}: no distance band passed validation; not used")
            continue
        models[f"{league}:{market_type}"] = {
            **params,
            "max_points": max_points,
            "push_max_points": push_max_points,
            "fitted_games": len(events),
            "fitted_pairs": len(group),
            "validation": table,
            "push_validation": push_table,
        }
        print(f"{league}:{market_type}", json.dumps(models[f"{league}:{market_type}"]))
    stamp = datetime.now(UTC).strftime("%Y-%m-%d")
    config = {
        "version": f"line-conversion-v2-{stamp}",
        "fitted_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "source": "Pinnacle ladders from saved Owls payloads (research/extract_ladders.py)",
        "ladder_reads": {"first": min(seen), "last": max(seen), "snapshots": len(snaps)},
        "method": (
            "weighted discrete normal; sigma = a + b * game total; key-number weights w(k) "
            "(|k| for spreads, no ties); validated 5-fold by game with the production code; "
            f"max_points = furthest distance before the first band (with >= {MIN_BAND_PAIRS} "
            f"held-out pairs) whose mean absolute error exceeds {MAX_BAND_ERROR} or whose bias "
            f"exceeds {MAX_BAND_BIAS}; push_max_points: the same rule for whole-number anchors "
            "(their price read as wins given no push)"
        ),
        "models": models,
    }
    OUT.write_text(json.dumps(config, indent=1, sort_keys=True) + "\n")
    print("wrote", OUT, config["version"])


if __name__ == "__main__":
    sys.exit(main())
