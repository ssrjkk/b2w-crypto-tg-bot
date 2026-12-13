"""Full offline recovery drill: real API socket, worker CLI loop and SQLite CLI."""

import hmac
import json
import os
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlencode

import httpx
import pytest
import uvicorn

from app.pilot.diagnostics import snapshot
from app.pilot.server import Config, create_app

ROOT = Path(__file__).resolve().parents[2]
NOW = 1_800_000_000
TOKEN = "999999:offline-recovery-fixture"
SECRET = "offline-recovery-session-secret-not-for-live-use"
OWNER, OTHER = 101, 202
API = "/api/pilot"
WORKER = """
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx

from app.pilot import worker

case = json.load(sys.stdin)
client = httpx.Client

def route(request):
    if request.method == "GET" and str(request.url.copy_with(query=None)) == worker.COINGECKO_PRICE_URL:
        if case["quote"] is None:
            return httpx.Response(503)
        return httpx.Response(200, json={
            "bitcoin": {"usd": case["quote"], "last_updated_at": case["now"]},
            "ethereum": {"usd": 20, "last_updated_at": case["now"]},
        })
    if request.method == "POST" and str(request.url) == (
        f"{worker.TELEGRAM_BOT_URL}/bot999999:offline-recovery-fixture/sendMessage"
    ):
        with Path(case["log"]).open("a", encoding="utf-8") as log:
            log.write(request.content.decode() + "\\n")
        if case["timeout"]:
            raise httpx.ReadTimeout("fixture: receipt lost", request=request)
        return httpx.Response(200, json={"ok": True})
    raise AssertionError("Unexpected outbound request blocked")

def end_cycle(_seconds):
    raise KeyboardInterrupt

worker.httpx = SimpleNamespace(
    Client=lambda **kwargs: client(transport=httpx.MockTransport(route), **kwargs),
    RequestError=httpx.RequestError,
)
worker.time = SimpleNamespace(time=lambda: case["now"], sleep=end_cycle)
raise SystemExit(worker.main())
"""


def cli(*args, text_input=None, env=None, check=True):
    return subprocess.run(
        [sys.executable, *args],
        cwd=ROOT,
        env={"PATH": os.defpath, "PYTHON_DOTENV_DISABLED": "1", **(env or {})},
        text=True,
        input=text_input,
        capture_output=True,
        timeout=15,
        check=check,
    )


def worker_cycle(db, log, stamp, quote, *, delivery=True, timeout=False):
    env = {
        "B2W_PILOT_ENABLED": "1",
        "B2W_PILOT_DB": str(db),
        "B2W_PILOT_BOT_TOKEN": TOKEN,
        "B2W_PILOT_TELEGRAM_IDS": str(OWNER),
        "B2W_PILOT_BOT_USERNAME": "B2WFixtureBot",
        "B2W_PILOT_DELIVERY_ENABLED": str(int(delivery)),
    }
    case = {"log": str(log), "now": stamp, "quote": quote, "timeout": timeout}
    cli("-c", WORKER, text_input=json.dumps(case), env=env)


def sends(log):
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


