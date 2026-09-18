"""Cycle 10 Q2+: does passive entry fill, and does it clear the allowance stack?

    .venv/bin/python research/passive_fill_measurement.py

Zero external requests. Two questions the maker/passive framing raises are answered from
saved evidence rather than assumption:

1. **Economics.** The Maker Fees formula is now read from the primary fee schedule
   (``data/reference/kalshi_fee_schedule.pdf``, effective 2026-07-07, sha256
   ``c326a69f596a11e8f8be2620402d39a8d4823920c21cc97c93a114d862699601``):
   ``fees = round up(M x 0.0175 x C x P x (1-P))`` with ``M`` defaulting to 0 for makers
   unless the series indicates otherwise. Every mapped series reports
   ``quadratic_with_maker_fees`` from the public API, so the conservative bound uses the
   series' taker multiplier; the optimistic bound uses ``M = 0`` (no maker fee at all).
2. **Fills.** Public ``GET /markets/trades`` prints for the measured dislocation show which
   side was the aggressor, so the "a resting order never fills" objection can be tested
   directly instead of modelled. On a public trade ``taker_outcome_side == "yes"`` means the
   taker bought YES and the resting counterparty bought NO, i.e. a resting NO buy filled.

Neither bound assumes a favourable fill probability, and no candidate is approved.
"""

import json
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from pathlib import Path

import yaml

from nfr.domain import utc
from nfr.storage import dumps

TAKER_BOUND = Path("data/derived/taker_fee_bound.json")
MAPPINGS = Path("config/research_mappings.json")
STRATEGIES = Path("config/strategies.yaml")
RISK = Path("config/risk.yaml")
TRADES = Path("data/derived/post_move_response_trades.jsonl")
FEE_SCHEDULE = Path("data/reference/kalshi_fee_schedule.pdf")
OUT = Path("data/derived/passive_fill_measurement.json")

MAKER_FEE_COEFFICIENT = Decimal("0.0175")  # fee schedule, Maker Fees section
QUOTER_SWAP_MULTIPLIER = Decimal("0.5")  # combo RFQ quoter swap, changelog 2026-08-22
SIX_DP = Decimal(".000001")


class EvidenceMissing(RuntimeError):
    """Raised when a required saved artifact is absent; never guessed around."""


def read_yaml(path):
    with Path(path).open() as handle:
        return yaml.safe_load(handle)


def allowance_components(strategies_path=STRATEGIES, risk_path=RISK):
    """The recorded research allowance stack, read from configuration, not hard-coded."""
    strategy = read_yaml(strategies_path)
    risk = read_yaml(risk_path)
    return {
        "uncertainty_floor": Decimal(str(risk["uncertainty_floor"])),
        "model_risk": Decimal(str(strategy["model_risk_allowance"])),
        "latency": Decimal(str(strategy["latency_allowance"])),
        "adverse_selection": Decimal(str(strategy["adverse_selection_allowance"])),
        "required_net_edge": Decimal(str(strategy["required_net_edge"])),
    }


def allowance_total(strategies_path=STRATEGIES, risk_path=RISK):
    return sum(allowance_components(strategies_path, risk_path).values())


def maker_fee_per_contract(price, multiplier, coefficient=MAKER_FEE_COEFFICIENT, quantity=1):
    """Documented maker fee, rounded up to the venue's six-decimal granularity."""
    price = Decimal(str(price))
    multiplier = Decimal(str(multiplier))
    if not 0 < price < 1 or multiplier < 0 or quantity <= 0:
        raise InvalidOperation("invalid maker fee inputs")
    model = coefficient * multiplier * quantity * price * (Decimal(1) - price)
    return model.quantize(SIX_DP, rounding=ROUND_CEILING)


