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
        store.change_position(101, "BTC", Decimal("0.00123456"), Decimal("110"), moment[0])
        store.change_position(202, "ETH", Decimal("8"), Decimal("1000"), moment[0])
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


def test_journal_records_changes_once_and_keeps_accounts_separate(tmp_path):
    from csv import DictReader

    stamp = [1_800_000_000]
    db = tmp_path / "journal.db"
    cfg = Config(True, str(db), TOKEN, SECRET, IDS)
    with TestClient(create_app(cfg, lambda: stamp[0])) as client:
        url = "/api/pilot/portfolio/history"
        csv_url = url + ".csv"
        for path in (url, csv_url):
            assert client.get(path).status_code == 401
        owner = login(client, 101, stamp[0])
        other = login(client, 202, stamp[0])
        btc = "/api/pilot/portfolio/BTC"
        assert client.delete(btc, headers=owner).status_code == 200
        for position in (("1", "40"), ("1.00", "40.00"), ("2", "48")):
            assert (
                client.put(
                    btc, headers=owner, json={"quantity": position[0], "average_cost": position[1]}
                ).status_code
                == 200
            )
        stamp[0] += 1
        assert client.delete(btc, headers=owner).status_code == 200
        assert client.delete(btc, headers=owner).status_code == 200
        rows = client.get(url, headers=owner).json()["items"]
        assert [row["action"] for row in rows] == ["removed", "updated", "added"]
        assert [(r["prior_quantity"], r["quantity"]) for r in rows] == [
            ("2", None),
            ("1", "2"),
            (None, "1"),
        ]
        assert rows[1]["prior_average_cost"] == "40"
        assert rows[1]["average_cost"] == "48"
        assert rows[0]["changed_at"].endswith("+00:00")
        assert client.get(url, headers=other).json() == {"items": []}
        assert list(DictReader(client.get(csv_url, headers=other).text.splitlines())) == []
        exported = client.get(csv_url, headers=owner)
        assert exported.headers["cache-control"] == "no-store"
        assert (
            exported.headers["content-disposition"]
            == 'attachment; filename="b2w-portfolio-history.csv"'
        )
        entries = list(DictReader(exported.text.splitlines()))
        assert [r["action"] for r in entries] == ["removed", "updated", "added"]
        assert entries[0]["quantity"] == ""
        assert entries[1]["prior_average_cost_usd"] == "40"


def test_journal_retention_does_not_touch_other_account_or_backfill(tmp_path, monkeypatch):
    import app.pilot.store as pilot_store

    monkeypatch.setattr(pilot_store, "POSITION_HISTORY_LIMIT", 2)
    db = tmp_path / "retained.db"
    store = Store(db)
    stamp = 1_800_000_000
    with store._connection(True) as con:
        con.execute("INSERT INTO positions VALUES (101, 'BTC', '1', '40')")
    assert store.position_history(101) == []
    store.change_position(202, "ETH", Decimal("1"), Decimal(40), stamp)
    for step in range(2, 6):
        store.change_position(101, "BTC", Decimal(step), Decimal(40), stamp + step)
    restarted = Store(db)
    assert [r["quantity"] for r in restarted.position_history(101)] == ["5", "4"]
    assert restarted.position_history(202)[0]["symbol"] == "ETH"


def test_csv_import_preview_confirmation_and_atomic_validation(tmp_path):
    stamp = 1_800_000_000
    db = tmp_path / "import.db"
    cfg = Config(True, str(db), TOKEN, SECRET, IDS)
    csv = (
        "symbol,quantity,average_cost_usd,value_usd,pnl_usd\nBTC,2,41,ignored,ignored\nETH,1,0,,\n"
    )
    with TestClient(create_app(cfg, lambda: stamp)) as client:
        url = "/api/pilot/portfolio/import"
        auth = login(client, 101, stamp)
        other = login(client, 202, stamp)
        assert client.post(url, json={"content": csv}).status_code == 401
        expected = [
            {"symbol": "BTC", "quantity": "2", "average_cost": "41"},
            {"symbol": "ETH", "quantity": "1", "average_cost": "0"},
        ]
        assert client.post(url, json={"content": "\ufeff" + csv}, headers=auth).json() == {
            "items": expected
        }
        assert client.get("/api/pilot/portfolio", headers=auth).json()["items"] == []
        for invalid in (
            csv.replace("ETH,1", "BTC,1"),
            csv.replace("ETH,1", "ETH,0"),
            csv.replace("ETH,1", "SOL,1"),
            csv.replace("ETH,1", '"ETH,1'),
            "x" * 4097,
            "wrong,header\nBTC,1\n",
        ):
            assert (
                client.post(
                    url + "?preview=false", json={"content": invalid}, headers=auth
                ).status_code
                == 422
            )
        assert client.get("/api/pilot/portfolio/history", headers=auth).json() == {"items": []}
        applied = client.post(url + "?preview=false", json={"content": csv}, headers=auth)
        assert applied.status_code == 200
        assert [r["symbol"] for r in applied.json()["items"]] == ["BTC", "ETH"]
        single = "symbol,quantity,average_cost_usd\nBTC,3,41\n"
        for _ in range(2):
            rows = client.post(
                url + "?preview=false", json={"content": single}, headers=auth
            ).json()["items"]
            assert [(r["symbol"], r["quantity"]) for r in rows] == [("BTC", "3"), ("ETH", "1")]
        history = client.get("/api/pilot/portfolio/history", headers=auth).json()["items"]
        assert [r["action"] for r in history] == ["updated", "added", "added"]
        assert client.get("/api/pilot/portfolio", headers=other).json()["items"] == []


