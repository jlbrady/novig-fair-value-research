"""Generate api/openapi.json from the live FastAPI app. Never hand-maintain the schema.

    .venv/bin/python scripts/export_openapi.py            # write api/openapi.json
    .venv/bin/python scripts/export_openapi.py --check    # fail if the committed file drifts
    .venv/bin/python scripts/export_openapi.py --print    # write to stdout
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nfr.api.app import create_app

OUT = ROOT / "api" / "openapi.json"


def render() -> str:
    schema = create_app().openapi()
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify the committed file")
    parser.add_argument("--print", dest="to_stdout", action="store_true")
    args = parser.parse_args(argv)
    text = render()
    if args.to_stdout:
        print(text, end="")
        return 0
    if args.check:
        if not OUT.exists():
            print(f"missing {OUT}; run without --check to generate it")
            return 1
        if OUT.read_text() != text:
            print(f"{OUT} is stale; regenerate with scripts/export_openapi.py")
            return 1
        print(f"{OUT} matches the live app")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text)
    print(f"wrote {OUT} ({len(text)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