@contextmanager
def api(db, stamp=NOW):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        config = Config(True, str(db), TOKEN, SECRET, frozenset({OWNER, OTHER}))
        server = uvicorn.Server(
            uvicorn.Config(create_app(config, clock=lambda: stamp), log_level="error", ws="none")
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 8
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(0.02)
            assert server.started, "Pilot API did not start"
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as http:
                yield http
        finally:
            server.should_exit = True
            thread.join(timeout=8)
            assert not thread.is_alive(), "Pilot API did not shut down"


def login(http, uid, stamp=NOW, *, start_param=None, expected=200):
    fields = {"auth_date": str(stamp), "user": json.dumps({"id": uid})}
    if start_param is not None:
        fields["start_param"] = start_param
    signed = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    key = hmac.digest(b"WebAppData", TOKEN.encode(), "sha256")
    fields["hash"] = hmac.digest(key, signed.encode(), "sha256").hex()
    reply = http.post(API + "/session", json={"init_data": urlencode(fields)})
    assert reply.status_code == expected, reply.text
    if expected == 200:
        body = reply.json()
        return {"Authorization": "Bearer " + body["access_token"]}, body


def threshold(http, headers):
    response = http.post(
        API + "/alerts",
        headers=headers,
        json={"symbol": "BTC", "direction": "above", "threshold": "100"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def events(http, alert, headers):
    response = http.get(f"{API}/alerts/{alert}/events", headers=headers)
    assert response.status_code == 200, response.text
    return [item["status"] for item in response.json()["items"]]


def market(http, headers):
    response = http.get(API + "/market", headers=headers)
    assert response.status_code == 200, response.text
    return {item["symbol"]: item for item in response.json()["items"]}


def test_loopback_restart_keeps_one_alert_and_isolates_accounts(tmp_path):
    db, log = tmp_path / "pilot.sqlite3", tmp_path / "telegram.jsonl"
    with api(db) as http:
        assert http.get("/health/live").json() == {"status": "ok"}
        assert http.get("/health/ready").json() == {"status": "ready"}
        owner, _ = login(http, OWNER)
        login(http, 303, expected=403)
        assert all(item["stale"] for item in market(http, owner).values())
        worker_cycle(db, log, NOW - 1, 90)
        assert not any(item["stale"] for item in market(http, owner).values())
        alert = threshold(http, owner)
        assert not sends(log)
        worker_cycle(db, log, NOW + 1, 110)
        assert events(http, alert, owner) == ["sent"]
        messages = sends(log)
        assert len(messages) == 1
        message = messages[0]
        assert message["chat_id"] == OWNER
        link = message["reply_markup"]["inline_keyboard"][0][0]["url"]
        assert link == f"https://t.me/B2WFixtureBot?startapp=alert_{alert}"

    with api(db, NOW + 3) as http:
        worker_cycle(db, log, NOW + 2, 111)
        assert events(http, alert, owner) == ["sent"]
        assert sends(log) == messages
        _, opened = login(http, OWNER, start_param=f"alert_{alert}")
        assert opened["start_alert_id"] == alert
        other, denied = login(http, OTHER, start_param=f"alert_{alert}")
        assert "start_alert_id" not in denied
        assert http.get(API + "/alerts", headers=other).json() == {"items": []}
        assert http.get(f"{API}/alerts/{alert}/events", headers=other).status_code == 404

    with api(db, NOW + 303) as http:
        worker_cycle(db, log, NOW + 303, None)  # Feed failure: keep quote, mark stale.
        quote = market(http, owner)["BTC"]
        assert quote["price"] == "111" and quote["stale"]
        assert sends(log) == messages
        assert snapshot(db, NOW + 303)["worker"]["quotes_last_cycle"] == 0


@pytest.mark.parametrize("uncertain", [False, True], ids=["pending", "receipt-lost"])
def test_restore_quarantines_old_deliveries_but_allows_new_ones(tmp_path, uncertain):
    original = tmp_path / "original.sqlite3"
    backup, restored = tmp_path / "backup.sqlite3", tmp_path / "restored.sqlite3"
    log = tmp_path / "telegram.jsonl"
    with api(original) as http:
        owner, _ = login(http, OWNER)
        worker_cycle(original, log, NOW - 1, 90, delivery=False)
        alert = threshold(http, owner)
        worker_cycle(original, log, NOW + 1, 110, delivery=uncertain, timeout=uncertain)
        assert events(http, alert, owner) == ["unknown" if uncertain else "pending"]
        health = snapshot(original, NOW + 1)
        assert health["worker_state"] == "running"
        assert health["worker"]["quotes_last_cycle"] == 2
        assert health["deliveries"]["unknown" if uncertain else "pending"] == 1
        if uncertain:
            attempts = sends(log)
            worker_cycle(original, log, NOW + 2, 111)
            assert sends(log) == attempts
            assert snapshot(original, NOW + 2)["deliveries"]["unknown"] == 1
        cli("-m", "app.pilot.backup", "backup", str(original), str(backup))
    prior_sends = sends(log)
    assert len(prior_sends) == int(uncertain)
    cli("-m", "app.pilot.backup", "restore", str(backup), str(restored))
    assert snapshot(restored, NOW + 10)["worker_state"] == "not_started"
    assert snapshot(original, NOW + 10)["deliveries"]["unknown" if uncertain else "pending"] == 1
    saved = restored.read_bytes()
    failed = cli("-m", "app.pilot.backup", "restore", str(backup), str(restored), check=False)
    assert failed.returncode == 1 and restored.read_bytes() == saved

    with api(restored, NOW + 10) as http:
        assert http.get(API + "/alerts", headers=owner).status_code == 401
        fresh_owner, _ = login(http, OWNER, NOW + 10)
        assert events(http, alert, fresh_owner) == ["unknown" if uncertain else "failed"]
        worker_cycle(restored, log, NOW + 8, 90, delivery=False)
        assert sends(log) == prior_sends
        new_alert = threshold(http, fresh_owner)
        assert new_alert != alert
        worker_cycle(restored, log, NOW + 9, 120)
        assert events(http, alert, fresh_owner) == ["unknown" if uncertain else "failed"]
        assert events(http, new_alert, fresh_owner) == ["sent"]
        assert len(sends(log)) == len(prior_sends) + 1
