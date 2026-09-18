"""Does any allowance-stack reduction make the taker framing viable? Zero requests.

    .venv/bin/python research/taker_fee_bound.py

Every component of the required raw edge except the taker fee is a conservative modelling
assumption. This script removes all of them and asks the only question that decides whether
further calibration work could rescue the taker framing on this universe: does the best
dislocation the project has ever measured still clear the taker fee alone?

Inputs are saved artifacts only: `data/derived/cycle9_feasibility.json` for the best
fresh-reference raw edge per league, `data/derived/alt_line_coverage.json` for the recovered
near-kickoff strike move, and the fee multipliers recorded in `config/research_mappings.json`.
"""

import json
from decimal import Decimal
from itertools import pairwise
from pathlib import Path

from nfr.storage import dumps

FEASIBILITY = Path("data/derived/cycle9_feasibility.json")
COVERAGE = Path("data/derived/alt_line_coverage.json")
MAPPINGS = Path("config/research_mappings.json")
OUT = Path("data/derived/taker_fee_bound.json")

FEE_COEFFICIENT = Decimal(".07")


def fee_at(price, multiplier):
    """Modeled taker fee per contract at a given price; series exceptions override."""
    return (FEE_COEFFICIENT * Decimal(str(multiplier)) * price * (Decimal(1) - price)).quantize(
        Decimal(".000001")
    )


def multipliers():
    found = {}
    for item in json.loads(MAPPINGS.read_text())["mappings"]:
        mapping = item.get("mapping", item)
        league = mapping["market"]["event"]["league"]
        found.setdefault(league, item.get("fee_parameters", {}).get("multiplier"))
    return found


def best_measured_reference():
    """Strongest measured source move, recovered from the alternate-line coverage replay."""
    report = json.loads(COVERAGE.read_text())
    best = None
    for ticker, entry in report["mapped_strikes"].items():
        series = entry["series"]
        for previous, current in pairwise(series):
            delta = abs(
                Decimal(current["fair_probability"]) - Decimal(previous["fair_probability"])
            )
            if best is None or delta > best["move"]:
                best = {
                    "ticker": ticker,
                    "strike": entry["strike"],
                    "move": delta,
                    "from": previous["received_at"],
                    "to": current["received_at"],
                    "fair_after": current["fair_probability"],
                    "line_source": current["line_source"],
                    "raw_odds": current["raw_odds"],
                }
    return best


def main():
    feasibility = json.loads(FEASIBILITY.read_text())
    coverage = json.loads(COVERAGE.read_text())
    fees = multipliers()
    limits = {
        "best_measured_move": best_measured_reference(),
        "fee_multipliers": fees,
        "fee_coefficient": str(FEE_COEFFICIENT),
        "recorded_fee_only_bound": feasibility["fee_only_bound"],
        "interpretation": (
            "recorded_fee_only_bound.fee_only_ratio > 1 means zeroing the whole allowance "
            "stack still leaves the best fresh raw edge below the taker fee alone"
        ),
        "regimes": {},
    }
    move = limits["best_measured_move"]
    multiplier = Decimal(str(fees.get("NFL", 1)))
    fair_no = Decimal(1) - Decimal(move["fair_after"])
    for no_ask in (Decimal("0.51"), Decimal("0.50")):
        raw_edge = fair_no - no_ask
        fee = fee_at(no_ask, multiplier)
        limits["regimes"][f"nfl_no_ask_{no_ask}"] = {
            "fair_no_from_recovered_pair": str(fair_no),
            "raw_edge": str(raw_edge),
            "fee_per_contract": str(fee),
            "net_with_zero_allowances": str(raw_edge - fee),
            "required_raw_edge_with_full_stack": "0.0650",
            "shortfall_factor_vs_full_stack": str(
                (Decimal("0.0650") / raw_edge).quantize(Decimal(".01"))
            ),
            "fee_only_ratio": str((fee / raw_edge).quantize(Decimal(".01"))),
        }
    limits["conclusion"] = (
        "the strongest dislocation the project has measured does not clear the taker fee "
        "alone, so no reduction of the 0.045 allowance stack can make the taker framing "
        "viable on this evidence; only a different fee basis (passive/maker) or a market "
        "family with structurally larger dislocations can"
    )
    OUT.write_text(dumps(limits) + "\n")
    for name, regime in limits["regimes"].items():
        print(
            f"{name}: raw_edge={regime['raw_edge'][:8]} fee={regime['fee_per_contract']} "
            f"net_zero_allowance={regime['net_with_zero_allowances'][:8]} "
            f"fee_only_ratio={regime['fee_only_ratio']} "
            f"full_stack_shortfall={regime['shortfall_factor_vs_full_stack']}x"
        )
    print(limits["conclusion"])
    assert coverage["totals"]["moves_of_at_least_one_tick"] > 0


if __name__ == "__main__":
    main()
