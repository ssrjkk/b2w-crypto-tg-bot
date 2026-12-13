"""Regression checks for malformed IDs and dependency metadata drift."""

import asyncio
import hmac
import json
import sqlite3
import tomllib
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient

from app.pilot import bot, worker
from app.pilot.backup import copy_database
from app.pilot.ledger import MissingOperation
from app.pilot.server import Config, PilotBodyLimit, config_from_env, create_app, telegram_user
from app.pilot.store import MissingAlert, Store, bounded_decimal, number_text


@pytest.mark.parametrize("item_id", [0, -1, 2**63, 10**100])
def test_invalid_alert_id(tmp_path, item_id):
    store = Store(tmp_path / "pilot.sqlite3")
    alert = store.create_alert(101, "BTC", "above", Decimal("100"), 1800000000)

    with pytest.raises(MissingAlert):
        store.change_alert(101, item_id, "pause", 1800000000)
    with pytest.raises(MissingAlert):
        store.edit_alert(101, item_id, "ETH", "below", Decimal("50"), 1800000000)
    with pytest.raises(MissingAlert):
        store.delete_alert(101, item_id)
    with pytest.raises(MissingAlert):
        store.alert_events(101, item_id)

    assert store.alerts(101) == [alert]


def test_dependency_metadata_matches_ci():
    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]

    def requirements(name):
        return {
            line.strip()
            for line in (root / name).read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith(("#", "-r "))
        }

    assert set(project["dependencies"]) == requirements("requirements.txt")
    assert set(project["optional-dependencies"]["dev"]) == requirements("requirements-dev.txt")


def test_mini_app_asset_and_security_headers(tmp_path):
    config = Config(False, str(tmp_path / "disabled.db"), "", "", frozenset())
    with TestClient(create_app(config)) as client:
        page = client.get("/mini-app/")
        assert page.status_code == 200
        policy = page.headers["content-security-policy"]
        assert "script-src 'self' https://telegram.org;" in policy
        assert "frame-ancestors 'self' https://web.telegram.org" in policy
        assert 'src="/mini-app/assets/b2w-pilot.js"' in page.text
        assert "<script>" not in page.text
        asset = client.get("/mini-app/assets/b2w-pilot.js")
        assert asset.status_code == 200
        assert "javascript" in asset.headers["content-type"]
        assert asset.headers["x-content-type-options"] == "nosniff"
        assert client.get("/mini-app/assets/unknown.js").status_code == 404
        response = client.get("/api/pilot/market")
        assert response.status_code == 503
        assert response.headers["cache-control"] == "no-store"


def test_session_limit_preserves_other_accounts_and_newest_sessions(tmp_path):
    store = Store(tmp_path / "pilot.sqlite3")
    now = 1800000000
    store.start_session("other", 202, now + 1800, now)
    for index in range(12):
        store.start_session(f"token-{index}", 101, now + 1800, now)
    assert store.session_user("other", now) == 202
    for index in range(12):
        assert store.session_user(f"token-{index}", now) == (101 if index >= 4 else None)
    assert store.session_user("token-11", now + 1800) is None


def test_clock_rollback_drops_future_delivery(tmp_path):
    store = Store(tmp_path / "pilot.sqlite3")
    now = 1800000000
    store.ingest_quote("BTC", Decimal("90"), now, now)
    alert = store.create_alert(101, "BTC", "above", Decimal("100"), now)
    assert store.ingest_quote("BTC", Decimal("110"), now + 10, now + 10) == 1
    assert store.claim_delivery(now, frozenset({101})) is None
    assert store.alert_events(101, alert["id"])[0]["status"] == "failed"


def test_signed_deeply_nested_user_fails_closed():
    token = "999999:offline-regression-fixture"
    now = 1800000000
    fields = {"auth_date": str(now), "user": "[" * 1500 + "0" + "]" * 1500}
    payload = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    signing_key = hmac.digest(b"WebAppData", token.encode(), "sha256")
    fields["hash"] = hmac.digest(signing_key, payload.encode(), "sha256").hex()
    assert telegram_user(urlencode(fields), token, now) is None


