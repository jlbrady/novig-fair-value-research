"""Research paper strategies on the best-venue rules (owner, 2026-12-07; paper only).

Paper-trade closing-line value was negative in every entry-edge bucket, with the fair value
moving against entries more the larger the edge. Each strategy below takes the
``ssd-paper-ev-best`` candidates (same rules, $10 stake, one position per event, 50 open, the
same settlement) and keeps only those passing one extra test, so its closing-line value
(``by_strategy`` in the trade closing-line report) answers one question. Each has its own
positions and caps; none is ever mirrored by real money (``nfr.safety.live_mirror_strategy``).

| Strategy | Keeps a candidate only if | Tests |
|---|---|---|
| ``ssd-paper-lead`` | Pinnacle moved >= 0.5c toward the side in 3-15 min, the book did not | who moved first |
| ``ssd-paper-steam`` | the same with a Pinnacle move >= 2c | clear stale-book cases |
| ``ssd-paper-persist`` | the edge was already there 45-180 s earlier | one-scan noise |
| ``ssd-paper-fresh`` | Pinnacle's quote is at most 15 s old (120 s allowed) | stale reference |
| ``ssd-paper-late`` | the game starts within 60 min | Pinnacle sharpest near start |
| ``ssd-paper-early`` | the game starts in 6 h or more (control for ``late``) | early lines softer |
| ``ssd-paper-mid`` | the price is 30-70c | de-vig error at the extremes |
| ``ssd-paper-major`` | NFL, NBA, NHL, MLB, EPL or UCL | softer college lines |
| ``ssd-paper-no-longshot`` | the price is 30c or more | longshots lost most to the close |
| ``ssd-paper-pct`` | expected profit is >= 1% of the price paid | a % minimum, not 0.5c |
| ``ssd-paper-within6h`` | the game starts within 6 h | commit late, best bet per scan |

The last two (owner, 2026-12-08): contracts under 30c lost -1.58c per contract to the close
(-10% of stake, 18 games) against -0.65c at 45-55c; and real money's minimum is 0.5c per
contract whatever the price, which asks a 20c contract for 2.5% and a 90c one for 0.56%.
``pct`` asks every price for 1% of the price paid (= 0.5c at 50c, the typical entry).

``within6h`` (owner, 2026-12-08, "option 1"): one bet per game is first-come across scans, and
after 88% of best-venue bets a larger edge appeared later on the same game (hindsight upper
bound); the median bet was placed 16 h before the start, and closing-line value improved the
nearer the start (24 h+ -0.84c, 6-24 h -0.70c, 1-6 h -0.43c, last hour -0.11c). It commits to
no game until 6 h before the start; each scan in that window still takes the game's most
lucrative bet across markets and books (the best-venue ranking). ``late`` is the 60-min version.

Evaluation rule, fixed before any result (owner discussion 2026-12-07): none is considered for
real money before about 100 closed games and a closing-line value above zero by more than two
standard errors, judged against the number of strategies tried (eleven here).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from nfr.paper_best import RESEARCH_STRATEGY_IDS, BestVariant, assess_candidate, process_best
from nfr.paper_demo import _aware
from nfr.paper_lead import (
    LEAD,
    LEAD_MIN_FAIR_MOVE,
    _cents,
    _dec,
    _robust,
    current_and_earlier,
    pinnacle_led_gate,
)
from nfr.venues.fees import VenueFees, load_venue_fees

RESEARCH_VERSION = "1.0.0"
STEAM_MIN_FAIR_MOVE = Decimal("0.02")
PERSIST_WINDOW = (timedelta(seconds=45), timedelta(seconds=180))
FRESH_MAX_SOURCE_AGE = Decimal(15)
LATE_WITHIN = timedelta(minutes=60)
COMMIT_WITHIN = timedelta(hours=6)
EARLY_FROM = timedelta(hours=6)
MID_PRICES = (Decimal("0.30"), Decimal("0.70"))
MAJOR_LEAGUES = frozenset({"NFL", "NBA", "NHL", "MLB", "EPL", "UCL"})
NO_LONGSHOT_MIN_PRICE = Decimal("0.30")
PCT_MIN_RETURN = Decimal("0.01")


def persist(scoped, row, outcome, now, candidate=None) -> tuple[str | None, dict[str, Any]]:
    earliest, latest = now - PERSIST_WINDOW[1], now - PERSIST_WINDOW[0]
    current, earlier = current_and_earlier(scoped, row, outcome, earliest=earliest, latest=latest)
    fair_then = _robust(earlier) if earlier is not None else None
    if current is None or earlier is None or fair_then is None:
        return "no quote for this side 45-180 s earlier: the edge is new this scan", {}
    fee = (candidate.fee_per_contract if candidate is not None else None) or Decimal(0)
    edge_then = fair_then - Decimal(earlier.market_price) - fee
    details = {
        "rule": f"ssd-paper-persist {RESEARCH_VERSION}",
        "reference_at": earlier.observed_at.isoformat(),
        "edge_then": str(edge_then),
    }
    if edge_then <= 0:
        return f"no edge 45-180 s earlier ({_cents(edge_then)} per contract)", details
    return None, details


def fresh(scoped, row, outcome, now, candidate=None) -> tuple[str | None, dict[str, Any]]:
    age = _dec(row.get("source_age_seconds"))
    if age is None or age > FRESH_MAX_SOURCE_AGE:
        return f"Pinnacle quote {age}s old (needs <= {FRESH_MAX_SOURCE_AGE}s)", {}
    return None, {"source_age_seconds": str(age)}


def _until_start(row: Mapping[str, Any], now: datetime) -> timedelta | None:
    start = _aware(row.get("scheduled_start"))
    return start - now if start is not None else None


def late(scoped, row, outcome, now, candidate=None) -> tuple[str | None, dict[str, Any]]:
    until = _until_start(row, now)
    if until is None or until > LATE_WITHIN:
        return "the game starts more than 60 min from now", {}
    return None, {"minutes_to_start": round(until.total_seconds() / 60, 1)}


def within6h(scoped, row, outcome, now, candidate=None) -> tuple[str | None, dict[str, Any]]:
    until = _until_start(row, now)
    if until is None or until > COMMIT_WITHIN:
        return "the game starts more than 6 h from now: not committing yet", {}
    return None, {"hours_to_start": round(until.total_seconds() / 3600, 2)}


def early(scoped, row, outcome, now, candidate=None) -> tuple[str | None, dict[str, Any]]:
    until = _until_start(row, now)
    if until is None or until < EARLY_FROM:
        return "the game starts within 6 h", {}
    return None, {"hours_to_start": round(until.total_seconds() / 3600, 2)}


def mid(scoped, row, outcome, now, candidate=None) -> tuple[str | None, dict[str, Any]]:
    ask = candidate.ask if candidate is not None else _dec(row.get("ask"))
    if ask is None or not MID_PRICES[0] <= ask <= MID_PRICES[1]:
        return f"price {ask} outside 0.30-0.70", {}
    return None, {}


def major(scoped, row, outcome, now, candidate=None) -> tuple[str | None, dict[str, Any]]:
    league = str(row.get("league") or "")
    if league not in MAJOR_LEAGUES:
        return f"{league or 'unknown league'} is not a major league", {}
    return None, {}


def no_longshot(scoped, row, outcome, now, candidate=None) -> tuple[str | None, dict[str, Any]]:
    ask = candidate.ask if candidate is not None else _dec(row.get("ask"))
    if ask is None or ask < NO_LONGSHOT_MIN_PRICE:
        return f"price {ask} is under {NO_LONGSHOT_MIN_PRICE}", {}
    return None, {}


def pct(scoped, row, outcome, now, candidate=None) -> tuple[str | None, dict[str, Any]]:
    ask = candidate.ask if candidate is not None else None
    ev = candidate.ev_per_contract if candidate is not None else None
    if not ask or ev is None:
        return "expected profit per contract unknown", {}
    share = ev / ask
    details = {"return_on_price": str(share)}
    if share < PCT_MIN_RETURN:
        return f"expected profit {share:.2%} of the price (needs {PCT_MIN_RETURN:.0%})", details
    return None, details


VARIANTS: tuple[BestVariant, ...] = (
    LEAD,
    BestVariant("ssd-paper-persist", RESEARCH_VERSION, gate=persist),
    BestVariant(
        "ssd-paper-steam",
        RESEARCH_VERSION,
        gate=pinnacle_led_gate(f"ssd-paper-steam {RESEARCH_VERSION}", STEAM_MIN_FAIR_MOVE),
    ),
    BestVariant("ssd-paper-fresh", RESEARCH_VERSION, gate=fresh),
    BestVariant("ssd-paper-late", RESEARCH_VERSION, gate=late),
    BestVariant("ssd-paper-early", RESEARCH_VERSION, gate=early),
    BestVariant("ssd-paper-mid", RESEARCH_VERSION, gate=mid),
    BestVariant("ssd-paper-major", RESEARCH_VERSION, gate=major),
    BestVariant("ssd-paper-no-longshot", RESEARCH_VERSION, gate=no_longshot),
    BestVariant("ssd-paper-pct", RESEARCH_VERSION, gate=pct),
    BestVariant("ssd-paper-within6h", RESEARCH_VERSION, gate=within6h),
)
assert tuple(v.strategy_id for v in VARIANTS) == RESEARCH_STRATEGY_IDS
assert LEAD_MIN_FAIR_MOVE < STEAM_MIN_FAIR_MOVE


def process_research(
    rows: list[Mapping[str, Any]],
    outcomes: list[Mapping[str, Any]],
    *,
    now: datetime,
    database_url: str | None = None,
    fees_by_venue: dict[str, VenueFees] | None = None,
) -> list[dict[str, Any]]:
    """Every research strategy for one scan: the candidates are assessed once and shared.
    Each strategy runs in its own transaction; one failing never stops the others."""

    fees_by_venue = fees_by_venue or load_venue_fees()
    assessed = [
        assess_candidate(row, i, now=now, fees_by_venue=fees_by_venue) for i, row in enumerate(rows)
    ]
    if not any(c.qualified for c in assessed):
        return [
            {"strategy_id": v.strategy_id, "strategy_version": v.version, "opened": 0}
            for v in VARIANTS
        ]
    results = []
    for variant in VARIANTS:
        try:
            result = process_best(
                rows,
                outcomes,
                now=now,
                database_url=database_url,
                fees_by_venue=fees_by_venue,
                variant=variant,
                assessed=assessed,
            )
            results.append({k: v for k, v in result.items() if k != "decisions"})
        except Exception as error:  # noqa: BLE001 - research never stops the scan
            results.append(
                {
                    "strategy_id": variant.strategy_id,
                    "error": f"{type(error).__name__}: {str(error)[:160]}",
                }
            )
    return results


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


# The checks that compare against earlier stored quotes need the entry's own observation.
_NEEDS_HISTORY = frozenset({"ssd-paper-lead", "ssd-paper-steam", "ssd-paper-persist"})


def _held_to_next_scan(scoped, entry_observation, entered: datetime, fee: Decimal) -> str:
    """Re-cut for ``ssd-paper-persist``. The base strategies enter on the first scan an edge
    appears, so "was the edge there 45-180 s before?" refuses nearly all of their trades by
    construction (owner, 2026-12-08: "Fix the edge held two scans"). The equivalent question
    for a trade already taken: was the edge still there on the next scan, 45-180 s after entry?
    Quotes with Pinnacle fair above the ask are stored every scan, so no stored quote in that
    window means the edge had gone. The trade's own entry is scored (the strategy would have
    entered one scan later, at that scan's price)."""

    from sqlalchemy import select

    from nfr.persistence.models import ObservationRow

    later = scoped.scalars(
        select(ObservationRow)
        .where(
            ObservationRow.market_id == entry_observation.market_id,
            ObservationRow.selection == entry_observation.selection,
            ObservationRow.observed_at >= entered + PERSIST_WINDOW[0],
            ObservationRow.observed_at <= entered + PERSIST_WINDOW[1],
        )
        .order_by(ObservationRow.observed_at)
        .limit(1)
    ).first()
    fair = _robust(later) if later is not None else None
    if later is None or fair is None:
        return "refused"
    return "kept" if fair - Decimal(later.market_price) - fee > 0 else "refused"


