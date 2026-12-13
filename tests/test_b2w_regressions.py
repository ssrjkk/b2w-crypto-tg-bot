"""Regression checks for malformed IDs and dependency metadata drift."""

import asyncio
import hmac
import json
import tomllib
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient

from app.pilot.ledger import MissingOperation
from app.pilot.server import Config, PilotBodyLimit, create_app, telegram_user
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
