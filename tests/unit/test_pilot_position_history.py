"""Local activity reporting must disclose retained-history gaps."""

from decimal import Decimal

from app.pilot import store as store_module
from app.pilot.backup import copy_database
from app.pilot.store import Store


def test_activity_reports_evicted_timestamp_after_clock_rollback(tmp_path, monkeypatch):
    monkeypatch.setattr(store_module, "POSITION_HISTORY_LIMIT", 3)
    path = tmp_path / "pilot.db"
    store = Store(path)
    later = 1_800_100_000
    earlier = later - 86_400

    # History is retained by insertion order, not by wall-clock timestamp.
    store.change_position(101, "BTC", Decimal(1), Decimal(120), later)
    for i in range(2, 5):
        store.change_position(101, "BTC", Decimal(i), Decimal(120), earlier + i)
    store.change_position(202, "ETH", Decimal(1), Decimal(100), later)

    assert len(store.position_history(101)) == 3
    items, capped = store.position_activity(101, later - 10, later + 10)
    assert items == []
    assert capped, "the requested period includes a discarded edit"
    assert store.position_activity(202, later - 10, later + 10)[1] is False
    assert store.position_activity(101, later + 20, later + 30)[1] is False

    # The gap marker must survive process restart and a safe local backup.
    assert Store(path).position_activity(101, later - 10, later + 10)[1]
    backup = tmp_path / "copy.db"
    copy_database(path, backup)
    assert Store(backup).position_activity(101, later - 10, later + 10)[1]
