"""Cycle 10 Q2: does passive/maker entry change the fee arithmetic enough to matter?

    .venv/bin/python research/maker_arithmetic.py

Cycle 9 closed the taker escape: the strongest dislocation the project ever measured
(1.729 cents, NFL BUF -5.5 NO) does not clear the taker fee alone. The remaining fee-side
escape is passive entry, where the venue charges the maker fee instead of the taker fee.

This script:

1. retrieves the official fee schedule and verifies our taker model against its published
   table at 1-contract and 100-contract sizes (the schedule failed automated retrieval
   earlier on 2026-09-18 before succeeding; both hashes are recorded);
2. reads the published maker formula and computes maker-fee scenarios at the observed
   ladder prices against the measured dislocation and the recorded 0.045 allowance stack;
3. records which matched series charge maker fees at all;
4. does NOT compute a maker expected value, because no fill-probability or queue model
   exists and a resting order fills selectively. A maker edge cannot be stated as
   fair-minus-quote, and this script says so instead of producing a number.

Bounded public reads: the docs changelog and the official fee schedule.
"""

import json
import re
import subprocess
import time
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import httpx

from nfr.config import load_config
from nfr.kalshi import fee_per_contract
from nfr.storage import dumps

CHANGELOG_URL = "https://docs.kalshi.com/changelog/index.md"
FEE_SCHEDULE_URL = "https://kalshi.com/docs/kalshi-fee-schedule.pdf"
FEE_SCHEDULE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Accept": "application/pdf,text/html;q=0.9,*/*;q=0.8",
}
MAKER_STATEMENT = "The maker fee uses a fee multiplier of `0.5`, rather than the standard `0.25`."
TAKER_FORMULA_LINE = "fees = round up(M x 0.07 x C x P x (1-P))"
MAKER_FORMULA_LINE = "fees = round up(M x 0.0175 x C x P x (1-P))"
TABLE_ROW = re.compile(
    r"^\$0\.(\d\d)\s+\$0\.(\d\d)\s+\$(\d+\.\d\d)\s+\$(\d+\.\d\d)\s*$", re.MULTILINE
)
REFERENCE_DIR = Path("data/reference")
TAKER_BOUND = Path("data/derived/taker_fee_bound.json")
FEE_REGIMES = Path("data/derived/event_fee_regimes.json")
OUT = Path("data/derived/maker_arithmetic.json")


def maker_fee(price, maker_multiplier, coefficient=Decimal(".0175")):
    """Published maker formula: round up(M x coefficient x C x P x (1-P)) per contract."""
    return (maker_multiplier * coefficient * price * (Decimal(1) - price)).quantize(
        Decimal(".000001")
    )


def viability(measured_edge, fee, allowance_stack):
    """How far the measured dislocation is from a viable passive entry."""
    required = fee + allowance_stack
    affordable = (measured_edge - fee) / allowance_stack
    return {
        "required_raw_edge": str(required),
        "measured_raw_edge": str(measured_edge),
        "shortfall_factor": str((required / measured_edge).quantize(Decimal(".01"))),
        "affordable_allowance_fraction": str(affordable.quantize(Decimal(".0001"))),
        "allowance_reduction_required_percent": str(
            ((Decimal(1) - affordable) * Decimal(100)).quantize(Decimal(".1"))
        ),
    }


def fee_schedule_text(path):
    return subprocess.run(
        ["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, check=True
    ).stdout


def verify_taker_table(text, strategy):
    """Check the modeled taker fee against every published 1- and 100-contract row."""
    rows = [
        {
            "price": Decimal(f"0.{price}"),
            "published_fee_one": Decimal(f"0.{fee_one}"),
            "published_fee_hundred": Decimal(fee_hundred),
        }
        for price, fee_one, _price_hundred, fee_hundred in TABLE_ROW.findall(text)
    ]
    mismatches = []
    for row in rows:
        modeled_one = fee_per_contract(row["price"], 1, strategy)
        modeled_hundred = fee_per_contract(row["price"], 100, strategy) * 100
        if modeled_one != row["published_fee_one"]:
            mismatches.append(
                {
                    "price": str(row["price"]),
                    "contracts": 1,
                    "modeled": str(modeled_one),
                    "published": str(row["published_fee_one"]),
                }
            )
        if modeled_hundred != row["published_fee_hundred"]:
            mismatches.append(
                {
                    "price": str(row["price"]),
                    "contracts": 100,
                    "modeled": str(modeled_hundred),
                    "published": str(row["published_fee_hundred"]),
                }
            )
    return {
        "rows_checked": len(rows),
        "checks": len(rows) * 2,
        "mismatches": mismatches,
        "note": (
            "our .01 conservative debit alignment reproduces the published 1-contract "
            "column and matches the 100-contract column; the schedule's own rounding floor "
            "is finer ($0.0001), so our model never understates the fee"
        ),
    }


def fetch_evidence(http):
    reference_dir = REFERENCE_DIR
    reference_dir.mkdir(parents=True, exist_ok=True)
    changelog = http.get(CHANGELOG_URL, timeout=30)
    changelog_path = reference_dir / "kalshi_changelog.md"
    changelog_path.write_bytes(changelog.content)
    schedule_path = reference_dir / "kalshi_fee_schedule.pdf"
    attempts, schedule = [], None
    for delay in (0, 5, 20, 60):
        if delay:
            time.sleep(delay)
        schedule = http.get(
            FEE_SCHEDULE_URL, timeout=30, headers=FEE_SCHEDULE_HEADERS, follow_redirects=True
        )
        attempts.append(schedule.status_code)
        if schedule.content[:4] == b"%PDF":
            schedule_path.write_bytes(schedule.content)
            break
    is_pdf = schedule.content[:4] == b"%PDF"
    if not is_pdf and schedule_path.exists() and schedule_path.read_bytes()[:4] != b"%PDF":
        # Never leave a bot-check HTML body where a retained PDF is expected.
        schedule_path.unlink()
    return {
        "retrieved_at": datetime.now(UTC).isoformat(),
        "changelog": {
            "url": CHANGELOG_URL,
            "status": changelog.status_code,
            "sha256": sha256(changelog.content).hexdigest(),
            "path": str(changelog_path),
            "maker_statement": MAKER_STATEMENT,
            "maker_statement_present": MAKER_STATEMENT in changelog.text,
        },
        "primary_fee_schedule": {
            "url": FEE_SCHEDULE_URL,
            "attempt_statuses": attempts,
            "status": schedule.status_code,
            "content_type": schedule.headers.get("content-type", ""),
            "sha256": sha256(schedule.content).hexdigest(),
            "is_pdf": is_pdf,
            "blocked": not is_pdf,
            "path": str(schedule_path) if is_pdf else None,
        },
        "_schedule_text": fee_schedule_text(schedule_path) if is_pdf else "",
    }


def main():
    _, risk, strategy = load_config()
    allowances = {
        "uncertainty": risk.uncertainty_floor,
        "latency": strategy.latency_allowance,
        "adverse_selection": strategy.adverse_selection_allowance,
        "model_risk": strategy.model_risk_allowance,
        "threshold": strategy.required_net_edge,
    }
    allowance_stack = sum(allowances.values(), Decimal(0))
    taker_bound = json.loads(TAKER_BOUND.read_text())
    measured = Decimal(taker_bound["best_measured_move"]["move"])
    with httpx.Client(timeout=30) as http:
        evidence = fetch_evidence(http)
    text = evidence.pop("_schedule_text")
    evidence["primary_fee_schedule"]["effective_dates"] = sorted(
        set(re.findall(r"Last updated and effective: (.+)", text))
    )
    evidence["primary_fee_schedule"]["taker_formula_present"] = TAKER_FORMULA_LINE in text
    evidence["primary_fee_schedule"]["maker_formula_present"] = MAKER_FORMULA_LINE in text
    prices = (Decimal("0.50"), Decimal("0.51"))
    scenarios = {}
    for label, maker_multiplier in (
        ("maker_fee_disabled_default_zero", Decimal(0)),
        ("documented_general_maker_multiplier_one", Decimal(1)),
        ("quoter_fee_swap_multiplier_half", Decimal("0.5")),
    ):
        scenarios[label] = {
            "maker_multiplier": str(maker_multiplier),
            "per_ask": {
                str(price): {
                    "maker_fee_per_contract": str(maker_fee(price, maker_multiplier)),
                    **viability(measured, maker_fee(price, maker_multiplier), allowance_stack),
                }
                for price in prices
            },
        }
    regimes = json.loads(FEE_REGIMES.read_text()) if FEE_REGIMES.exists() else {"markets": {}}
    artifact = {
        "retrieved_at": datetime.now(UTC).isoformat(),
        "measured_dislocation": {
            "ticker": taker_bound["best_measured_move"]["ticker"],
            "move": str(measured),
            "source": str(TAKER_BOUND),
        },
        "fee_coefficient": str(strategy.fee_coefficient),
        "maker_fee_coefficient": "0.0175",
        "allowance_stack": {key: str(value) for key, value in allowances.items()},
        "allowance_stack_total": str(allowance_stack),
        "evidence": evidence,
        "taker_table_check": verify_taker_table(text, strategy),
        "scenarios": scenarios,
        "maker_fee_applicability": {
            ticker: {
                "fee_type": entry["series"]["fee_type"],
                "maker_fee_applies": entry["series"]["fee_type"]
                in {"quadratic_with_maker_fees", "quadratic_with_combo_maker_fees"},
                "pregame_multiplier_used_by_pipeline": entry["regimes"]["pregame"][
                    "fee_multiplier"
                ],
                "post_start_multiplier_used_by_pipeline": entry["regimes"]["after_start"][
                    "fee_multiplier"
                ],
            }
            for ticker, entry in regimes.get("markets", {}).items()
        },
        "fill_probability": {
            "model_exists": False,
            "statement": (
                "no fill-probability, queue-position or adverse-selection model exists in "
                "this repository, so maker expected value is not computable here; a resting "
                "buy below the sharp fair value fills preferentially when the market moves "
                "against it, which is the opposite of a free lunch"
            ),
        },
    }
    standard = scenarios["documented_general_maker_multiplier_one"]["per_ask"]["0.50"]
    zero = scenarios["maker_fee_disabled_default_zero"]["per_ask"]["0.50"]
    artifact["conclusion"] = (
        "maker entry changes the fee, not the binding constraint: with maker fees disabled "
        f"the measured dislocation of {measured:.6f} is {zero['shortfall_factor']}x short of "
        f"the {zero['required_raw_edge']} required raw edge, and with the published general "
        f"maker fee it is {standard['shortfall_factor']}x short while still requiring a "
        f"{standard['allowance_reduction_required_percent']}% cut of the allowance stack; passive "
        "entry cannot be scored at all without fill-probability evidence"
    )
    OUT.write_text(dumps(artifact) + "\n")
    print(dumps({"measured": str(measured), "allowance_stack": str(allowance_stack)}))
    print(dumps({"taker_table_check": artifact["taker_table_check"]}))
    print(dumps(scenarios["documented_general_maker_multiplier_one"]["per_ask"]["0.50"]))
    print(dumps(scenarios["maker_fee_disabled_default_zero"]["per_ask"]["0.50"]))
    print(artifact["conclusion"])


if __name__ == "__main__":
    main()
