"""Create the research store schema.

    .venv/bin/python scripts/init_db.py [--database-url sqlite:///data/research.db]
    .venv/bin/python scripts/init_db.py --drop        # development only

Idempotent: safe to run repeatedly. Records the schema version in `schema_migrations`.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sqlalchemy import inspect

from nfr.persistence import drop_all, engine_for, init_db


def main(argv=None):
    parser = argparse.ArgumentParser(description="Initialise the research database")
    parser.add_argument("--database-url", default=None, help="overrides DATABASE_URL")
    parser.add_argument(
        "--drop", action="store_true", help="drop every table first (development only)"
    )
    args = parser.parse_args(argv)
    if args.drop:
        drop_all(args.database_url)
        print("dropped all tables")
    init_db(args.database_url)
    engine = engine_for(args.database_url)
    tables = sorted(inspect(engine).get_table_names())
    print(f"database: {engine.url.render_as_string(hide_password=True)}")
    print(f"tables: {', '.join(tables)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
