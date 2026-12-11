"""Offline acceptance tests for the private B2W monitoring pilot."""

import hashlib
import hmac
import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from urllib.parse import urlencode

import httpx
from fastapi.testclient import TestClient

from app.pilot.server import Config, create_app
from app.pilot.store import Store
from app.pilot.worker import Config as WorkerConfig
from app.pilot.worker import run_cycle

IDS = frozenset({101, 202})
TOKEN = "12345:offline-fixture-token"
SECRET = "not-a-real-secret-for-pilot-testing-only"


def launch_fixture(uid, now, start_param=None):
    data = {"auth_date": str(now), "user": json.dumps({"id": uid})}
    if start_param:
        data["start_param"] = start_param
    serialized = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    key = hmac.digest(b"WebAppData", TOKEN.encode(), "sha256")
    data["hash"] = hmac.new(key, serialized.encode(), hashlib.sha256).hexdigest()
    return urlencode(data)


def login(client, uid, now):
    r = client.post("/api/pilot/session", json={"init_data": launch_fixture(uid, now)})
    assert r.status_code == 200, r.text
    assert r.headers["Cache-Control"] == "no-store"
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def test_disabled_pilot_has_no_private_routes_enabled(tmp_path):
    db = tmp_path / "disabled.db"
    with TestClient(create_app(Config(False, str(db), TOKEN, SECRET, IDS))) as client:
        assert client.get("/health/live").status_code == 200
        assert client.get("/health/ready").status_code == 503
        assert client.get("/api/pilot/market").status_code == 503
        assert client.get("/api/trading/history/1").status_code == 404
        assert client.get("/mini-app/").status_code == 200
    assert not db.exists()


def test_signed_session_freshness_scope_and_expiry(tmp_path):
    now = [1_800_000_000]
    cfg = Config(True, str(tmp_path / "pilot.db"), TOKEN, SECRET, IDS)
    with TestClient(create_app(cfg, lambda: now[0])) as client:
        assert client.get("/api/pilot/market").status_code == 401
        assert client.post("/api/pilot/session", json={"init_data": "unknown"}).status_code == 401
        assert (
            client.post(
                "/api/pilot/session", json={"init_data": launch_fixture(101, now[0] - 301)}
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/api/pilot/session", json={"init_data": launch_fixture(303, now[0])}
            ).status_code
            == 403
        )
        auth = login(client, 101, now[0])
        assert client.get("/api/pilot/market", headers=auth).status_code == 200
        now[0] += 1800
        assert client.get("/api/pilot/market", headers=auth).status_code == 401


def test_alert_crossing_delivery_and_restart_offline(tmp_path):
    now = [1_800_000_000]
    db = tmp_path / "pilot.db"
    cfg = Config(True, str(db), TOKEN, SECRET, IDS)
    calls = []

    def transport(request):
        if request.url.host == "api.coingecko.com":
            assert request.headers.get("x-cg-demo-api-key") == "offline-key"
            usd = 101 if now[0] == start + 60 else 99
            return httpx.Response(200, json={"bitcoin": {"usd": usd, "last_updated_at": now[0]}})
        assert request.url.host == "api.telegram.org"
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    start = now[0]
    with (
        TestClient(create_app(cfg, lambda: now[0])) as client,
        httpx.Client(transport=httpx.MockTransport(transport)) as http,
    ):
        owner = login(client, 101, start)
        neighbor = login(client, 202, start)
        created = client.post(
            "/api/pilot/alerts",
            headers=owner,
            json={"symbol": "BTC", "direction": "above", "threshold": "100"},
        )
        assert created.status_code == 201, created.text
        item = created.json()["id"]
        assert client.get("/api/pilot/alerts", headers=neighbor).json()["items"] == []
        assert client.get(f"/api/pilot/alerts/{item}/events", headers=neighbor).status_code == 404
        worker = WorkerConfig(str(db), IDS, TOKEN, "offline-key", "FixtureB2WBot")
        run_cycle(Store(db), http, worker, lambda: now[0])
        assert calls == []
        now[0] += 60
        run_cycle(Store(db), http, worker, lambda: now[0])
        run_cycle(Store(db), http, worker, lambda: now[0])
        assert len(calls) == 1
        assert calls[0]["chat_id"] == 101
        link = calls[0]["reply_markup"]["inline_keyboard"][0][0]["url"]
        assert link == f"https://t.me/FixtureB2WBot?startapp=alert_{item}"
        assert "CoinGecko" in calls[0]["text"]
        event = client.get(f"/api/pilot/alerts/{item}/events", headers=owner).json()["items"][0]
        assert event["status"] == "sent"
        assert event["observed_at"].endswith("+00:00")
        assert client.delete(f"/api/pilot/alerts/{item}", headers=neighbor).status_code == 404
        owner_started = client.post(
            "/api/pilot/session", json={"init_data": launch_fixture(101, now[0], f"alert_{item}")}
        ).json()
        assert owner_started["start_alert_id"] == item
        other_started = client.post(
            "/api/pilot/session", json={"init_data": launch_fixture(202, now[0], f"alert_{item}")}
        ).json()
        assert "start_alert_id" not in other_started


