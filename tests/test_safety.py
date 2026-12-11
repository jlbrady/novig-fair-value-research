"""Execution guarantees (nfr.safety, docs/SAFETY.md, docs/LIVE_TRADING.md). A failure here means
money could move in a way the owner did not approve.

Real-money execution was added on 2026-12-01 as the owner's reviewed change. These tests pin
its shape: exactly one module may send a venue write, to exactly one route (create order);
the signer signs nothing else; only the executor container holds the trade key; the server
switch is never set by the repository; the arm switch defaults to OFF; the API's only write
route is the token-protected arm switch.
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
VENUE_MODULE = ROOT / "src/nfr/live/venue.py"
SAFETY_MODULE = ROOT / "src/nfr/safety.py"
WRITE_CALL = re.compile(r"\.(post|put|patch|delete)\(|\.request\(\s*[\"'](POST|PUT|PATCH|DELETE)")
ORDER_ROUTE = re.compile(r"portfolio/(orders|batch_orders|events/orders)[^\"']*[\"']")
FORBIDDEN_ROUTES = re.compile(
    r"portfolio/(transfers?|withdraw\w*|deposit\w*|subaccounts?|order_groups|batch_orders)"
    r"|api_keys|/decrease|/amend",
)
# Paper-only venues (docs/VENUE_VERIFICATION_NOVIG_PROPHETX.md): no order, key, account,
# token or RFQ route may appear anywhere in the code, read or not.
NOVIG_TRADING_ROUTES = re.compile(
    r"/v3/orders|/v3/keys|/v3/account/subaccounts|/v3/echo|emm/(orders|kill|strike-requests)"
    r"|emm-token|/rfq/"
)
PROPHETX_TRADING_ROUTES = re.compile(
    r"mm/(submit_order|submit_multiple_orders|cancel_\w+|close_position|quote_close\w*)"
    r"|auth/refresh|mm/websocket|mm/pusher"
)
# ProphetX serves no market data without a session. The owner approved (2026-12-02, "Allow
# ProphetX prices") exactly one login, in the paper price reader (nfr.venues.prophetx,
# executor only): the only non-GET call besides Kalshi's create order, in exactly one place.
PROPHETX_MODULE = ROOT / "src/nfr/venues/prophetx.py"
PROPHETX_LOGIN = re.compile(r"auth/login")
# Owner rule (2026-12-02): "Strictly prohibit adding funds." No route string on any venue that
# deposits, withdraws, transfers, funds, pays or touches a wallet/cashier may exist in code.
FUNDS_ROUTES = re.compile(
    r"[\"'][^\"'\s]*/[^\"'\s]*(deposit|withdraw|transfer|/fund|payment|cashier|wallet|payout)"
    r"[^\"'\s]*[\"']",
    re.IGNORECASE,
)
# Order verbs of both venues' WebSockets (Novig place/cancel/cancel_all; ProphetX's private
# order channel).
VENUE_WS_ORDER_VERBS = re.compile(
    r"[\"'](type|op|action|cmd|verb|method)[\"']\s*:\s*[\"'](place|cancel|cancel_all)[\"']"
    r"|private-service="
)
CREDENTIALS = (
    "KALSHI_API_KEY_ID",
    "KALSHI_PRIVATE_KEY_PATH",
    "KALSHI_TRADE_KEY_ID",
    "KALSHI_TRADE_KEY_PATH",
    "NOVIG_KEY_ID",
    "NOVIG_KEY_PATH",
    "NOVIG_TRADE_KEY_ID",
    "NOVIG_TRADE_KEY_PATH",
    "PROPHETX_API_KEY",
    "ODDS_API_KEY",
)


def compose():
    return yaml.safe_load((ROOT / "docker-compose.backend.yml").read_text())


# -- the build ------------------------------------------------------------------------------


def test_execution_mode_is_gated_live_with_one_signable_write():
    assert safety.EXECUTION_MODE == "gated-live"
    assert safety.ALLOWED_SIGNED_METHODS == {"GET", "POST"}
    assert safety.ALLOWED_SIGNED_WRITES == {("POST", "/trade-api/v2/portfolio/events/orders")}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/trade-api/v2/portfolio/orders"),  # legacy create (410 at Kalshi anyway)
        ("POST", "/trade-api/v2/portfolio/events/orders/batched"),
        ("POST", "/trade-api/v2/portfolio/events/orders/x/amend"),
        ("POST", "/trade-api/v2/portfolio/events/orders/../transfers"),
        ("POST", "/trade-api/v2/portfolio/transfers"),
        ("POST", "/trade-api/v2/api_keys"),
        ("POST", "/trade-api/v2/portfolio/subaccounts"),
        ("POST", "/trade-api/v2/portfolio/batch_orders"),
        ("DELETE", "/trade-api/v2/portfolio/orders/abc"),
        ("DELETE", "/trade-api/v2/portfolio/events/orders"),
        ("PUT", "/trade-api/v2/portfolio/events/orders"),
        ("PATCH", "/trade-api/v2/portfolio/events/orders"),
        ("post", "/trade-api/v3/portfolio/events/orders"),
    ],
)
def test_the_kalshi_signer_refuses_every_other_write(method, path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    signer = Signer("key-id", key)
    assert "KALSHI-ACCESS-SIGNATURE" in signer.headers("GET", "/trade-api/v2/portfolio/fills")
    assert "KALSHI-ACCESS-SIGNATURE" in signer.headers("POST", safety.ORDER_CREATE_PATH)
    assert signer.headers("post", safety.ORDER_CREATE_PATH + "?x=1")  # query is not the path
    with pytest.raises(safety.LiveTradingDisabled):
        signer.headers(method, path)


def test_read_only_assertion_still_refuses_writes():
    safety.assert_read_only("GET")
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        with pytest.raises(safety.LiveTradingDisabled):
            safety.assert_read_only(method)


def test_only_the_allow_listed_write_call_sites_exist_in_the_codebase():
    # Route decorators (``@router.post``) declare our own API, not a venue call.
    offenders = [
        (path, number, line.strip())
        for path in CODE
        for number, line in enumerate(path.read_text().splitlines(), 1)
        if WRITE_CALL.search(line) and not line.strip().startswith("@")
    ]
    assert sorted((p.relative_to(ROOT).as_posix(), line) for p, _n, line in offenders) == [
        # Multi-venue live trading (owner request 2026-12-02, docs/LIVE_MULTI_VENUE.md): one
        # order-create call per venue, each inside its trader's create_order (pinned below).
        (
            "src/nfr/live/novig_trader.py",
            "response = await self.http.post(self.api_base + path, content=body, headers=headers)",
        ),
        (
            "src/nfr/live/prophetx_trader.py",
            "response = await self.http.post(",
        ),
        (
            "src/nfr/live/venue.py",
            "response = await self.http.post(url, json=body, headers=headers)",
        ),
        # The ProphetX session login (paper prices only; owner approval, see PROPHETX_LOGIN).
        (
            "src/nfr/venues/prophetx.py",
            "response = await self._http.post(self._base + LOGIN_PATH, json=self._credentials)",
        ),
    ]


def test_the_write_call_is_inside_create_order_only():
    source = VENUE_MODULE.read_text()
    create = source[source.index("async def create_order") :]
    create = create[: create.index("\n    async def ", 1)]
    assert "self.http.post(" in create
    assert "if path != ORDER_CREATE_PATH" in create
    assert 'ORDER_ROUTE = "/portfolio/events/orders"' in source
    assert 'TIME_IN_FORCE = "immediate_or_cancel"' in source


def test_order_routes_are_only_read_outside_the_venue_module():
    for path in CODE:
        for line in path.read_text().splitlines():
            if not ORDER_ROUTE.search(line):
                continue
            if path in {VENUE_MODULE, SAFETY_MODULE}:
                continue  # the client itself, and the allow-list constant
            assert "get(" in line or "_read(" in line, f"{path}: {line.strip()}"


def test_no_code_references_money_movement_or_key_routes():
    offenders = [
        f"{path.relative_to(ROOT)}: {line.strip()}"
        for path in CODE
        for line in path.read_text().splitlines()
        if FORBIDDEN_ROUTES.search(line) and "FORBIDDEN_ROUTES" not in line
    ]
    assert offenders == []


def test_websocket_commands_are_subscriptions_only():
    commands = set()
    for path in CODE:
        commands |= set(re.findall(r"[\"']cmd[\"']\s*:\s*[\"'](\w+)[\"']", path.read_text()))
    assert commands <= {"subscribe", "unsubscribe"}


def test_no_code_references_a_novig_or_prophetx_trading_route():
    # Only the two order-create constants of multi-venue live trading (owner request
    # 2026-12-02); the traders derive their paths from them. Cancel, batch, key, subaccount,
    # close-position, refresh and websocket routes stay forbidden everywhere.
    offenders = [
        f"{path.relative_to(ROOT)}: {line.strip()}"
        for path in CODE
        for line in path.read_text().splitlines()
        if (NOVIG_TRADING_ROUTES.search(line) or PROPHETX_TRADING_ROUTES.search(line))
    ]
    # Plus one read (owner request 2026-12-03): the Novig subaccount balance route, pinned below.
    assert offenders == [
        'src/nfr/safety.py: NOVIG_ORDER_CREATE_PATH = "/v3/orders"',
        'src/nfr/safety.py: PROPHETX_ORDER_CREATE_PATH = "/partner/v4/mm/submit_order"',
        'src/nfr/safety.py: NOVIG_SUBACCOUNT_BALANCE_PATH = "/v3/account/subaccounts/{key_id}/balance"',
    ]


# -- the one Novig subaccount read (owner request 2026-12-03, Live page) ---------------------

SUBACCOUNT_KEY = "8f14e45f-ceea-467a-9575-6f2a5c4f0b1d"


def test_the_only_novig_subaccount_route_is_one_balance_get():
    assert safety.NOVIG_SUBACCOUNT_BALANCE_PATH == "/v3/account/subaccounts/{key_id}/balance"
    path = f"/v3/account/subaccounts/{SUBACCOUNT_KEY}/balance"
    assert safety.novig_subaccount_balance_path(SUBACCOUNT_KEY) == path
    assert safety.novig_subaccount_balance_path(f" {SUBACCOUNT_KEY.upper()} ") == path
    safety.assert_novig_read("GET", path)
    safety.assert_novig_read("get", path)
    safety.assert_novig_read("GET", "/v3/history/markets/abc")  # other reads unchanged
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        with pytest.raises(safety.LiveTradingDisabled):
            safety.assert_novig_read(method, path)


@pytest.mark.parametrize(
    "key_id",
    ["", "abc", "x/fund", "../keys", SUBACCOUNT_KEY + "/fund", SUBACCOUNT_KEY + "x", "{key_id}"],
)
def test_the_subaccount_balance_path_takes_only_a_uuid(key_id):
    with pytest.raises(safety.LiveTradingDisabled):
        safety.novig_subaccount_balance_path(key_id)


@pytest.mark.parametrize(
    "path",
    [
        "/v3/account/subaccounts",  # the list
        "/v3/account/subaccounts/",
        f"/v3/account/subaccounts/{SUBACCOUNT_KEY}",  # label (PATCH) / read
        f"/v3/account/subaccounts/{SUBACCOUNT_KEY}/fund",
        f"/v3/account/subaccounts/{SUBACCOUNT_KEY}/transfer",
        f"/v3/account/subaccounts/{SUBACCOUNT_KEY}/keys",
        f"/v3/account/subaccounts/{SUBACCOUNT_KEY}/balance/",
        f"/v3/account/subaccounts/{SUBACCOUNT_KEY}/balance/../fund",
        f"/v3/account/subaccounts/{SUBACCOUNT_KEY}/../{SUBACCOUNT_KEY}/balance",
        f"/v3/account/subaccounts/{SUBACCOUNT_KEY.upper()}/balance",
        f"/v3/account/Subaccounts/{SUBACCOUNT_KEY}/balance",
        "/v3/account/subaccounts/abc/x/balance",
        f"/v3/account/subaccounts/{SUBACCOUNT_KEY}%2Ffund/balance",
        f"/v3/history/%2e%2e/account/subaccounts/{SUBACCOUNT_KEY}/fund",
        f"/v3/subaccounts/{SUBACCOUNT_KEY}/balance",
        f"/v4/account/subaccounts/{SUBACCOUNT_KEY}/balance",
    ],
)
def test_both_novig_signers_refuse_every_other_subaccount_route(path):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from nfr.live.novig_trader import NovigTradeSigner
    from nfr.venues.novig import NovigSigner

    allowed = f"/v3/account/subaccounts/{SUBACCOUNT_KEY}/balance"
    for signer in (
        NovigSigner("key-id", Ed25519PrivateKey.generate()),
        NovigTradeSigner("key-id", Ed25519PrivateKey.generate()),
    ):
        assert "Novig-Signature" in signer.headers("GET", allowed)
        with pytest.raises(safety.LiveTradingDisabled):
            signer.headers("GET", path)
        for method in ("POST", "PATCH", "DELETE"):
            with pytest.raises(safety.LiveTradingDisabled):
                signer.headers(method, allowed)


def test_the_subaccount_balance_is_read_in_one_place_with_the_read_only_client():
    callers = [
        f"{path.relative_to(ROOT)}: {line.strip()}"
        for path in CODE
        for line in path.read_text().splitlines()
        if "novig_subaccount_balance_path(" in line and "def " not in line
    ]
    assert callers == ["src/nfr/venues/novig.py: path = novig_subaccount_balance_path(key_id)"]
    source = (ROOT / "src/nfr/venues/novig.py").read_text()
    read = source[source.index("    async def subaccount_balance") :]
    read = read[: read.index("\n    async def ", 1)]
    assert "await self.get(path, signed=True, record=False)" in read
    assert "assert_novig_read(method, path)" in source  # NovigSigner, GET only


def test_each_multi_venue_write_is_its_create_order_with_no_resting_time_in_force():
    for module, tif in (
        ("src/nfr/live/novig_trader.py", 'TIME_IN_FORCE = "IOC"'),
        ("src/nfr/live/prophetx_trader.py", 'ORDER_STRATEGY = "fillOrKill"'),
    ):
        source = (ROOT / module).read_text()
        assert tif in source, module
        create = source[source.index("    async def create_order") :]
        create = create[: create.index("\n    async def ", 1)]
        assert create.count("self.http.post(") == 1, module
        assert source.count("self.http.post(") == 1, module
        assert source.count(".post(") == 1, module
    novig = (ROOT / "src/nfr/live/novig_trader.py").read_text()
    assert 'assert_venue_write("novig", method, path)' in novig
    prophetx = (ROOT / "src/nfr/live/prophetx_trader.py").read_text()
    assert 'assert_venue_write("prophetx", "POST", urlsplit(url).path)' in prophetx


def test_the_multi_venue_write_allow_list_is_exactly_two_order_creates_and_off_by_default():
    assert safety.VENUE_ORDER_WRITES == {
        "novig": ("POST", "/v3/orders"),
        "prophetx": ("POST", "/partner/v4/mm/submit_order"),
    }
    assert safety.KNOWN_LIVE_VENUES == {"kalshi", "novig", "prophetx"}
    assert safety.live_venues({}) == {"kalshi"}
    for method, path in [
        ("DELETE", "/v3/orders"),
        ("POST", "/v3/orders/batch"),
        ("POST", "/partner/v4/mm/cancel_order"),
    ]:
        for venue in ("novig", "prophetx", "kalshi"):
            with pytest.raises(safety.LiveTradingDisabled):
                safety.assert_venue_write(venue, method, path)


def test_the_prophetx_login_route_appears_only_as_the_reader_constant():
    offenders = [
        f"{path.relative_to(ROOT)}: {line.strip()}"
        for path in CODE
        for line in path.read_text().splitlines()
        if PROPHETX_LOGIN.search(line)
    ]
    assert offenders == ['src/nfr/venues/prophetx.py: LOGIN_PATH = "/auth/login"']


def test_the_prophetx_reader_can_only_log_in_and_get_three_read_endpoints():
    from nfr.venues import prophetx

    assert prophetx.READ_PATHS == {
        "/mm/get_tournaments",
        "/mm/get_sport_events",
        "/v4/mm/get_multiple_markets",
    }
    source = PROPHETX_MODULE.read_text()
    login = source[source.index("    async def _login") :]
    login = login[: login.index("\n    async def ", 1)]
    assert "self._http.post(self._base + LOGIN_PATH" in login
    get = source[source.index("    async def _get") :]
    get = get[: get.index("\n    async def ", 1)]
    assert 'assert_read_only("GET")' in get
    assert "if path not in READ_PATHS" in get
    assert source.count("self._http.") == 2  # the login post and the guarded get


def test_no_code_references_a_route_that_moves_funds():
    offenders = [
        f"{path.relative_to(ROOT)}: {line.strip()}"
        for path in CODE
        for line in path.read_text().splitlines()
        if FUNDS_ROUTES.search(line)
    ]
    assert offenders == []


@pytest.mark.parametrize(
    "line",
    [
        'await http.post(base + "/partner/wallet/deposit", json=body)',
        '"/v3/account/subaccounts/abc/fund"',
        'client.get("/trade-api/v2/portfolio/transfers")',
        "'/v1/cashier/withdraw'",
        '"/partner/payments/payout"',
    ],
)
def test_the_funds_tripwire_catches_money_routes(line):
    assert FUNDS_ROUTES.search(line)


def test_no_code_sends_a_venue_websocket_order_verb():
    offenders = [
        f"{path.relative_to(ROOT)}: {line.strip()}"
        for path in CODE
        for line in path.read_text().splitlines()
        if VENUE_WS_ORDER_VERBS.search(line)
    ]
    assert offenders == []


@pytest.mark.parametrize(
    "line",
    [
        'await http.post("https://api.novig.com/v3/orders", json=order)',
        'client.request("DELETE", "/v3/orders/batch")',
        '"/nbx/v2/emm/orders/place"',
        'await self.get("/v3/keys")',
        'http.post(base + "/v4/mm/submit_order", json=body)',
        '"/v4/mm/cancel_all_orders"',
        'ws.send(json.dumps({"type": "place", "orders": []}))',
        'ws.send(json.dumps({"op": "cancel_all"}))',
        '"private-service=6-device_type=5-user=42"',
    ],
)
def test_the_venue_tripwires_catch_order_calls(line):
    assert (
        NOVIG_TRADING_ROUTES.search(line)
        or PROPHETX_TRADING_ROUTES.search(line)
        or VENUE_WS_ORDER_VERBS.search(line)
        or WRITE_CALL.search(line)
    )


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "post"])
def test_the_novig_signer_refuses_anything_but_get(method):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from nfr.venues.novig import NovigSigner

    signer = NovigSigner("key-id", Ed25519PrivateKey.generate())
    assert "Novig-Signature" in signer.headers("GET", "/v3/history/markets/abc")
    with pytest.raises(safety.LiveTradingDisabled):
        signer.headers(method, "/v3/history/markets/abc")


def test_the_server_switch_is_off_unless_exactly_one():
    assert safety.live_execution_enabled({"LIVE_EXECUTION_ENABLED": "1"})
    assert safety.live_execution_enabled({"LIVE_EXECUTION_ENABLED": " 1 "})
    for value in ("", "0", "true", "yes", "on", "11", "1.0", None):
        env = {} if value is None else {"LIVE_EXECUTION_ENABLED": value}
        assert not safety.live_execution_enabled(env), value


# -- the deployment -------------------------------------------------------------------------


def test_api_and_runner_get_no_spend_capable_credential():
    services = compose()["services"]
    for name in ("api", "runner"):
        service = services[name]
        assert not any("secrets" in str(v) for v in service.get("volumes", [])), name
        env = service.get("environment", {})
        for variable in (
            *CREDENTIALS,
            "LIVE_EXECUTION_ENABLED",
            "LIVE_VENUES",
            "LIVE_MIRROR_STRATEGY",
        ):
            assert env.get(variable) == "", (name, variable)
    assert services["api"]["environment"]["OWLS_INSIGHT_API_KEY"] == ""
    assert services["runner"]["environment"]["LIVE_CONTROL_TOKEN"] == ""


def test_only_the_executor_holds_the_trade_key_and_nothing_else():
    services = compose()["services"]
    assert set(services) == {"api", "runner", "executor"}
    executor = services["executor"]
    env = executor["environment"]
    for variable in (
        "OWLS_INSIGHT_API_KEY",
        "ODDS_API_KEY",
        "KALSHI_API_KEY_ID",
        "KALSHI_PRIVATE_KEY_PATH",
        "LIVE_CONTROL_TOKEN",
        "API_ACCESS_TOKEN",
    ):
        assert env.get(variable) == "", variable
    assert env["KALSHI_TRADE_KEY_PATH"].startswith("/run/secrets/live/")
    # Novig key: executor only (owner decision 2026-12-01), GET reads of results only.
    assert env["NOVIG_KEY_PATH"].startswith("/run/secrets/live/")
    assert "NOVIG_KEY_ID" not in env  # comes from the owner's .env, like the Kalshi key ID
    assert env.get("PROPHETX_API_KEY") == ""
    # The server switch comes only from the owner's .env on the server, never the repository.
    assert "LIVE_EXECUTION_ENABLED" not in env
    # Multi-venue: the venue and mirror switches and the Novig trading key ID likewise.
    assert "LIVE_VENUES" not in env and "LIVE_MIRROR_STRATEGY" not in env
    assert "NOVIG_TRADE_KEY_ID" not in env
    assert env["NOVIG_TRADE_KEY_PATH"] == "/run/secrets/live/novig-trade.pem"
    assert executor["volumes"] == ["./data:/data", "./secrets/live:/run/secrets/live:ro"]
    assert "ports" not in executor
    assert "live-executor" in " ".join(executor["command"])


def test_nginx_allows_a_write_only_on_the_arm_switch():
    conf = (ROOT / "deploy/nginx-sillysportsdash.conf").read_text()
    assert "^(GET|HEAD|OPTIONS)$" in conf
    assert "if ($uri = /api/v1/live/control)" in conf
    assert conf.count("/api/v1/live/") == 1  # only the control path is exempted
    assert "return 405" in conf


def test_credential_reports_never_carry_values():
    present = credential_presence(
        [
            "KALSHI_API_KEY_ID=abc123",
            "KALSHI_TRADE_KEY_ID=new",
            "NOVIG_KEY_ID=nv",
            "ODDS_API_KEY=",
            "PATH=/usr/bin",
        ]
    )
    assert present == {
        "KALSHI_API_KEY_ID": True,
        "KALSHI_PRIVATE_KEY_PATH": False,
        "KALSHI_TRADE_KEY_ID": True,
        "NOVIG_KEY_ID": True,
        "PROPHETX_API_KEY": False,
        "ODDS_API_KEY": False,
    }
    exposure = safety.credential_exposure(
        {
            "KALSHI_API_KEY_ID": "abc",
            "KALSHI_TRADE_KEY_ID": "zzz",
            "NOVIG_KEY_ID": "nnn",
            "PROPHETX_API_KEY": "ppp",
            "ODDS_API_KEY": "",
        }
    )
    assert exposure == {
        "kalshi_key_id": True,
        "kalshi_private_key": False,
        "kalshi_trade_key_id": True,
        "kalshi_trade_key": False,
        "novig_key_id": True,
        "novig_key": False,
        "prophetx_api_key": True,
        "odds_api_key": False,
    }
    for value in ("abc", "zzz", "nnn", "ppp"):
        assert value not in repr(exposure)


# -- the API --------------------------------------------------------------------------------


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'api.db'}")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("API_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("LIVE_CONTROL_TOKEN", raising=False)
    from nfr.persistence import db

    db.init_db()


def test_the_access_token_gate_is_off_until_configured_then_enforced(api, monkeypatch):
    from nfr.api.app import create_app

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


def _all_routes(routes):
    """Every route object, through included routers (FastAPI nests them)."""
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is not None:
            yield from _all_routes(inner.routes)
        else:
            yield route


def test_the_api_has_no_websocket_route(api):
    # The token gate is an HTTP middleware, which never sees a WebSocket connection. A WebSocket
    # route would need its own token check (and nginx does not proxy upgrades today).
    from starlette.routing import WebSocketRoute

    from nfr.api.app import create_app

    routes = list(_all_routes(create_app().routes))
    assert len(routes) > 15
    assert not [
        r for r in routes if isinstance(r, WebSocketRoute) or "WebSocket" in type(r).__name__
    ]


def test_every_route_but_health_refuses_a_missing_or_wrong_token(api, monkeypatch):
    # Walks the whole schema, so a route added later is covered without editing this test.
    from nfr.api.app import create_app

    monkeypatch.setenv("API_ACCESS_TOKEN", "s3cret-token")
    app = create_app()
    paths = app.openapi()["paths"]
    with TestClient(app) as client:
        for path, methods in paths.items():
            url = re.sub(r"\{[^}]+\}", "x", path)
            for method in methods:
                for headers in ({}, {"x-research-token": "nope"}, {"x-research-token": ""}):
                    status = client.request(method.upper(), url, headers=headers).status_code
                    if path == "/api/v1/health":
                        assert status == 200, (method, path)
                    else:
                        assert status == 401, (method, path, headers)
        for extra in ("/docs", "/redoc", "/openapi.json", "/health", "/", "/api/v1/nope"):
            assert client.get(extra).status_code == 401, extra


def test_production_refuses_everything_when_the_token_is_missing(api, monkeypatch):
    # Fail closed: the production compose file sets API_REQUIRE_TOKEN, so an API started
    # without API_ACCESS_TOKEN (a lost .env line) serves nothing but /health.
    from nfr.api.app import create_app

    monkeypatch.setenv("API_REQUIRE_TOKEN", "1")
    for unset in ("", "   "):
        monkeypatch.setenv("API_ACCESS_TOKEN", unset)
        app = create_app()
        with TestClient(app) as client:
            assert client.get("/api/v1/health").status_code == 200
            for path in app.openapi()["paths"]:
                if path == "/api/v1/health":
                    continue
                url = re.sub(r"\{[^}]+\}", "x", path)
                for headers in ({}, {"x-research-token": ""}, {"x-research-token": "anything"}):
                    response = client.get(url, headers=headers)
                    assert response.status_code == 503, (path, headers)
                    assert response.json() == {"detail": "API access token is not configured"}
            assert client.get("/docs").status_code == 503
            assert client.post("/api/v1/live/control", json={"armed": True}).status_code == 503
    # With the token set, the same flag changes nothing.
    monkeypatch.setenv("API_ACCESS_TOKEN", "s3cret-token")
    with TestClient(create_app()) as client:
        assert client.get("/api/v1/monitoring").status_code == 401
        ok = client.get("/api/v1/monitoring", headers={"x-research-token": "s3cret-token"})
        assert ok.status_code == 200


def test_the_production_api_requires_its_token(api):
    env = compose()["services"]["api"]["environment"]
    assert env.get("API_REQUIRE_TOKEN") == "1"
    assert "API_ACCESS_TOKEN" not in env  # the value comes only from the server's .env
    # Published on loopback only: nginx is the one public way in.
    assert compose()["services"]["api"]["ports"] == ["127.0.0.1:8000:8000"]


def test_the_only_api_write_route_is_the_arm_switch(api):
    from nfr.api.app import create_app

    paths = create_app().openapi()["paths"]
    writes = sorted(
        (path, method.upper())
        for path, methods in paths.items()
        for method in methods
        if method.upper() not in {"GET", "HEAD", "OPTIONS"}
    )
    assert writes == [("/api/v1/live/control", "POST")]
    assert len(paths) > 15  # the walk saw the whole API, not an empty schema


def test_real_money_is_off_on_a_fresh_store_and_the_switch_is_closed(api):
    from nfr.api.app import create_app
    from nfr.live import control
    from nfr.persistence import db

    with db.session_scope() as session:
        assert control.read_control(session).armed is False
    with TestClient(create_app()) as client:
        # No LIVE_CONTROL_TOKEN on the server: the switch cannot be flipped at all.
        response = client.post("/api/v1/live/control", json={"armed": True})
        assert response.status_code == 503
        assert client.get("/api/v1/live/status").json()["mode"] == "paper"