def retro_filters(scoped, trade, event, entry_observation) -> dict[str, str]:
    """Would each research strategy have kept this already-made paper trade? ``kept``,
    ``refused`` or ``unknown`` (an input the check needs was not stored), from the same checks
    the strategies run live, evaluated at the trade's entry instant with what was stored then.

    A re-cut of trades the base strategies took, not a replay: a research strategy might have
    taken another book on a game where the chosen book failed its check (owner, 2026-12-07)."""

    from nfr.paper_best import Candidate

    fair = _robust(entry_observation) if entry_observation is not None else None
    ask = (
        Decimal(entry_observation.market_price)
        if entry_observation is not None
        else Decimal(trade.entry_price)
    )
    row = {
        "robust_fair_probability": str(fair) if fair is not None else None,
        "ask": str(ask),
        "source_age_seconds": (
            str(trade.entry_quote_age_seconds)
            if trade.entry_quote_age_seconds is not None
            else None
        ),
        "scheduled_start": _utc(event.scheduled_start),
        "league": event.league,
    }
    outcome = {"observation_id": entry_observation.observation_id if entry_observation else None}
    candidate = Candidate(
        0,
        trade.venue or "kalshi",
        True,
        "",
        ask=Decimal(trade.entry_price),
        fee_per_contract=Decimal(trade.entry_fee_per_contract or 0),
        ev_per_contract=(
            Decimal(trade.entry_expected_return)
            if trade.entry_expected_return is not None
            else None
        ),
    )
    now = _utc(trade.opened_at)
    verdicts: dict[str, str] = {}
    for variant in VARIANTS:
        if variant.strategy_id == "ssd-paper-persist" and entry_observation is not None:
            verdicts[variant.strategy_id] = _held_to_next_scan(
                scoped, entry_observation, now, candidate.fee_per_contract or Decimal(0)
            )
            continue
        if variant.strategy_id in _NEEDS_HISTORY and (entry_observation is None or fair is None):
            verdicts[variant.strategy_id] = "unknown"
            continue
        if variant.strategy_id == "ssd-paper-pct" and trade.entry_expected_return is None:
            verdicts[variant.strategy_id] = "unknown"
            continue
        if variant.strategy_id == "ssd-paper-fresh" and trade.entry_quote_age_seconds is None:
            verdicts[variant.strategy_id] = "unknown"
            continue
        reason, _ = variant.gate(scoped, row, outcome, now, candidate)
        verdicts[variant.strategy_id] = "kept" if reason is None else "refused"
    return verdicts
