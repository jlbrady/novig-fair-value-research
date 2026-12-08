"""Independent audit of Pinnacle -> Kalshi mappings and of settled paper trades. Read-only.

    python -m research.mapping_audit [--data-dir /data] [--rows 200000] [--db /data/research.db]

Makes no provider request and writes nothing but its report (``data/derived/mapping_audit.json``).
It re-derives, from each Kalshi contract's own ``rules_primary`` text, what the contract pays
on, and checks that against how the census mapped it. Deliberately *not* reusing
``nfr.sports.proposals``: an audit that shares the matcher's logic shares its bugs. Only the
data table of team aliases is shared.

Per scored contract side (latest census row for each ``kalshi_ticker`` x ``side``):

* EVENT     the rule names both participants of the Pinnacle event;
* DATE      the rule's "originally scheduled for <date>" is within a day of the start;
* PROP      the proposition matches the mapping: the moneyline winner is the ``yes_side`` team,
            "Tie" is ``DRAW``, a spread's team and line are the home-anchored strike's
            favourite and ``|strike|``, a total is "over <strike>" with ``yes_side`` OVER;
* SIDE      ``side`` is the contract's YES side or its NO side (other outcome, or NOT_<x>);
* ASK       the scored ask is the venue's YES ask for the YES side and NO ask for the NO side;
* COMPLEMENT the proportional fair values of a contract's YES and NO sides sum to 1;
* PRICE     the YES-equivalent fair value is within ``PRICE_WARN`` of the Kalshi YES mid. A
            mapping that is inverted or attached to the wrong game shows up as a huge gap.

Settled paper trades: a won/lost result must agree with the venue result recorded in the
settlement note and whether the selection was the contract's YES side.

Paper-only venues (``derived/venue_census_rows.jsonl``, Novig): each side is re-derived from
the venue's own market record in ``raw/novig_rest*.jsonl`` without the census code (VSIDE: a
TOTAL outcome named "Over"/"Under", a SPREAD outcome is home iff its signed number equals the
home-anchored strike; VLINE: the market's line equals the row's strike; VMID: the Pinnacle fair
is within ``VENUE_MID_REJECT`` of the venue midpoint). Reported under ``venues`` only when venue
rows exist, so the Kalshi report is unchanged.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from nfr.sports import ALIASES

PRICE_WARN = Decimal("0.20")
VENUE_MID_REJECT = Decimal("0.10")  # same threshold as research.venue_census
SIGNED = re.compile(r"([+-]?\d+(?:\.\d+)?)\s*$")
THREE_WAY = {"EPL", "UCL"}
OUTCOMES = {"HOME", "AWAY", "DRAW"}
DATE = re.compile(r"originally scheduled for ([A-Z][a-z]{2}) (\d{1,2}), (\d{4})")
MONTHS = {
    m: i
    for i, m in enumerate(
        ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1
    )
}


def dec(value) -> Decimal | None:
    try:
        return Decimal(str(value)) if value not in (None, "") else None
    except InvalidOperation:
        return None


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w/ ]", " ", text.casefold())).strip()


def variants(team: str, league: str) -> set[str]:
    names = {team, ALIASES.get(league, {}).get(team, team)}
    words = team.split()
    names.update(" ".join(words[:i]) for i in range(1, len(words) + 1))
    if len(words) > 1:
        names.add(words[-1])  # tennis rules name the match by surname ("Medvedev vs Cobolli")
    return {norm(n) for n in names if n}


def name_match(subject: str, team: str, league: str) -> int:
    """2: the subject is the team's full name or alias; 1: a shortening of it; 0: neither."""

    s = norm(subject)
    if s in {norm(team), norm(ALIASES.get(league, {}).get(team, team))}:
        return 2
    return int(s in variants(team, league) or norm(team).startswith(s))


