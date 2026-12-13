"""Regression checks for malformed IDs and dependency metadata drift."""

import tomllib
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.pilot.server import Config, create_app
from app.pilot.store import MissingAlert, Store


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
