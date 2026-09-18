"""Propose provider->Kalshi participant aliases from exact start-time concordance.

Proposals only: nothing here approves a mapping. A proposal is emitted when exactly one
Kalshi event and exactly one provider event share the same scheduled start (to the
minute) inside the same competition, and the Kalshi event exposes exactly two
participants. Where a participant is already aliased, the proposal must agree with the
reviewed alias or it is flagged as a disagreement for review.

The Kalshi event ticker embeds the schedule in US Eastern local time (for example
``KXMLBGAME-26SEP172138MINLAA`` is 2026-09-17 21:38 ET), which is how the start is parsed
without an extra request per event.
"""

import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from nfr.domain import utc
from nfr.sports import ALIASES
from nfr.storage import dumps

# Layout is YYMMMDD then HHMM, e.g. KXMLBGAME-26SEP172138MINLAA is
# 2026-09-17 21:38 US Eastern.
TICKER = re.compile(
    r"^(?P<series>[A-Z0-9]+)-(?P<year>\d{2})(?P<month>[A-Z]{3})(?P<day>\d{2})(?P<hour>\d{2})(?P<minute>\d{2})(?P<codes>[A-Z0-9]+)$"
)
MONTH_NAMES = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
MONTHS = {name: index for index, name in enumerate(MONTH_NAMES, start=1)}
EASTERN = ZoneInfo("America/New_York")


def event_start(ticker):
    match = TICKER.match(ticker)
    if not match:
        return None
    parts = match.groupdict()
    try:
        local = datetime(
            2000 + int(parts["year"]),
            MONTHS[parts["month"]],
            int(parts["day"]),
            int(parts["hour"]),
            int(parts["minute"]),
            tzinfo=EASTERN,
        )
    except (KeyError, ValueError):
        return None
    return local


def participants(title):
    if " vs " not in title:
        return None
    away, home = (part.strip() for part in title.split(" vs ", 1))
    return (away, home) if away and home else None


def propose(kalshi_events, provider_events, league, known=None):
    """Pair events by identical start minute, then propose participant aliases."""
    known = known or ALIASES.get(league, {})
    by_start = defaultdict(list)
    for event in provider_events:
        by_start[utc(event["commence_time"]).replace(second=0, microsecond=0)].append(event)
    proposals, disagreements, unmatched = [], [], []
    for kalshi in kalshi_events:
        start = event_start(kalshi["event_ticker"])
        if start is None:
            unmatched.append({"event": kalshi["event_ticker"], "reason": "unparsable ticker"})
            continue
        candidates = by_start.get(
            start.astimezone(ZoneInfo("UTC")).replace(second=0, microsecond=0), []
        )
        names = participants(kalshi.get("title") or "")
        if len(candidates) != 1 or names is None:
            unmatched.append(
                {
                    "event": kalshi["event_ticker"],
                    "reason": "no unique provider event at the same start"
                    if candidates != 1
                    else "unparsable participants",
                }
            )
            continue
        provider = candidates[0]
        pairs = [
            (names[0], provider["away_team"]),
            (names[1], provider["home_team"]),
        ]
        for kalshi_name, provider_name in pairs:
            proposal = {
                "league": league,
                "kalshi": kalshi_name,
                "provider": provider_name,
                "event": kalshi["event_ticker"],
                "start": start.isoformat(),
            }
            existing = known.get(provider_name)
            if existing is None:
                proposals.append(proposal | {"status": "PROPOSED"})
            elif existing == kalshi_name:
                proposals.append(proposal | {"status": "MATCHES_REVIEWED_ALIAS"})
            else:
                disagreements.append(proposal | {"status": "DISAGREES", "reviewed": existing})
    return {
        "league": league,
        "kalshi_events": len(kalshi_events),
        "provider_events": len(provider_events),
        "proposals": proposals,
        "disagreements": disagreements,
        "unmatched": unmatched,
    }


def record(result, path="data/derived/alias_proposals.json"):
    Path(path).write_text(dumps(result) + "\n")
    return result


if __name__ == "__main__":
    import sys

    import httpx

    from nfr.sports import PROFILES

    league = sys.argv[1] if len(sys.argv) > 1 else "MLB"
    if len(sys.argv) > 2:
        payload = json.loads(Path(sys.argv[2]).read_text())
        result = propose(payload["kalshi"], payload["provider"], league)
    else:
        series = PROFILES[league][7]
        api_key = next(
            line.split("=", 1)[1].strip()
            for line in Path(".env").read_text().splitlines()
            if line.startswith("OWLS_INSIGHT_API_KEY")
        )
        with httpx.Client(timeout=30) as http:
            kalshi = http.get(
                "https://external-api.kalshi.com/trade-api/v2/events",
                params={"series_ticker": series, "status": "open", "limit": 100},
            ).json()["events"]
            board = http.get(
                f"https://api.owlsinsight.com/api/v1/{PROFILES[league][0]}/realtime",
                params={"league": PROFILES[league][4] or league},
                headers={"Authorization": f"Bearer {api_key}"},
            ).json()["data"]
        result = propose(kalshi, board, league)
    record(result)
    print(
        dumps(
            {
                "league": result["league"],
                "kalshi_events": result["kalshi_events"],
                "provider_events": result["provider_events"],
                "proposals": result["proposals"],
                "disagreements": result["disagreements"],
                "unmatched": len(result["unmatched"]),
            }
        )
    )