def names_only(subject: str, team: str, other: str, league: str) -> bool:
    """The rule's subject is ``team`` rather than ``other``: an exact name beats a shortening.

    "If Colorado wins the Colorado St. vs Colorado game" names Colorado, although "Colorado"
    also begins "Colorado St" (audit false alarm 2026-12-05).
    """

    return name_match(subject, team, league) > name_match(subject, other, league)


def mentions(rules: str, team: str, league: str) -> bool:
    text = norm(rules)
    return any(f" {v} " in f" {text} " for v in variants(team, league))


def proposition(rules: str) -> dict:
    """What the contract pays on, read from its rule text alone.

    Kalshi wordings seen 2026-12-01: "If X wins the ...", "If X wins by more than|over N
    points|goals ...", "If Tie is the result ...", and four totals forms: "If over N total
    points are scored", "If over N goals are scored", "If X and Y collectively score more than
    N", "If the teams collectively score more than N".
    """

    text = rules.strip()
    if text.startswith("If Tie is the result"):
        return {"kind": "draw"}
    m = re.match(r"If (.+?) wins by (?:over|more than) ([\d.]+) ", text)
    if m:
        return {"kind": "margin", "subject": m.group(1), "line": Decimal(m.group(2))}
    m = re.match(r"If (?:over|Over) ([\d.]+) ", text) or re.match(
        r"If .+? collectively score more than ([\d.]+) ", text
    )
    if m:
        return {"kind": "over", "line": Decimal(m.group(1))}
    m = re.match(r"If (.+?) wins ", text)
    if m:
        return {"kind": "winner", "subject": m.group(1)}
    return {"kind": "unknown"}


def no_side(yes_side: str, three_way: bool) -> str:
    if three_way:
        return "NOT_" + yes_side
    return {"HOME": "AWAY", "AWAY": "HOME", "OVER": "UNDER", "UNDER": "OVER"}.get(yes_side, "?")


def check_row(row: dict, contract: dict | None) -> list[tuple[str, str]]:
    """(check, problem) pairs; empty when the row is consistent."""

    problems: list[tuple[str, str]] = []
    league = str(row.get("league") or "")
    market_type = str(row.get("market_type") or "")
    yes_side = str(row.get("yes_side") or "").upper()
    side = str(row.get("side") or "").upper()
    home, away = str(row.get("home_team") or ""), str(row.get("away_team") or "")
    three_way = market_type == "MONEY" and league in THREE_WAY

    if side not in {yes_side, no_side(yes_side, three_way)}:
        problems.append(("SIDE", f"side {side} is neither YES ({yes_side}) nor its NO side"))
    venue_ask = row.get("venue_yes_ask") if side == yes_side else row.get("venue_no_ask")
    if dec(row.get("ask")) is not None and dec(row.get("ask")) != dec(venue_ask):
        problems.append(("ASK", f"ask {row.get('ask')} is not the venue ask {venue_ask}"))
    if contract is None:
        return problems

    rules = contract.get("rules_primary") or ""
    if not (mentions(rules, home, league) and mentions(rules, away, league)):
        problems.append(("EVENT", f"rule does not name both {home} and {away}: {rules[:120]}"))
    m = DATE.search(rules)
    start = datetime.fromisoformat(str(row["scheduled_start"]))
    if m:
        ruled = datetime(int(m.group(3)), MONTHS[m.group(1)], int(m.group(2)), tzinfo=UTC)
        if abs((start.date() - ruled.date()).days) > 1:
            problems.append(("DATE", f"rule date {ruled.date()} vs start {start.date()}"))

    prop = proposition(rules)
    strike = dec(row.get("strike"))
    yes_team = home if yes_side == "HOME" else away if yes_side == "AWAY" else None
    other = away if yes_side == "HOME" else home
    if market_type == "MONEY":
        if yes_side == "DRAW":
            if prop["kind"] != "draw":
                problems.append(("PROP", f"DRAW mapped to a non-tie rule: {rules[:100]}"))
        elif prop["kind"] != "winner" or not names_only(prop["subject"], yes_team, other, league):
            problems.append(("PROP", f"YES={yes_side} ({yes_team}) but rule: {rules[:100]}"))
    elif market_type == "SPREAD":
        favourite_side = "HOME" if strike is not None and strike < 0 else "AWAY"
        if prop["kind"] != "margin" or strike is None:
            problems.append(("PROP", f"spread mapped to a non-margin rule: {rules[:100]}"))
        else:
            if prop["line"] != abs(strike):
                problems.append(("PROP", f"line {prop['line']} vs strike {strike}"))
            if yes_side != favourite_side or not names_only(
                prop["subject"], yes_team, other, league
            ):
                problems.append(("PROP", f"YES={yes_side} strike {strike} but rule: {rules[:100]}"))
    elif market_type == "TOTAL" and (
        prop["kind"] != "over" or prop["line"] != strike or yes_side != "OVER"
    ):
        problems.append(("PROP", f"total {strike} YES={yes_side} but rule: {rules[:100]}"))
    return problems