def test_public_mini_app_brand_assets_do_not_unlock_private_data(tmp_path):
    cfg = Config(False, str(tmp_path / "disabled.db"), TOKEN, SECRET, IDS)
    with TestClient(create_app(cfg)) as client:
        html = client.get("/mini-app/")
        assert html.status_code == 200
        assert "/mini-app/assets/b2w-brand.css" in html.text
        assert "/mini-app/assets/b2w-mark.webp" in html.text
        for asset, media in [
            ("b2w-brand.css", "text/css"),
            ("b2w-fonts.css", "text/css"),
            ("literata-regular.woff2", "font/woff2"),
            ("golos-text.woff2", "font/woff2"),
            ("b2w-mark.webp", "image/webp"),
        ]:
            res = client.get(f"/mini-app/assets/{asset}")
            assert res.status_code == 200
            assert res.headers["content-type"].startswith(media)
            assert res.headers["X-Content-Type-Options"] == "nosniff"
            assert res.content
        assert client.get("/mini-app/assets/not-a-brand-asset.json").status_code == 404
        assert client.get("/api/pilot/portfolio").status_code == 503


def test_private_portfolio_activity_utc_boundary_and_csv(tmp_path):
    start = 1_800_000_000 // 86400 * 86400
    stamp = start + 600
    db = tmp_path / "activity.db"
    cfg = Config(True, str(db), TOKEN, SECRET, IDS)
    with TestClient(create_app(cfg, lambda: stamp)) as client:
        owner, other = login(client, 101, stamp), login(client, 202, stamp)
        store = Store(db)
        store.change_position(101, "BTC", Decimal(1), Decimal(90), start - 1)
        store.change_position(101, "BTC", Decimal(2), Decimal(90), start)
        store.change_position(101, "BTC", Decimal(2), Decimal(90), start + 1)  # no-op
        store.change_position(101, "ETH", Decimal(3), Decimal(80), stamp)
        store.change_position(101, "ETH", None, None, stamp + 1)  # future
        store.change_position(202, "ETH", Decimal(5), Decimal(70), stamp)
        base = "/api/pilot/portfolio/activity"
        assert client.get(f"{base}?days=1").status_code == 401
        response = client.get(f"{base}?days=1", headers=owner)
        assert response.headers["cache-control"] == "no-store"
        data = response.json()
        assert data["start_at"][11:19] == "00:00:00"
        assert data["totals"] == {"added": 1, "updated": 1, "removed": 0}
        assert data["history_limit_reached"] is False
        assert [row["symbol"] for row in data["items"]] == ["BTC", "ETH"]
        assert client.get(f"{base}?days=7", headers=owner).json()["totals"]["added"] == 2
        for days in (0, 91, "bad"):
            assert client.get(f"{base}?days={days}", headers=owner).status_code == 422
        assert client.get(f"{base}?days=1", headers=other).json()["totals"] == {
            "added": 1,
            "updated": 0,
            "removed": 0,
        }
        csv_data = client.get(f"{base}.csv?days=1", headers=owner)
        assert csv_data.status_code == 200
        assert len(csv_data.text.splitlines()) == 3
        assert csv_data.text.splitlines()[1].endswith(",BTC,0,1,0")
        assert csv_data.text.splitlines()[2].endswith(",ETH,1,0,0")
        assert client.get(f"{base}.csv?days=1").status_code == 401


def test_portfolio_activity_labels_capped_and_empty_history(tmp_path, monkeypatch):
    import app.pilot.store as storage

    monkeypatch.setattr(storage, "POSITION_HISTORY_LIMIT", 2)
    stamp = 1_800_000_000
    db = tmp_path / "limited.db"
    with TestClient(create_app(Config(True, str(db), TOKEN, SECRET, IDS), lambda: stamp)) as client:
        owner, other = login(client, 101, stamp), login(client, 202, stamp)
        store = Store(db)
        for i in range(1, 4):
            store.change_position(101, "BTC", Decimal(i), Decimal(90), stamp - 10 + i)
        base = "/api/pilot/portfolio/activity"
        data = client.get(base, headers=owner).json()
        assert data["history_limit_reached"] is True
        assert data["totals"] == {"added": 0, "updated": 2, "removed": 0}
        empty = client.get(base, headers=other).json()
        assert empty["history_limit_reached"] is False
        assert empty["items"] == []