def test_market_health_requires_session_and_does_not_leak_queue(tmp_path):
    token = "999999:offline-regression-fixture"
    now = 1800000000
    db = str(tmp_path / "pilot.sqlite3")
    config = Config(True, db, token, "offline-regression-secret-not-for-live-use", frozenset({101}))
    fields = {"auth_date": str(now), "user": json.dumps({"id": 101})}
    payload = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    key = hmac.digest(b"WebAppData", token.encode(), "sha256")
    fields["hash"] = hmac.digest(key, payload.encode(), "sha256").hex()

    with TestClient(create_app(config, clock=lambda: now)) as client:
        assert client.get("/api/pilot/status").status_code == 401
        login = client.post("/api/pilot/session", json={"init_data": urlencode(fields)})
        assert login.status_code == 200
        headers = {"Authorization": "Bearer " + login.json()["access_token"]}
        response = client.get("/api/pilot/status", headers=headers)
        assert response.json() == {
            "worker_state": "not_started",
            "last_cycle_at": None,
            "fresh_assets": 0,
            "total_assets": 2,
        }
        store = Store(db)
        store.worker_started(now, False)
        store.worker_cycle_finished(now, 1)
        store.ingest_quote("BTC", Decimal("100"), now, now)
        response = client.get("/api/pilot/status", headers=headers)
        assert response.json() == {
            "worker_state": "running",
            "last_cycle_at": "2027-01-15T08:00:00+00:00",
            "fresh_assets": 1,
            "total_assets": 2,
        }
        assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("raw", ["0E+999999999", "-0E+999999999", "0.00000000"])
def test_zero_amount_is_canonical_before_serialization(raw):
    assert number_text(bounded_decimal(raw, zero=True)) == "0"
    with pytest.raises(ValueError):
        bounded_decimal(raw)


@pytest.mark.parametrize("item_id", [0, -1, 2**63, 10**100])
def test_invalid_journal_operation_id(tmp_path, item_id):
    store = Store(tmp_path / "pilot.sqlite3")
    with pytest.raises(MissingOperation):
        store.void_operation(101, item_id)


def test_logout_revokes_only_current_session(tmp_path):
    token = "999999:offline-regression-fixture"
    now = 1800000000
    db = str(tmp_path / "pilot.sqlite3")
    config = Config(True, db, token, "offline-regression-secret-not-for-live-use", frozenset({101}))
    fields = {"auth_date": str(now), "user": json.dumps({"id": 101})}
    payload = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    key = hmac.digest(b"WebAppData", token.encode(), "sha256")
    fields["hash"] = hmac.digest(key, payload.encode(), "sha256").hex()

    with TestClient(create_app(config, clock=lambda: now)) as client:
        assert client.delete("/api/pilot/session").status_code == 401
        first = client.post("/api/pilot/session", json={"init_data": urlencode(fields)})
        second = client.post("/api/pilot/session", json={"init_data": urlencode(fields)})
        assert first.status_code == second.status_code == 200
        a = {"Authorization": "Bearer " + first.json()["access_token"]}
        b = {"Authorization": "Bearer " + second.json()["access_token"]}
        response = client.delete("/api/pilot/session", headers=a)
        assert response.json() == {"revoked": True}
        assert response.headers["cache-control"] == "no-store"
        assert client.get("/api/pilot/status", headers=a).status_code == 401
        assert client.delete("/api/pilot/session", headers=a).status_code == 401
        assert client.get("/api/pilot/status", headers=b).status_code == 200


def test_pilot_body_limit_rejects_large_and_chunked_requests(tmp_path):
    config = Config(False, str(tmp_path / "disabled.db"), "", "", frozenset())
    with TestClient(create_app(config)) as client:
        oversized = client.post("/api/pilot/session", content=b"x" * 32769)
        assert oversized.status_code == 413
        assert oversized.json() == {"detail": "Request body too large"}
        assert oversized.headers["cache-control"] == "no-store"

        def chunks():
            yield b"x" * 16384
            yield b"x" * 16384
            yield b"x"

        streamed = client.post("/api/pilot/session", content=chunks())
        assert streamed.status_code == 413
        assert client.get("/health/live").status_code == 200
        assert client.post("/api/pilot/session", json={"init_data": "invalid"}).status_code == 503


def test_body_limit_stops_receiving_chunks_at_boundary():
    async def downstream(scope, receive, send):
        pytest.fail("Oversized payload reached API")

    async def exercise():
        incoming = iter(
            [
                {"type": "http.request", "body": b"x" * 16384, "more_body": True},
                {"type": "http.request", "body": b"x" * 16384, "more_body": True},
                {"type": "http.request", "body": b"x", "more_body": True},
            ]
        )
        outgoing = []

        async def receive():
            return next(incoming)

        async def send(message):
            outgoing.append(message)

        await PilotBodyLimit(downstream)(
            {"type": "http", "path": "/api/pilot/session"}, receive, send
        )
        assert outgoing[0]["status"] == 413
        assert outgoing[-1]["type"] == "http.response.body"

    asyncio.run(exercise())