def latest_rows(path: Path, limit: int) -> list[dict]:
    """The last ``limit`` lines of a large JSONL file, read from the end."""

    with path.open("rb") as handle:
        handle.seek(0, 2)
        size, block, data = handle.tell(), 1 << 20, b""
        while size > 0 and data.count(b"\n") <= limit:
            step = min(block, size)
            size -= step
            handle.seek(size)
            data = handle.read(step) + data
    lines = data.splitlines()[-limit:]
    rows = []
    for line in lines:
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def kalshi_contracts(
    raw_dir: Path, segments: int, wanted: set[str] | None = None
) -> dict[str, dict]:
    """Kalshi market records from the latest raw segments: only ``wanted`` tickers when given.

    Keeping every listed market (two hours of raw data, 100 MB+ uncompressed) was what grew the
    daily run to ~800 MB and got it killed for memory on 2026-12-08; it checks a few hundred."""

    files = sorted(raw_dir.glob("kalshi_rest-*.jsonl.gz"))[-segments:]
    live = raw_dir / "kalshi_rest.jsonl"
    found: dict[str, dict] = {}
    for path in [*files, *([live] if live.exists() else [])]:
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rt") as handle:
            for line in handle:
                try:
                    record = json.loads(line)
                    if record["metadata"].get("route") != "/markets":
                        continue
                    payload = json.loads(record["payload"])
                except (ValueError, KeyError, TypeError):
                    continue
                for market in payload.get("markets") or []:
                    if wanted is None or market.get("ticker") in wanted:
                        found[market["ticker"]] = market
    return found


def novig_markets(raw_dir: Path, segments: int, wanted: set[str] | None = None) -> dict[str, dict]:
    files = sorted(raw_dir.glob("novig_rest-*.jsonl.gz"))[-segments:]
    live = raw_dir / "novig_rest.jsonl"
    found: dict[str, dict] = {}
    for path in [*files, *([live] if live.exists() else [])]:
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rt") as handle:
            for line in handle:
                try:
                    record = json.loads(line)
                    if record["metadata"].get("route") != "/v3/public/catalog/markets":
                        continue
                    payload = json.loads(record["payload"])
                except (ValueError, KeyError, TypeError):
                    continue
                for market in payload.get("items") or []:
                    if wanted is None or market.get("marketId") in wanted:
                        found[market["marketId"]] = market
    return found


