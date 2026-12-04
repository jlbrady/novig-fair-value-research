"""API tests: live status, orders, and the token-protected arm switch."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from nfr.live import control
from nfr.persistence import db

TOKEN = "t" * 40


@pytest.fixture
def api(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'api.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("API_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("LIVE_CONTROL_TOKEN", TOKEN)
    db.init_db(url)
    from nfr.api.app import create_app

    with TestClient(create_app()) as client:
        client.url = url
        yield client


def ready_executor(url, *, switch=True, key=True, age_seconds=2):
    with db.session_scope(url) as session:
        control.write_heartbeat(
            session,
            {"status": "disarmed", "server_switch": switch, "trade_key_loaded": key},
            now=datetime.now(UTC) - timedelta(seconds=age_seconds),
        )


def post(api, armed, token=TOKEN, **body):
    headers = {"x-live-control-token": token} if token is not None else {}
    return api.post("/api/v1/live/control", json={"armed": armed, **body}, headers=headers)


@pytest.mark.production_stake
def test_status_defaults_to_paper_with_real_money_off(api):
    body = api.get("/api/v1/live/status").json()
    assert body["mode"] == "paper"
    assert body["control"]["armed"] is False
    assert body["execution_mode"] == "gated-live"
    assert body["trading_active"] is False
    assert body["can_arm"] is False and "never reported" in body["can_arm_reason"]
    assert body["limits"]["stake_per_order"] == "10.00"
    assert body["limits"]["max_daily_loss"] == "100.00"
    assert body["limits"]["max_open_positions"] == 50
    assert body["today"]["loss_remaining"] == "100.00"
    assert body["exposure"]["open_positions"] == 0
    gates = {gate["id"]: gate["ok"] for gate in body["gates"]}
    assert gates == {
        "build": True,
        "control_token": True,
        "executor": False,
        "server_switch": False,
        "trade_key": False,
        "armed": False,
    }


def test_control_needs_the_configured_token(api, monkeypatch):
    ready_executor(api.url)
    assert post(api, True, token=None).status_code == 401
    assert post(api, True, token="wrong").status_code == 401
    assert post(api, True, token=TOKEN[:-1]).status_code == 401
    monkeypatch.setenv("LIVE_CONTROL_TOKEN", "short")
    assert post(api, True, token="short").status_code == 503
    monkeypatch.delenv("LIVE_CONTROL_TOKEN")
    response = post(api, False, token="")
    assert response.status_code == 503 and "not configured" in response.json()["detail"]
    with db.session_scope(api.url) as session:
        assert control.read_control(session).armed is False
        assert control.recent_events(session) == []


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"switch": False}, "LIVE_EXECUTION_ENABLED"),
        ({"key": False}, "trade key"),
        ({"age_seconds": 300}, "last reported"),
    ],
)
def test_arming_needs_a_ready_executor(api, kwargs, reason):
    ready_executor(api.url, **kwargs)
    response = post(api, True)
    assert response.status_code == 409 and reason in response.json()["detail"]
    with db.session_scope(api.url) as session:
        assert control.read_control(session).armed is False


def test_arm_and_disarm_round_trip(api):
    ready_executor(api.url)
    armed = post(api, True, actor="website", note="first live trial")
    assert armed.status_code == 200
    body = armed.json()
    assert body["mode"] == "live" and body["control"]["armed"] is True
    assert body["control"]["armed_by"] == "website"
    assert body["trading_active"] is True
    assert body["events"][0]["action"] == "arm"
    assert api.get("/api/v1/live/status").json()["mode"] == "live"

    off = post(api, False)
    assert off.status_code == 200 and off.json()["mode"] == "paper"
    assert [e["action"] for e in off.json()["events"]] == ["disarm", "arm"]


def test_disarm_works_with_no_executor_at_all(api):
    response = post(api, False, note="panic")
    assert response.status_code == 200
    assert response.json()["control"]["reason"] == "panic"


def test_the_control_route_is_post_only(api):
    assert api.get("/api/v1/live/control").status_code == 405
    assert api.put("/api/v1/live/control", json={"armed": True}).status_code == 405


def test_bad_bodies_are_refused(api):
    headers = {"x-live-control-token": TOKEN}
    assert api.post("/api/v1/live/control", json={}, headers=headers).status_code == 422
    assert (
        api.post("/api/v1/live/control", json={"armed": "yes"}, headers=headers).status_code == 422
    )
    long_actor = {"armed": False, "actor": "x" * 65}
    assert api.post("/api/v1/live/control", json=long_actor, headers=headers).status_code == 422


def test_the_research_token_gate_also_covers_live_routes(api, monkeypatch):
    monkeypatch.setenv("API_ACCESS_TOKEN", "research-token")
    from nfr.api.app import create_app

    with TestClient(create_app()) as gated:
        assert gated.get("/api/v1/live/status").status_code == 401
        assert (
            gated.post(
                "/api/v1/live/control",
                json={"armed": False},
                headers={"x-live-control-token": TOKEN},
            ).status_code
            == 401
        )
        ok = gated.post(
            "/api/v1/live/control",
            json={"armed": False},
            headers={"x-live-control-token": TOKEN, "x-research-token": "research-token"},
        )
        assert ok.status_code == 200


def test_orders_listing(api):
    body = api.get("/api/v1/live/orders").json()
    assert body == {"items": [], "limit": 100, "offset": 0}
    assert api.get("/api/v1/live/orders?limit=0").status_code == 422


def test_system_health_reports_real_money_state(api):
    def execution():
        checks = api.get("/api/v1/system/health").json()["checks"]
        return next(c for c in checks if c["id"] == "execution_mode")

    off = execution()
    assert off["status"] == "ok" and "Real money OFF" in off["summary"]
    ready_executor(api.url)
    post(api, True)
    on = execution()
    assert on["status"] == "ok" and "Real money ON" in on["summary"]
    checks = api.get("/api/v1/system/health").json()["checks"]
    assert any(c["id"] == "live_executor" for c in checks)


def test_status_reports_each_venue_kalshi_only_by_default(api):
    ready_executor(api.url)
    body = api.get("/api/v1/live/status").json()
    multi = body["multi_venue"]
    assert multi["active"] is False and multi["mirror_strategy"] == "ssd-paper-ev"
    assert multi["venues"]["kalshi"]["trading"] is True
    for venue in ("novig", "prophetx"):
        assert multi["venues"][venue]["trading"] is False
        assert "LIVE_MIRROR_STRATEGY" in multi["venues"][venue]["problem"]
    assert set(body["totals"]["by_venue"]) == {"kalshi", "novig", "prophetx"}


def test_status_passes_the_engines_venue_report_through(api):
    venues = {
        "kalshi": {"in_live_venues": True, "client_ready": True, "trading": True, "problem": None},
        "novig": {
            "in_live_venues": True,
            "client_ready": True,
            "trading": False,
            "problem": "paused until ...: open the Novig app",
        },
        "prophetx": {
            "in_live_venues": False,
            "client_ready": True,
            "trading": False,
            "problem": None,
        },
    }
    with db.session_scope(api.url) as session:
        control.write_heartbeat(
            session,
            {
                "status": "armed",
                "server_switch": True,
                "trade_key_loaded": True,
                "mirror_strategy": "ssd-paper-ev-best",
                "multi_venue": {
                    "version": "live-best-0.2.0",
                    "venues": venues,
                    "counters": {"orders_filled": 3},
                    "last_error": None,
                },
            },
        )
    multi = api.get("/api/v1/live/status").json()["multi_venue"]
    assert multi["active"] is True and multi["mirror_strategy"] == "ssd-paper-ev-best"
    assert multi["counters"] == {"orders_filled": 3}
    got = multi["venues"]
    # Default books: Kalshi only.
    assert {v: got[v]["switched_on"] for v in got} == {
        "kalshi": True,
        "novig": False,
        "prophetx": False,
    }
    assert got["kalshi"]["trading"] is True and got["kalshi"]["can_switch_on"] is True
    assert got["novig"]["can_switch_on"] is True and "open the Novig app" in got["novig"]["problem"]
    assert got["prophetx"]["can_switch_on"] is False
    assert "LIVE_VENUES" in got["prophetx"]["problem"]
    # Switching Novig on: allowed and ready, but paused, so not trading yet.
    post_book(api, "novig", True)
    got = api.get("/api/v1/live/status").json()["multi_venue"]["venues"]
    assert got["novig"]["switched_on"] is True and got["novig"]["trading"] is False


def post_book(api, book, on, token=TOKEN):
    headers = {"x-live-control-token": token} if token is not None else {}
    return api.post("/api/v1/live/control", json={"book": book, "on": on}, headers=headers)


def test_book_switches_need_the_token_and_are_audited(api):
    assert post_book(api, "novig", True, token=None).status_code == 401
    assert post_book(api, "novig", True, token="x" * 40).status_code == 401
    body = post_book(api, "novig", True).json()
    assert body["multi_venue"]["venues"]["novig"]["switched_on"] is True
    assert body["control"]["armed"] is False  # a book switch never arms
    body = post_book(api, "kalshi", False).json()
    assert body["multi_venue"]["venues"]["kalshi"]["switched_on"] is False
    actions = [(e["action"], e["note"]) for e in body["events"][:2]]
    assert actions == [("book_off", "kalshi"), ("book_on", "novig")]


@pytest.mark.parametrize(
    "payload",
    [
        {"book": "novig"},
        {"on": True},
        {"book": "novig", "on": "yes"},
        {"book": "novig", "on": 1},
        {"book": "draftkings", "on": True},
        {"armed": False, "book": "novig", "on": False},
        {},
    ],
)
def test_bad_book_switch_bodies_are_refused(api, payload):
    response = api.post(
        "/api/v1/live/control", json=payload, headers={"x-live-control-token": TOKEN}
    )
    assert response.status_code == 422


async def test_orders_being_confirmed_count_as_open_on_the_live_page(api):
    from nfr.live.venue import VenueError
    from tests.live.conftest import arm
    from tests.live.test_multi_venue import FakeNovig, engine, run, seed_best

    arm(api.url)
    seed_best(api.url)
    novig = FakeNovig()
    novig.states = [VenueError("GET order: HTTP 500", status=500)]
    await run(engine(api.url, novig=novig), api.url)
    body = api.get("/api/v1/live/status").json()
    [position] = body["positions"]
    assert position["status"] == "acknowledged" and position["venue"] == "novig"
    assert body["exposure"]["open_positions"] == 1


def test_kalshi_is_reported_as_not_allowed_when_live_venues_excludes_it(api):
    with db.session_scope(api.url) as session:
        control.write_heartbeat(
            session,
            {
                "status": "disarmed",
                "server_switch": True,
                "trade_key_loaded": True,
                "live_venues": [],
            },
        )
    kalshi = api.get("/api/v1/live/status").json()["multi_venue"]["venues"]["kalshi"]
    assert kalshi["in_live_venues"] is False and kalshi["trading"] is False
    assert "LIVE_VENUES" in kalshi["problem"]


def _live_order(url, trade_id, *, status="filled", filled="2", ev="0.0100", venue="prophetx"):
    from decimal import Decimal

    from nfr.persistence.models import DemoTradeRow, LiveOrderRow

    with db.session_scope(url) as session:
        trade = session.get(DemoTradeRow, trade_id)
        session.add(
            LiveOrderRow(
                live_order_id=f"lo_{trade_id}",
                client_order_id=f"c_{trade_id}",
                demo_trade_id=trade_id,
                strategy_id=trade.strategy_id,
                strategy_version="1.1.0",
                venue_ticker="1704800355:219:ML",
                event_id=trade.event_id,
                market_id=trade.market_id,
                selection=trade.selection,
                contract_side="outcome",
                book_side="ask",
                order_price=Decimal("0.5"),
                contract_price=Decimal("0.5"),
                requested_count=Decimal(filled),
                max_cost=Decimal(1),
                expected_profit_per_contract=Decimal(ev),
                scheduled_start=datetime.now(UTC) + timedelta(hours=3),
                signal_opened_at=datetime.now(UTC),
                signal_age_seconds=Decimal(1),
                status=status,
                submitted_at=datetime.now(UTC),
                filled_count=Decimal(filled if status == "filled" else 0),
                fill_cost=Decimal(1 if status == "filled" else 0),
                fees=Decimal(0),
                error="price moved on every qualifying venue; not chased"
                if status == "skipped"
                else None,
                position_status="open" if status == "filled" else "none",
                venue=None if status == "skipped" else venue,
            )
        )


def test_positions_name_the_bet_and_carry_expected_pnl(api):
    from tests.live.conftest import seed_signal

    now = datetime.now(UTC)
    held = seed_signal(api.url, created_at=now - timedelta(minutes=10), selection="AWAY")
    _live_order(api.url, held, filled="2", ev="0.0125")
    body = api.get("/api/v1/live/status").json()
    [position] = body["positions"]
    assert position["ticker"] == "1704800355:219:ML"  # the venue id stays available
    assert position["bet_label"].endswith("moneyline") and position["bet_label"].startswith("Away")
    assert position["event_name"] and position["league"] == "NBA"
    assert position["market_type"] == "MONEY"
    assert position["expected_pnl"] == "0.0250"
    assert body["exposure"]["open_expected_pnl"] == "0.02"  # to the cent (half-even)
    assert api.get("/api/v1/live/orders").json()["items"][0]["bet_label"] == position["bet_label"]


def test_paper_parity_explains_every_signal(api):
    from tests.live.conftest import seed_signal

    now = datetime.now(UTC)
    best = "ssd-paper-ev-best"
    before = seed_signal(api.url, created_at=now - timedelta(hours=3), strategy_id=best)
    with db.session_scope(api.url) as session:
        control.arm(session, actor="website", now=now - timedelta(hours=2))
        control.write_heartbeat(session, {"mirror_strategy": best}, now=now)
    sent = seed_signal(api.url, created_at=now - timedelta(minutes=50), strategy_id=best)
    _live_order(api.url, sent)
    skipped = seed_signal(api.url, created_at=now - timedelta(minutes=40), strategy_id=best)
    _live_order(api.url, skipped, status="skipped")
    missed = seed_signal(api.url, created_at=now - timedelta(minutes=30), strategy_id=best)
    seed_signal(api.url, created_at=now - timedelta(minutes=20))  # the Kalshi control: not mirrored
    parity = api.get("/api/v1/live/status").json()["paper_parity"]
    assert parity["strategy_id"] == best
    assert parity["counts"] == {"signals": 4, "ordered": 1, "skipped": 1, "not_considered": 2}
    by_id = {item["demo_trade_id"]: item for item in parity["items"]}
    assert "real money was off" in by_id[before]["reason"]
    assert by_id[sent]["outcome"] == "ordered" and by_id[sent]["live_venue"] == "prophetx"
    assert "price moved" in by_id[skipped]["reason"]
    assert "not picked up" in by_id[missed]["reason"]


def test_status_shows_each_books_balance_with_its_age(api):
    now = datetime.now(UTC)
    books = {
        "kalshi": {
            "total": "41.20",
            "shards": {"0": "40.00", "1": "1.20"},
            "read_at": (now - timedelta(seconds=30)).isoformat(),
            "error": None,
        },
        "prophetx": {"total": "12.35", "read_at": (now - timedelta(minutes=10)).isoformat()},
        "novig": {"wallet": None, "subaccount": None, "read_at": None, "error": "no key"},
    }
    with db.session_scope(api.url) as session:
        control.write_heartbeat(session, {"status": "disarmed", "book_balances": books}, now=now)
    balances = api.get("/api/v1/live/status").json()["balances"]
    assert balances["kalshi"]["shards"] == {"0": "40.00", "1": "1.20"}
    assert balances["kalshi"]["stale"] is False and 25 <= balances["kalshi"]["age_seconds"] <= 40
    assert balances["prophetx"]["stale"] is True  # 10 minutes old
    assert balances["novig"]["error"] == "no key" and balances["novig"]["stale"] is True


def test_status_balances_before_the_executor_reports_them(api):
    balances = api.get("/api/v1/live/status").json()["balances"]
    assert set(balances) == {"kalshi", "novig", "prophetx"}
    assert all(b["stale"] and b["error"] for b in balances.values())
