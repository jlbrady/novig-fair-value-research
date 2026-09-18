"""The committed contract artifacts must be generated, never stale.

`api/openapi.json` and `api/examples/*.json` are the interface the frontend codes against;
these tests fail the moment either drifts from the live application.
"""

import json
from pathlib import Path

from nfr.api.app import create_app
from scripts.export_examples import response_set

ROOT = Path(__file__).resolve().parents[1]
OPENAPI = ROOT / "api" / "openapi.json"
EXAMPLES = ROOT / "api" / "examples"


def test_committed_openapi_matches_the_live_app():
    live = json.dumps(create_app().openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    assert OPENAPI.read_text() == live, "api/openapi.json is stale; run scripts/export_openapi.py"


def test_committed_examples_match_the_live_api():
    for name, payload in response_set().items():
        committed = json.loads((EXAMPLES / name).read_text())
        assert committed == payload, f"api/examples/{name} is stale; run scripts/export_examples.py"


def test_every_documented_path_is_read_only():
    schema = json.loads(OPENAPI.read_text())
    methods = {method.lower() for path in schema["paths"].values() for method in path}
    assert methods <= {"get"}, f"write methods leaked into the contract: {methods}"