def check_venue_row(row: dict, market: dict | None) -> list[tuple[str, str]]:
    """Independent re-derivation of one Novig row's side, line and price sanity."""

    problems: list[tuple[str, str]] = []
    gap = dec(row.get("mapping_midpoint_gap"))
    if gap is not None and gap > VENUE_MID_REJECT:
        problems.append(("VMID", f"Pinnacle fair {gap} from the Novig midpoint"))
    if market is None:
        return problems
    kind, side = str(market.get("marketType")), str(row.get("side") or "").upper()
    strike = dec(market.get("strike"))
    if kind in {"SPREAD", "TOTAL"} and strike != dec(row.get("strike")):
        problems.append(("VLINE", f"market line {strike} vs row strike {row.get('strike')}"))
    outcome = next(
        (
            o
            for o in market.get("outcomes") or []
            if o.get("outcomeId") == row.get("venue_outcome_id")
        ),
        None,
    )
    if outcome is None:
        problems.append(("VSIDE", "outcome id not in the market"))
        return problems
    name = str(outcome.get("name") or "")
    if kind == "TOTAL":
        derived = (
            "OVER"
            if name.lower().startswith("over")
            else "UNDER"
            if name.lower().startswith("under")
            else None
        )
    elif kind == "SPREAD":
        number = SIGNED.search(name)
        derived = None if number is None else "HOME" if dec(number.group(1)) == strike else "AWAY"
    else:
        derived = side  # MONEY: abbreviations only; covered by VMID
    if derived != side:
        problems.append(("VSIDE", f"outcome {name!r} re-derives as {derived}, row says {side}"))
    return problems


def audit_venue_rows(data_dir: Path, limit: int, segments: int) -> dict | None:
    path = data_dir / "derived" / "venue_census_rows.jsonl"
    if not path.exists():
        return None
    latest: dict[tuple[str, str], dict] = {}
    for row in latest_rows(path, limit):
        if row.get("venue_ticker") and row.get("side"):
            latest[(row["venue_ticker"], str(row["side"]).upper())] = row
    markets = novig_markets(data_dir / "raw", segments, {ticker for ticker, _ in latest})
    problems: dict[str, list] = defaultdict(list)
    for (ticker, side), row in latest.items():
        for check, problem in check_venue_row(row, markets.get(ticker)):
            problems[check].append({"market": ticker, "side": side, "problem": problem})
    return {
        "sides": len(latest),
        "with_market_record": sum(1 for t, _ in latest if t in markets),
        "problems": {k: {"count": len(v), "examples": v[:10]} for k, v in sorted(problems.items())},
    }


def audit_trades(db_path: Path) -> dict:
    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    rows = connection.execute(
        """
        select t.demo_trade_id, t.selection, t.status, t.settlement_note, m.yes_side,
               m.venue_ticker, t.strategy_version, t.settlement_source, t.venue_ref
        from demo_trades t join markets m on m.market_id = t.market_id
        where t.settlement_status = 'resolved'
        """
    ).fetchall()
    problems, counted = [], Counter()
    for trade_id, selection, status, note, yes_side, ticker, version, source, ref in rows:
        m = re.search(r"result=(\w+)", note or "")
        result = m.group(1) if m else None
        counted[result] += 1
        if result not in ("yes", "no"):
            continue
        if source == "kalshi_equivalent_contract_result":
            # A Novig/ProphetX position settled from the equivalent Kalshi contract: the
            # note's result is that contract's, so judge it by that contract's YES side, not
            # by the venue market's own orientation (often the opposite team).
            try:
                ref = json.loads(ref) if isinstance(ref, str) else (ref or {})
            except ValueError:
                ref = {}
            yes_side = ref.get("settlement_ref_yes_side")
            ticker = ref.get("settlement_ref_ticker") or ticker
            if not yes_side:
                problems.append(
                    {
                        "trade": trade_id,
                        "ticker": ticker,
                        "selection": selection,
                        "yes_side": None,
                        "result": result,
                        "status": status,
                        "version": version,
                        "problem": "no Kalshi reference side recorded",
                    }
                )
                continue
        holds_yes = str(selection).upper() == str(yes_side).upper()
        expected = "won" if holds_yes == (result == "yes") else "lost"
        if status != expected:
            problems.append(
                {
                    "trade": trade_id,
                    "ticker": ticker,
                    "selection": selection,
                    "yes_side": yes_side,
                    "result": result,
                    "status": status,
                    "version": version,
                }
            )
    return {"settled": len(rows), "by_result": dict(counted), "problems": problems}


