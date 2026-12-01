"""Three-way (1X2) soccer moneylines priced against Kalshi's three binary contracts.

Pinnacle quotes a soccer match result as one market with three outcomes, home / draw / away,
settled after 90 minutes plus stoppage time. Kalshi lists the same match as three separate
binary contracts in one event (``KXEPLGAME-26DEC13ARSBOU-ARS``, ``-BOU`` and ``-TIE``), each
settled on the same regulation result (rules checked 2026-12-01: "after 90 minutes plus
stoppage time (does not include extra time or penalties)").

So, unlike a two-way moneyline, buying NO on one contract is not the other team: NO on
"Arsenal wins" pays if the match is drawn *or* Bournemouth wins. The six tradable sides of a
match are therefore

* ``HOME``, ``AWAY``, ``DRAW``: YES on that outcome's contract, fair value ``p(outcome)``;
* ``NOT_HOME``, ``NOT_AWAY``, ``NOT_DRAW``: NO on that contract, fair value ``1 - p(outcome)``.

Every de-vig method is applied to the three outcomes together, and a complement is taken per
method before the least favourable method is chosen, so the robust fair value of a NO side is
``min over methods of (1 - p_method(outcome))``.

Each side keeps the codebase-wide convention that ``side == yes_side`` means buying YES.
"""

from __future__ import annotations

THREE_WAY_LEAGUES = frozenset({"EPL", "UCL"})
OUTCOMES = ("HOME", "AWAY", "DRAW")
NEGATION = "NOT_"
SIDES = frozenset({*OUTCOMES, *(NEGATION + outcome for outcome in OUTCOMES)})
# The provider's name for the draw outcome in a three-way h2h market.
PROVIDER_DRAW_NAME = "Draw"


def is_three_way_league(league: str | None) -> bool:
    return str(league or "").upper() in THREE_WAY_LEAGUES


def split_side(side: str) -> tuple[str, bool]:
    """``("HOME", False)`` for ``HOME``; ``("HOME", True)`` for ``NOT_HOME``."""

    side = str(side).upper()
    if side.startswith(NEGATION):
        outcome = side[len(NEGATION) :]
        if outcome in OUTCOMES:
            return outcome, True
    if side in OUTCOMES:
        return side, False
    raise ValueError(f"not a three-way side: {side}")


def no_side(yes_side: str) -> str:
    """The side that buys NO on the contract whose YES is ``yes_side``."""

    outcome, negated = split_side(yes_side)
    if negated:
        raise ValueError("a contract's YES side is an outcome, never its negation")
    return NEGATION + outcome


def contract_sides(yes_side: str) -> tuple[str, str]:
    return yes_side, no_side(yes_side)
