"""Regression checks for malformed IDs and dependency metadata drift."""

from decimal import Decimal
from pathlib import Path
import tomllib

import pytest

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