LIVE_PICKUP_GRACE_SECONDS = 300  # a paper signal while armed must have a live row by then
LIVE_SETTLE_LAG_HOURS = 12  # paper settled, live still open this long after: flag


def _ts(value) -> datetime | None:
    if not value:
        return None
    moment = datetime.fromisoformat(str(value))
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def armed_at(events: list[tuple], moment: datetime) -> bool:
    """Whether real money was switched on at ``moment``, from the ordered control log."""

    state = False
    for at, action in events:
        if at > moment:
            break
        if action == "arm":
            state = True
        elif action in ("disarm", "auto_disarm"):
            state = False
    return state


def audit_live(db_path: Path, now: datetime | None = None, days: int = 7) -> dict:
    """Paper ↔ real-money parity for the mirrored strategy (read-only).

    * MISSING: a paper signal opened while real money was ON has no live record (neither an
      order nor a recorded skip) after the pickup grace.
    * RESULT: the live position and its paper trade (the same exact bet) settled opposite ways.
    * LAG: the paper trade settled more than LIVE_SETTLE_LAG_HOURS ago, the live one is open.
    """

    now = now or datetime.now(UTC)
    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    tables = {r[0] for r in connection.execute("select name from sqlite_master")}
    if "live_orders" not in tables or "live_control_events" not in tables:
        return {"checked": 0, "problems": {}}
    events = [
        (_ts(at), action)
        for at, action in connection.execute(
            "select at, action from live_control_events order by at, event_id"
        )
        if action in ("arm", "disarm", "auto_disarm")
    ]
    since = (now - timedelta(days=days)).isoformat()
    paper = connection.execute(
        """
        select t.demo_trade_id, t.strategy_id, t.created_at, t.status, t.closed_at,
               o.live_order_id, o.status, o.position_status, o.payout, o.filled_count,
               o.venue_ticker, o.strategy_id
        from demo_trades t left join live_orders o on o.demo_trade_id = t.demo_trade_id
        where t.strategy_id in ('ssd-paper-ev', 'ssd-paper-ev-best')
          and t.data_environment = 'live' and t.entry_audit is null and t.created_at >= ?
        """,
        (since,),
    ).fetchall()
    # The mirrored strategy at any moment is whichever one the live rows of that period name;
    # only rows of a strategy that has ever been mirrored are checked for MISSING.
    mirrored = {r[11] for r in paper if r[11]}
    problems: dict[str, list] = defaultdict(list)
    counts = Counter()
    for (
        trade_id,
        strategy,
        created,
        status,
        closed,
        live_id,
        live_status,
        position,
        payout,
        filled,
        ticker,
        _,
    ) in paper:
        created_at = _ts(created)
        if live_id is None:
            if (
                strategy in mirrored
                and created_at is not None
                and (now - created_at).total_seconds() > LIVE_PICKUP_GRACE_SECONDS
                and armed_at(events, created_at)
                # the newest live row's strategy is the one being mirrored now
                and strategy == _mirrored_at(connection, created_at)
            ):
                problems["MISSING"].append({"trade": trade_id, "opened": created})
            counts["not_mirrored"] += 1
            continue
        counts[live_status] += 1
        if position == "settled" and status in ("won", "lost") and filled:
            payout_d, filled_d = Decimal(payout or 0), Decimal(filled)
            live_won = payout_d >= filled_d * Decimal("0.99")
            live_lost = payout_d == 0
            if (live_won and status == "lost") or (live_lost and status == "won"):
                problems["RESULT"].append(
                    {"trade": trade_id, "live": live_id, "ticker": ticker, "paper": status}
                )
        if position == "open" and status in ("won", "lost") and closed:
            closed_at = _ts(closed)
            if closed_at and now - closed_at > timedelta(hours=LIVE_SETTLE_LAG_HOURS):
                problems["LAG"].append({"trade": trade_id, "live": live_id, "ticker": ticker})
    return {
        "checked": len(paper),
        "by_live_status": dict(counts),
        "problems": {k: {"count": len(v), "examples": v[:10]} for k, v in sorted(problems.items())},
    }