@pytest.fixture
def pilot_env(monkeypatch, tmp_path):
    env = {
        "B2W_PILOT_ENABLED": " true ",
        "B2W_PILOT_DELIVERY_ENABLED": "1",
        "B2W_PILOT_DB": str(tmp_path / "pilot.sqlite3"),
        "B2W_PILOT_BOT_TOKEN": " 999999:offline-fixture ",
        "B2W_PILOT_SESSION_SECRET": "offline-session-secret-not-for-live-use",
        "B2W_PILOT_TELEGRAM_IDS": "101, 202, 101",
        "B2W_PILOT_MINI_APP_URL": "https://example.test/mini-app/",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return env


def test_pilot_processes_agree_on_valid_configuration(pilot_env):
    api = config_from_env()
    sender = worker.read_config(pilot_env)
    commands = bot.read_settings(pilot_env)
    assert api.ready()
    assert api.database == sender.db_path
    assert api.allowlist == sender.allowed_chat_ids == commands.allowlist == frozenset({101, 202})
    assert api.bot_token == sender.token == commands.token == "999999:offline-fixture"


@pytest.mark.parametrize("raw", ["101,,202", "101,", "+101", "1_01", "١٠١", ",".join(["101"] * 51)])
def test_all_processes_reject_malformed_allowlist(pilot_env, monkeypatch, raw):
    monkeypatch.setenv("B2W_PILOT_TELEGRAM_IDS", raw)
    env = dict(pilot_env, B2W_PILOT_TELEGRAM_IDS=raw)
    assert not config_from_env().ready()
    with pytest.raises(ValueError, match="TELEGRAM_IDS"):
        worker.read_config(env)
    with pytest.raises(ValueError, match="TELEGRAM_IDS"):
        bot.read_settings(env)


def test_invalid_token_and_missing_db_do_not_enable_api(pilot_env, monkeypatch):
    monkeypatch.setenv("B2W_PILOT_BOT_TOKEN", "bad/token")
    assert not config_from_env().ready()
    env = dict(pilot_env, B2W_PILOT_BOT_TOKEN="bad/token")
    with pytest.raises(ValueError, match="BOT_TOKEN"):
        worker.read_config(env)
    with pytest.raises(ValueError, match="BOT_TOKEN"):
        bot.read_settings(env)
    monkeypatch.setenv("B2W_PILOT_BOT_TOKEN", pilot_env["B2W_PILOT_BOT_TOKEN"])
    monkeypatch.delenv("B2W_PILOT_DB")
    assert not config_from_env().ready()


@pytest.mark.parametrize("extra", [{"a": "one\nuser=two"}, {"a\nb": "value"}, {"a=b": "value"}])
def test_signed_launch_rejects_ambiguous_field_boundaries(extra):
    token = "999999:offline-fixture"
    now = 1800000000
    fields = {"auth_date": str(now), "user": json.dumps({"id": 101}), **extra}
    payload = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    signing_key = hmac.digest(b"WebAppData", token.encode(), "sha256")
    fields["hash"] = hmac.digest(signing_key, payload.encode(), "sha256").hex()
    assert telegram_user(urlencode(fields), token, now) is None


def test_clock_rollback_recovers_quotes_without_false_crossing(tmp_path):
    now = 1800000000
    store = Store(tmp_path / "pilot.sqlite3")
    store.ingest_quote("BTC", Decimal("90"), now + 600, now + 600)
    alert = store.create_alert(101, "BTC", "above", Decimal("100"), now + 600)
    assert store.ingest_quote("BTC", Decimal("110"), now, now) == 0
    assert store.market(now)[0]["price"] == "110"
    assert store.price_history("BTC", now + 600) == [{"observed_at": now, "price": "110"}]
    assert store.alert_events(101, alert["id"]) == []
    store.ingest_quote("BTC", Decimal("90"), now + 1, now + 1)
    assert store.ingest_quote("BTC", Decimal("110"), now + 2, now + 2) == 1


def test_restore_waiting_alert_requires_new_baseline(tmp_path):
    now = 1800000000
    source = tmp_path / "source.db"
    restored = tmp_path / "restored.db"
    store = Store(source)
    store.ingest_quote("BTC", Decimal("90"), now, now)
    alert = store.create_alert(101, "BTC", "above", Decimal("100"), now)
    copy_database(source, restored, restore=True)
    recovered = Store(restored)
    assert recovered.ingest_quote("BTC", Decimal("110"), now + 1, now + 1) == 0
    assert recovered.alert_events(101, alert["id"]) == []
    recovered.ingest_quote("BTC", Decimal("90"), now + 2, now + 2)
    assert recovered.ingest_quote("BTC", Decimal("110"), now + 3, now + 3) == 1
    assert store.ingest_quote("BTC", Decimal("110"), now + 1, now + 1) == 1


def test_backup_rejects_orphaned_delivery(tmp_path):
    source = tmp_path / "source.db"
    target = tmp_path / "backup.db"
    Store(source)
    with sqlite3.connect(source) as con:
        con.execute(
            "INSERT INTO deliveries (alert_id,price,observed_at) VALUES (?,?,?)",
            (999, "100", 1800000000),
        )
    with pytest.raises(ValueError, match="foreign key"):
        copy_database(source, target)
    assert not target.exists()


def test_clock_rollback_reaps_future_delivery_claim(tmp_path):
    now = 1800000000
    store = Store(tmp_path / "pilot.sqlite3")
    store.ingest_quote("BTC", Decimal("90"), now + 10, now + 10)
    alert = store.create_alert(101, "BTC", "above", Decimal("100"), now + 10)
    assert store.ingest_quote("BTC", Decimal("110"), now + 11, now + 11) == 1
    assert store.claim_delivery(now + 11, frozenset({101})) is not None
    store.reap_uncertain(now)
    assert store.alert_events(101, alert["id"])[0]["status"] == "unknown"


def test_portfolio_snapshot_preserves_contract_and_owner_scope(tmp_path):
    now = 1800000000
    store = Store(tmp_path / "pilot.sqlite3")
    store.change_position(101, "BTC", Decimal("2"), Decimal("80"), now)
    store.change_position(101, "ETH", Decimal("3"), Decimal("40"), now)
    store.change_position(202, "BTC", Decimal("99"), Decimal("1"), now)
    store.ingest_quote("BTC", Decimal("100"), now, now)

    partial = store.portfolio(101, now)
    assert partial == {
        "items": [
            {
                "symbol": "BTC",
                "quantity": "2",
                "average_cost": "80",
                "price": "100",
                "value": "200",
                "pnl": "40",
                "stale": False,
            },
            {
                "symbol": "ETH",
                "quantity": "3",
                "average_cost": "40",
                "price": None,
                "value": None,
                "pnl": None,
                "stale": True,
            },
        ],
        "total_value": None,
    }
    store.ingest_quote("ETH", Decimal("50"), now, now)
    assert store.portfolio(101, now)["total_value"] == "350"
    assert store.portfolio(202, now)["total_value"] == "9900"
    assert store.portfolio(303, now) == {"items": [], "total_value": None}
    expired = store.portfolio(101, now + 301)
    assert expired["total_value"] is None
    assert all(row["stale"] and row["value"] is None for row in expired["items"])


def test_session_clock_observation_survives_restart_and_revokes_expired_token(tmp_path):
    path = tmp_path / "pilot.db"
    store = Store(path)
    now = 1800000000
    store.start_session("expired", 101, now + 1800, now)
    store.start_session("other", 202, now + 1801, now + 1)
    assert store.session_user("expired", now + 1799) == 101
    assert store.session_user("expired", now + 1800) is None
    assert Store(path).session_user("expired", now + 1799) is None
    assert Store(path).session_user("other", now + 1800) == 202
    assert Store(path).session_user("other", now + 1700) is None
    store.start_session("new", 101, now + 3500, now + 1700)
    assert Store(path).session_user("new", now + 1700) == 101


def test_journal_attempt_lookup_and_idempotent_retry_are_owner_scoped(tmp_path):
    store = Store(tmp_path / "pilot.db")
    request_id = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    fields = ("2027-01-15", "BTC", "buy", "2", "100", "0")
    assert store.operation_attempt(101, request_id) is None
    first = store.add_operation(101, request_id, fields)
    assert store.operation_attempt(101, request_id) == first
    assert store.operation_attempt(202, request_id) is None
    assert store.add_operation(101, request_id, fields) == first
    second = store.add_operation(101, "bbbbbbbb-bbbb-4ccc-8ddd-eeeeeeeeeeee", fields)
    assert first != second
    store.void_operation(101, first)
    assert store.operation_attempt(101, request_id) == first


def test_slow_upload_is_rejected_before_dispatch(monkeypatch):
    from app.pilot import server

    monkeypatch.setattr(server, "_MAX_BODY_SECONDS", 0.01)

    async def downstream(scope, receive, send):
        pytest.fail("Slow request reached API")

    async def exercise():
        outgoing = []

        async def receive():
            await asyncio.sleep(1)
            return {"type": "http.request", "body": b"x", "more_body": True}

        async def send(message):
            outgoing.append(message)

        await PilotBodyLimit(downstream)(
            {"type": "http", "path": "/api/pilot/session"}, receive, send
        )
        assert outgoing[0]["status"] == 408

    asyncio.run(exercise())
