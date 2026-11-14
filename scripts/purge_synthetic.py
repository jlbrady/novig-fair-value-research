"""Delete every ``data_environment = 'synthetic'`` row from a store.

    python scripts/purge_synthetic.py            # dry run: counts only
    python scripts/purge_synthetic.py --apply    # delete (take a backup first)

Seeded demo rows exist for local development and contract tests. A production store should
hold only live research and paper records, so this removes the synthetic rows in foreign-key
order and never touches a live row. A synthetic event or market that a live row still
references is kept, not deleted.
"""

from __future__ import annotations

import argparse
import json

from sqlalchemy import text

from nfr.persistence import db

# Child tables first so foreign keys are never violated.
TABLES = ("demo_trades", "observations", "opportunities", "markets", "events")
GUARDS = {
    "markets": (
        "market_id NOT IN (SELECT market_id FROM observations UNION "
        "SELECT market_id FROM opportunities UNION SELECT market_id FROM demo_trades)"
    ),
    "events": (
        "event_id NOT IN (SELECT event_id FROM markets UNION "
        "SELECT event_id FROM opportunities UNION SELECT event_id FROM demo_trades)"
    ),
}


def purge(database_url: str | None = None, *, apply: bool = False) -> dict[str, int]:
    engine = db.engine_for(database_url)
    counts: dict[str, int] = {}
    with engine.begin() as connection:
        for table in TABLES:
            where = "data_environment = 'synthetic'"
            if apply and table in GUARDS:
                where += f" AND {GUARDS[table]}"
            if apply:
                counts[table] = connection.execute(
                    text(f"DELETE FROM {table} WHERE {where}")
                ).rowcount
            else:
                counts[table] = connection.execute(
                    text(f"SELECT COUNT(*) FROM {table} WHERE {where}")
                ).scalar_one()
    return counts


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="delete instead of counting")
    parser.add_argument("--database-url", default=None)
    args = parser.parse_args(argv)
    result = purge(args.database_url, apply=args.apply)
    print(json.dumps({"applied": args.apply, "synthetic_rows": result}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