def _mirrored_at(connection, moment: datetime) -> str | None:
    """The strategy real money mirrored around ``moment``: the nearest live row's strategy."""

    before = connection.execute(
        "select strategy_id from live_orders where submitted_at <= ? "
        "order by submitted_at desc limit 1",
        (moment.isoformat(),),
    ).fetchone()
    after = connection.execute(
        "select strategy_id from live_orders where submitted_at > ? order by submitted_at limit 1",
        (moment.isoformat(),),
    ).fetchone()
    if before and after and before[0] != after[0]:
        return None  # the mirrored strategy changed around here: don't guess
    row = before or after
    return row[0] if row else None


def audit_db_markets(db_path: Path, contracts: dict[str, dict]) -> dict:
    """Every stored market that ever became an opportunity or a trade, against its rule."""

    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    rows = connection.execute(
        """
        select m.venue_ticker, m.market_type, m.strike, m.yes_side, e.league,
               e.home_participant, e.away_participant, e.scheduled_start,
               exists(select 1 from demo_trades t where t.market_id = m.market_id)
        from markets m join events e on e.event_id = m.event_id
        where m.market_id in (select market_id from opportunities)
           or m.market_id in (select market_id from demo_trades)
        """
    ).fetchall()
    counted, problems = Counter(), []
    for ticker, market_type, strike, yes_side, league, home, away, start, traded in rows:
        contract = contracts.get(ticker)
        counted["verified" if contract else "rules_unavailable"] += 1
        if traded:
            counted["traded_" + ("verified" if contract else "rules_unavailable")] += 1
        if contract is None:
            continue
        row = {
            "league": league,
            "market_type": market_type,
            "strike": strike,
            "yes_side": yes_side,
            "side": yes_side,
            "home_team": home,
            "away_team": away,
            "scheduled_start": str(start).replace(" ", "T"),
        }
        for check, problem in check_row(row, contract):
            problems.append(
                {"ticker": ticker, "traded": bool(traded), "check": check, "problem": problem}
            )
    return {"markets": len(rows), "coverage": dict(counted), "problems": problems}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--rows", type=int, default=200_000)
    parser.add_argument("--segments", type=int, default=3)
    parser.add_argument("--db", type=Path, default=None)
    parser.add_argument(
        "--db-markets", action="store_true", help="also audit every stored opportunity/trade market"
    )
    parser.add_argument(
        "--max-memory-mb",
        type=int,
        default=MAX_MEMORY_MB,
        help="stop with a recorded failure instead of growing past this (0 = no cap)",
    )
    args = parser.parse_args(argv)
    failure = args.data_dir / "derived" / "mapping_audit_failure.json"
    cap_memory(args.max_memory_mb)
    try:
        code = run_audit(args)
    except MemoryError:
        # The cap, not the kernel, stopped it: no "killed for memory" on the runner and no
        # pressure on the 2 GB host; the system page shows this record (nfr.api.system).
        failure.write_text(
            json.dumps(
                {
                    "at": datetime.now(UTC).isoformat(),
                    "error": f"stopped at its {args.max_memory_mb} MB memory cap",
                }
            )
            + "\n"
        )
        print(f"mapping audit stopped at its {args.max_memory_mb} MB memory cap", file=sys.stderr)
        return 2
    failure.unlink(missing_ok=True)
    return code


MAX_MEMORY_MB = 600


def cap_memory(megabytes: int) -> None:
    """Address-space cap: allocations past it raise MemoryError in this process."""

    if megabytes <= 0:
        return
    import resource

    limit = megabytes * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))


