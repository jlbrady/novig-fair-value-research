"""Paper-only guarantees (nfr.safety, docs/SAFETY.md). A failure here means real money could move.

These tests are the build's tripwire: they fail if any code gains a way to send a write
request to a venue, if the signer would authenticate one, or if the deployment hands a
spend-capable credential to a container.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from nfr import safety
from nfr.kalshi import Signer
from scripts.host_agent import credential_presence

ROOT = Path(__file__).resolve().parents[1]
CODE = [p for d in ("src", "research", "scripts") for p in (ROOT / d).rglob("*.py")]
WRITE_CALL = re.compile(r"\.(post|put|patch|delete)\(|\.request\(\s*[\"'](POST|PUT|PATCH|DELETE)")
ORDER_ROUTE = re.compile(r"portfolio/(orders|batch_orders)[^\"']*[\"']")


def test_execution_mode_is_paper():
    assert safety.EXECUTION_MODE == "paper"
    assert safety.ALLOWED_SIGNED_METHODS == {"GET"}


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "post"])
def test_the_kalshi_signer_refuses_anything_but_get(method):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    signer = Signer("key-id", key)
    assert "KALSHI-ACCESS-SIGNATURE" in signer.headers("GET", "/trade-api/v2/portfolio/fills")
    with pytest.raises(safety.LiveTradingDisabled):
        signer.headers(method, "/trade-api/v2/portfolio/orders")


def test_no_code_sends_a_write_request():
    offenders = [
        f"{path.relative_to(ROOT)}:{number}: {line.strip()}"
        for path in CODE
        for number, line in enumerate(path.read_text().splitlines(), 1)
        if WRITE_CALL.search(line)
    ]
    assert offenders == []


def test_order_routes_are_only_ever_read():
    for path in CODE:
        for line in path.read_text().splitlines():
            if ORDER_ROUTE.search(line):
                assert ".get(" in line or "get(" in line, f"{path}: {line.strip()}"


def test_websocket_commands_are_subscriptions_only():
    commands = set()
    for path in CODE:
        commands |= set(re.findall(r"[\"']cmd[\"']\s*:\s*[\"'](\w+)[\"']", path.read_text()))
    assert commands <= {"subscribe", "unsubscribe"}


def test_deployed_containers_get_no_spend_capable_credentials():
    compose = yaml.safe_load((ROOT / "docker-compose.backend.yml").read_text())
    for name, service in compose["services"].items():
        assert not any("secrets" in str(v) for v in service.get("volumes", [])), name
        env = service.get("environment", {})
        for variable in ("KALSHI_API_KEY_ID", "KALSHI_PRIVATE_KEY_PATH", "ODDS_API_KEY"):
            assert env.get(variable) == "", (name, variable)
    assert compose["services"]["api"]["environment"]["OWLS_INSIGHT_API_KEY"] == ""


def test_credential_reports_never_carry_values():
    present = credential_presence(["KALSHI_API_KEY_ID=abc123", "ODDS_API_KEY=", "PATH=/usr/bin"])
    assert present == {
        "KALSHI_API_KEY_ID": True,
        "KALSHI_PRIVATE_KEY_PATH": False,
        "ODDS_API_KEY": False,
    }
    exposure = safety.credential_exposure({"KALSHI_API_KEY_ID": "abc", "ODDS_API_KEY": ""})
    assert exposure == {"kalshi_key_id": True, "kalshi_private_key": False, "odds_api_key": False}
    assert "abc" not in repr(exposure)


def test_the_access_token_gate_is_off_until_configured_then_enforced(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'api.db'}")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from nfr.api.app import create_app
    from nfr.persistence import db

    db.init_db()
    monkeypatch.delenv("API_ACCESS_TOKEN", raising=False)
    with TestClient(create_app()) as client:
        assert client.get("/api/v1/monitoring").status_code == 200

    monkeypatch.setenv("API_ACCESS_TOKEN", "s3cret-token")
    with TestClient(create_app()) as client:
        assert client.get("/api/v1/health").status_code == 200  # deploy check stays open
        assert client.get("/api/v1/monitoring").status_code == 401
        wrong = {"x-research-token": "nope"}
        assert client.get("/api/v1/monitoring", headers=wrong).status_code == 401
        right = {"x-research-token": "s3cret-token"}
        assert client.get("/api/v1/monitoring", headers=right).status_code == 200
        body = client.get("/api/v1/system/health", headers=right).json()
        access = next(c for c in body["checks"] if c["id"] == "api_access")
        assert access["status"] == "ok"