def test_paused_stale_quotes_and_uncertain_delivery(tmp_path):
    store = Store(tmp_path / "pilot.db")
    now = 1_800_000_000
    item = store.create_alert(101, "BTC", "below", Decimal("100"), now)["id"]
    assert store.ingest_quote("BTC", Decimal("101"), now, now) == 0
    assert store.change_alert(101, item, "pause", now)["status"] == "paused"
    assert store.ingest_quote("BTC", Decimal("99"), now + 60, now + 60) == 0
    assert store.change_alert(101, item, "resume", now + 60)["status"] == "waiting"
    assert store.ingest_quote("BTC", Decimal("101"), now + 120, now + 120) == 0
    assert store.ingest_quote("BTC", Decimal("99"), now + 130, now + 500) == 0
    assert store.ingest_quote("BTC", Decimal("99"), now + 520, now + 520) == 0
    assert store.ingest_quote("BTC", Decimal("101"), now + 580, now + 580) == 0
    assert store.ingest_quote("BTC", Decimal("100"), now + 640, now + 640) == 1
    assert store.claim_delivery(now + 640, frozenset({202})) is None
    with ThreadPoolExecutor(max_workers=2) as pool:
        accepted = list(
            pool.map(lambda _: Store(store.path).claim_delivery(now + 640, IDS), range(2))
        )
    assert sum(item is not None for item in accepted) == 1
    store.reap_uncertain(now + 940)
    assert store.claim_delivery(now + 941, IDS) is None
    assert store.alert_events(101, item)[0]["status"] == "failed"


def test_watchlist_portfolio_values_and_stale_state(tmp_path):
    now = [1_800_000_000]
    db = tmp_path / "pilot.db"
    cfg = Config(True, str(db), TOKEN, SECRET, IDS)
    with TestClient(create_app(cfg, lambda: now[0])) as client:
        auth = login(client, 101, now[0])
        other = login(client, 202, now[0])
        assert client.put("/api/pilot/watchlist/ETH", headers=auth).json() == {"symbols": ["ETH"]}
        assert client.get("/api/pilot/watchlist", headers=other).json() == {"symbols": []}
        assert client.delete("/api/pilot/watchlist/ETH", headers=auth).json() == {"symbols": []}
        body = {"quantity": "1.2", "average_cost": "1.05"}
        assert (
            client.put("/api/pilot/portfolio/ETH", headers=auth, json=body).json()["total_value"]
            is None
        )
        Store(db).ingest_quote("ETH", Decimal("1.35"), now[0], now[0])
        items = client.get("/api/pilot/portfolio", headers=auth).json()
        assert Decimal(items["items"][0]["pnl"]) == Decimal("0.36")
        assert Decimal(items["total_value"]) == Decimal("1.62")
        assert client.get("/api/pilot/portfolio", headers=other).json()["items"] == []
        now[0] += 301
        assert client.get("/api/pilot/portfolio", headers=auth).json()["total_value"] is None
        assert client.delete("/api/pilot/portfolio/ETH", headers=auth).json()["items"] == []