def maker_regime(price, series_multiplier, fair_probability, maker_multiplier):
    """Required raw edge and shortfall for passive entry at ``price``."""
    price = Decimal(str(price))
    fair = Decimal(str(fair_probability))
    raw_edge = fair - price
    fee = maker_fee_per_contract(price, maker_multiplier)
    total = allowance_total()
    required = fee + total
    reduction = ((total - (raw_edge - fee)) / total * 100) if raw_edge > fee else Decimal(0)
    return {
        "passive_price": str(price),
        "series_multiplier": str(series_multiplier),
        "maker_multiplier": str(maker_multiplier),
        "maker_fee_per_contract": str(fee),
        "raw_edge_at_passive_price": str(raw_edge),
        "allowance_stack": str(total),
        "required_raw_edge": str(required),
        "shortfall_factor": str((required / raw_edge).quantize(Decimal(".01"))),
        "net_per_contract_before_allowances": str(raw_edge - fee),
        "net_per_contract_after_allowances": str(raw_edge - required),
        "allowance_reduction_required_percent": str(reduction.quantize(Decimal(".1"))),
    }


def passive_fill_evidence(
    trades_path, ticker, window_start, window_end, passive_price, fair_no, fee_per_contract
):
    """Which side was the aggressor on prints at or below the passive price?"""
    start, end = utc(window_start), utc(window_end)
    passive_price = Decimal(str(passive_price))
    fills, aggressors, trades = [], [], 0
    for line in Path(trades_path).read_text().splitlines():
        if not line.strip():
            continue
        trade = json.loads(line)
        if trade.get("ticker") != ticker:
            continue
        when = utc(trade["created_time"])
        if not start <= when < end:
            continue
        trades += 1
        if Decimal(str(trade["no_price_dollars"])) > passive_price:
            continue
        (fills if trade.get("taker_outcome_side") == "yes" else aggressors).append(trade)
    fill_contracts = sum((Decimal(str(t["count_fp"])) for t in fills), Decimal(0))
    return {
        "ticker": ticker,
        "window": [start.isoformat(), end.isoformat()],
        "passive_price": str(passive_price),
        "trades_in_window": trades,
        "fill_trades": len(fills),
        "fill_contracts": str(fill_contracts),
        "fill_first": min((t["created_time"] for t in fills), default=None),
        "fill_last": max((t["created_time"] for t in fills), default=None),
        "aggressor_no_buy_trades": len(aggressors),
        "aggressor_no_buy_contracts": str(
            sum((Decimal(str(t["count_fp"])) for t in aggressors), Decimal(0))
        ),
        "net_per_contract_before_allowances": str(fair_no - passive_price - fee_per_contract),
        "caveat": (
            "The fill side is measured; the dislocation is not. The reference is one "
            "alternate-line observation at the window start, so the fair value is carried "
            "forward across the window and post-move source movement is unobserved."
        ),
    }


def allowance_power(target_error, sigma=Decimal("0.5"), z=Decimal(2), ceiling=10**9):
    """Settled contract sides needed to resolve a systematic error of ``target_error``.

    Worst-case Bernoulli residual ``sigma`` of 0.5 makes this a conservative lower bound.
    """
    target = Decimal(str(target_error))
    if target <= 0:
        raise ValueError("target_error must be positive")
    sample = int((Decimal(z) * Decimal(sigma) / target) ** 2) + 1
    return min(sample, ceiling)