def run_audit(args) -> int:

    rows = latest_rows(args.data_dir / "derived" / "board_census_rows.jsonl", args.rows)
    latest: dict[tuple[str, str], dict] = {}
    for row in rows:
        if row.get("kalshi_ticker") and row.get("side"):
            latest[(row["kalshi_ticker"], str(row["side"]).upper())] = row
    contracts = kalshi_contracts(
        args.data_dir / "raw",
        args.segments,
        None if args.db_markets else {ticker for ticker, _ in latest},
    )

    problems: dict[str, list] = defaultdict(list)
    coverage = Counter()
    gaps: list[float] = []
    fair_by_ticker: dict[str, dict[str, Decimal]] = defaultdict(dict)
    for (ticker, side), row in latest.items():
        contract = contracts.get(ticker)
        key = f"{row.get('league')} {row.get('market_type')}"
        coverage[(key, "verified" if contract else "rules_unavailable")] += 1
        for check, problem in check_row(row, contract):
            problems[check].append({"ticker": ticker, "side": side, "problem": problem})
        devig = row.get("devig_probabilities") or {}
        proportional = dec(devig.get("proportional", row.get("fair_probability")))
        if proportional is not None:
            fair_by_ticker[ticker][side] = proportional
        fair, bid, ask = (
            dec(row.get("fair_probability")),
            dec(row.get("venue_yes_bid")),
            dec(row.get("venue_yes_ask")),
        )
        if row.get("fair_valid") is True and fair is not None and bid and ask:
            yes_fair = fair if side == str(row.get("yes_side")).upper() else 1 - fair
            gap = abs(yes_fair - (bid + ask) / 2)
            gaps.append(float(gap))
            if gap > PRICE_WARN:
                problems["PRICE"].append(
                    {
                        "ticker": ticker,
                        "side": side,
                        "problem": f"YES fair {yes_fair:.3f} vs Kalshi mid {(bid + ask) / 2:.3f}",
                    }
                )
    for ticker, sides in fair_by_ticker.items():
        if len(sides) == 2 and abs(sum(sides.values()) - 1) > Decimal("1e-9"):
            problems["COMPLEMENT"].append(
                {"ticker": ticker, "problem": f"sides sum to {sum(sides.values())}"}
            )

    gaps.sort()
    report = {
        "generated_at": datetime.now(UTC).isoformat(),
        "rows_read": len(rows),
        "contract_sides": len(latest),
        "contracts_with_rules": sum(1 for t, _ in latest if t in contracts),
        "coverage": {f"{k} [{v}]": n for (k, v), n in sorted(coverage.items())},
        "price_gap": {
            "n": len(gaps),
            "median": gaps[len(gaps) // 2] if gaps else None,
            "p99": gaps[int(len(gaps) * 0.99)] if gaps else None,
            "max": gaps[-1] if gaps else None,
        },
        "problems": {
            check: {"count": len(items), "examples": items[:10]}
            for check, items in sorted(problems.items())
        },
    }
    venues = audit_venue_rows(args.data_dir, args.rows, args.segments)
    if venues is not None:
        report["venues"] = venues
    if args.db:
        report["settled_trades"] = audit_trades(args.db)
        report["live"] = audit_live(args.db)
        if args.db_markets:
            report["stored_markets"] = audit_db_markets(args.db, contracts)
    out = args.data_dir / "derived" / "mapping_audit.json"
    out.write_text(json.dumps(report, indent=1, default=str) + "\n")
    print(json.dumps(report, indent=1, default=str))
    failed = any(c != "PRICE" for c in problems)
    failed |= bool((report.get("settled_trades") or {}).get("problems"))
    failed |= bool((report.get("live") or {}).get("problems"))
    failed |= bool((report.get("stored_markets") or {}).get("problems"))
    failed |= bool((report.get("venues") or {}).get("problems"))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