def test_edit_before_trigger_and_preserve_event_history(tmp_path):
    now = [1_800_000_000]
    db = tmp_path / "edits.db"
    cfg = Config(True, str(db), TOKEN, SECRET, IDS)
    with TestClient(create_app(cfg, lambda: now[0])) as client:
        owner = login(client, 101, now[0])
        other = login(client, 202, now[0])
        original = {"symbol": "BTC", "direction": "above", "threshold": "102"}
        created = client.post("/api/pilot/alerts", headers=owner, json=original).json()
        path = f"/api/pilot/alerts/{created['id']}"
        update = {**original, "threshold": "100"}
        assert client.put(path, headers=other, json=update).status_code == 404
        assert client.put(path, headers=owner, json=update).json()["threshold"] == "100"
        store = Store(db)
        store.ingest_quote("BTC", Decimal("99"), now[0], now[0])
        now[0] += 60
        assert store.ingest_quote("BTC", Decimal("101"), now[0], now[0]) == 1
        assert client.put(path, headers=owner, json=original).status_code == 409
        data = client.get("/api/pilot/alerts", headers=owner).json()["items"][0]
        assert data["has_history"] is True
        stored = store.alert_events(101, created["id"])
        assert len(stored) == 1
        assert (
            client.put(
                "/api/pilot/portfolio/BTC",
                headers=owner,
                json={"quantity": "1", "average_cost": "0"},
            ).status_code
            == 200
        )


def test_portfolio_csv_is_private_and_drops_stale_valuations(tmp_path):
    from csv import reader

    moment = [1_800_000_000]
    db = tmp_path / "export.db"
    cfg = Config(True, str(db), TOKEN, SECRET, IDS)
    path = "/api/pilot/portfolio.csv"
    with TestClient(create_app(cfg, lambda: moment[0])) as client:
        assert client.get(path).status_code == 401
        owner = login(client, 101, moment[0])
        other = login(client, 202, moment[0])
        store = Store(db)
        store.change_position(101, "BTC", Decimal("0.00123456"), Decimal("110"))
        store.change_position(202, "ETH", Decimal("8"), Decimal("1000"))
        store.ingest_quote("BTC", Decimal("100"), moment[0], moment[0])
        exported = client.get(path, headers=owner)
        assert exported.status_code == 200
        assert exported.headers["content-type"].startswith("text/csv")
        assert exported.headers["cache-control"] == "no-store"
        assert exported.headers["content-disposition"] == 'attachment; filename="b2w-portfolio.csv"'
        heading, position = list(reader(exported.text.splitlines()))
        assert heading == ["symbol", "quantity", "average_cost_usd", "value_usd", "pnl_usd"]
        assert position == ["BTC", "0.00123456", "110", "0.12345600", "-0.01234560"]
        assert list(reader(client.get(path, headers=other).text.splitlines())) == [
            heading,
            ["ETH", "8", "1000", "", ""],
        ]
        moment[0] += 301
        assert list(reader(client.get(path, headers=owner).text.splitlines())) == [
            heading,
            ["BTC", "0.00123456", "110", "", ""],
        ]
        assert client.delete("/api/pilot/portfolio/BTC", headers=owner).status_code == 200
        assert list(reader(client.get(path, headers=owner).text.splitlines())) == [heading]


def test_market_history_buckets_retention_and_restart(tmp_path):
    moment = [1_800_000_000]
    db = tmp_path / "market.db"
    cfg = Config(True, str(db), TOKEN, SECRET, IDS)
    first = moment[0]
    with TestClient(create_app(cfg, lambda: moment[0])) as client:
        path = "/api/pilot/market/BTC/history"
        assert client.get(path).status_code == 401
        auth = login(client, 101, first)
        assert client.get(path, headers=auth).json() == {"source": "CoinGecko", "items": []}
        Store(db).ingest_quote("BTC", Decimal("99"), first, first)
        Store(db).ingest_quote("BTC", Decimal("101"), first + 30, first + 30)
        Store(db).ingest_quote("BTC", Decimal("98"), first + 20, first + 31)
        moment[0] += 900
        Store(db).ingest_quote("BTC", Decimal("103"), moment[0], moment[0])
        Store(db).ingest_quote("ETH", Decimal("10"), moment[0], moment[0])
        history = client.get(path, headers=auth).json()
        assert [r["price"] for r in history["items"]] == ["101", "103"]
        assert [r["observed_at"] for r in history["items"]] == sorted(
            r["observed_at"] for r in history["items"]
        )
        assert all(r["observed_at"].endswith("+00:00") for r in history["items"])
        moment[0] = first + 86_431
        auth = login(client, 101, moment[0])
        assert [r["price"] for r in client.get(path, headers=auth).json()["items"]] == ["103"]