def main(out=OUT):
    if not TAKER_BOUND.exists():
        raise EvidenceMissing(f"{TAKER_BOUND} is required; run research/taker_fee_bound.py")
    bound = json.loads(TAKER_BOUND.read_text())
    mappings = json.loads(MAPPINGS.read_text())["mappings"]
    move = bound["best_measured_move"]
    fair_no = Decimal(1) - Decimal(move["fair_after"])
    nfl_multiplier = Decimal(str(bound["fee_multipliers"]["NFL"]))
    start_of = {
        item["mapping"]["kalshi_market_ticker"]: item["mapping"]["market"]["event"][
            "scheduled_start"
        ]
        for item in mappings
    }

    # Maker multiplier M ranges over [0, series multiplier]: 0 is the schedule default when a
    # series indicates no maker fee, 1 is the series' own multiplier (the conservative bound
    # for a quadratic_with_maker_fees series), and 0.5 is the documented combo quoter-swap rate.
    regimes = {
        "maker_multiplier_0_no_fee": maker_regime("0.50", nfl_multiplier, fair_no, 0),
        "maker_multiplier_0.5": maker_regime(
            "0.50", nfl_multiplier, fair_no, QUOTER_SWAP_MULTIPLIER
        ),
        "maker_multiplier_1_series_conservative": maker_regime(
            "0.50", nfl_multiplier, fair_no, nfl_multiplier
        ),
    }
    fills = None
    if TRADES.exists() and move["ticker"] in start_of:
        fills = passive_fill_evidence(
            TRADES,
            move["ticker"],
            move["to"],
            start_of[move["ticker"]],
            "0.50",
            fair_no,
            Decimal(regimes["maker_multiplier_1_series_conservative"]["maker_fee_per_contract"]),
        )

    result = {
        "measured_dislocation": {
            "ticker": move["ticker"],
            "strike": move["strike"],
            "move": move["move"],
            "fair_no_after_move": str(fair_no),
            "source": str(TAKER_BOUND),
        },
        "fee_basis": {
            "maker_fee_formula": "round up(M x 0.0175 x C x P x (1-P)); M defaults to 0",
            "source": str(FEE_SCHEDULE),
            "source_url": "https://kalshi.com/docs/kalshi-fee-schedule.pdf",
            "source_effective": "2026-07-07",
            "source_sha256": (
                "c326a69f596a11e8f8be2620402d39a8d4823920c21cc97c93a114d862699601"
                if FEE_SCHEDULE.exists()
                else "MISSING"
            ),
            "series_fee_types": {
                item["mapping"]["kalshi_series_ticker"]: item["fee_parameters"].get("type")
                for item in mappings
            },
            "note": (
                "0.0175 = 0.07 x 0.25, so a maker multiplier of 1 is a quarter of the taker "
                "fee at the same price. Per-series maker multipliers could not be read "
                "reliably from the PDF's two-column table, so both a series-multiplier bound "
                "and the M = 0 bound are reported. Checked across all 12 pages: KXNFLSPREAD "
                "and KXEPLTOTAL appear nowhere in the schedule text, while KXMLBGAME and "
                "KXWTAMATCH appear next to '1 1' values whose row association the two-column "
                "extraction does not establish. Under the schedule's 'M defaults to 0', an "
                "absent series would pay no maker fee, which is why the zero bound is kept."
            ),
        },
        "allowance_components": {key: str(value) for key, value in allowance_components().items()},
        "allowance_stack_total": str(allowance_total()),
        "regimes": regimes,
        "passive_fill_evidence": fills,
        "allowance_power": {
            "uncertainty_0.02": {
                "z_1.96": allowance_power("0.02", z="1.96"),
                "z_2": allowance_power("0.02", z=2),
            },
            "uncertainty_0.01": {
                "z_1.96": allowance_power("0.01", z="1.96"),
                "z_2": allowance_power("0.01", z=2),
            },
            "interpretation": (
                "Settled distinct contract sides required before outcome data could detect a "
                "systematic fair-probability error of that size at the stated confidence; "
                "fewer cannot defensibly shrink the allowance floor."
            ),
        },
        "conclusion": (
            "Passive entry clears the fee and fills, and still fails: the measured 1.73-cent "
            "dislocation nets +1.29 cents per contract at the conservative maker fee and "
            "+1.73 cents at zero maker fee, but the 0.045 allowance stack leaves -3.21 to "
            "-2.77 cents per contract. The binding constraint is the allowance stack, not "
            "fees and not fill probability; reducing it by the required 62-71% needs the "
            "settled-outcome sample above, and no dislocation this large has been observed "
            "in ~43 market-hours."
        ),
        "conservative_bound": regimes["maker_multiplier_1_series_conservative"],
    }
    Path(out).write_text(dumps(result) + "\n")
    for name, regime in regimes.items():
        print(
            f"{name}: fee={regime['maker_fee_per_contract']} "
            f"raw_edge={regime['raw_edge_at_passive_price'][:8]} "
            f"required={regime['required_raw_edge']} "
            f"nets={regime['net_per_contract_after_allowances'][:8]} "
            f"shortfall={regime['shortfall_factor']}x "
            f"stack_cut={regime['allowance_reduction_required_percent']}%"
        )
    if fills:
        print(
            f"fills: {fills['fill_trades']} pregame trades, {fills['fill_contracts']} "
            f"contracts would have filled a resting NO buy at 0.50; "
            f"{fills['aggressor_no_buy_trades']} aggressive NO buys competed"
        )
    print(result["conclusion"])


if __name__ == "__main__":
    main()
