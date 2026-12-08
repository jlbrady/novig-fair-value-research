"""Flag paper trades that fail an integrity check (nfr.services.trade_integrity).

    python scripts/flag_trade_integrity.py            # dry run: print what would be flagged
    python scripts/flag_trade_integrity.py --apply    # write demo_trades.entry_audit

Only the flag column is written; nothing is deleted. Flagged trades count in no view. Run
hourly by cron (deploy/cron-sillysportsdash) so a future bug's trades are caught within the hour.
"""

from __future__ import annotations

import argparse
import json
import sys

from nfr.services.trade_integrity import audit


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="write the flags (default: dry run)")
    args = parser.parse_args(argv)
    result = audit(apply=args.apply)
    json.dump(result, sys.stdout, indent=2, default=str)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
