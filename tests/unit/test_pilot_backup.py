"""Private SQLite backup and restore without contacting a provider."""

import sqlite3
import stat
from contextlib import closing
from decimal import Decimal

import pytest

from app.pilot.backup import copy_database
from app.pilot.diagnostics import snapshot
from app.pilot.store import Store


def test_backup_reopens_data_and_restore_invalidates_sessions_and_queued_deliveries(tmp_path):
    source = tmp_path / "live.db"
    backup = tmp_path / "backup.db"
    target = tmp_path / "restored.db"
    now = 1_800_000_000
    store = Store(source)
    store.change_position(101, "BTC", Decimal(2), Decimal(60), now)
    store.start_session("session-digest", 101, now + 300, now)
    store.worker_started(now, True)
    store.worker_cycle_started(now)
    store.worker_cycle_finished(now + 1, 2)
    store.ingest_quote("BTC", Decimal(99), now, now)
    for uid in (101, 202, 303):
        store.create_alert(uid, "BTC", "above", Decimal(100), now)
    assert store.ingest_quote("BTC", Decimal(101), now + 60, now + 60) == 3
    sent = store.claim_delivery(now + 60, frozenset({101}))
    store.finish_delivery(sent["id"], "sent", now + 60)
    assert store.claim_delivery(now + 60, frozenset({202}))
    copy_database(source, backup)
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600
    copy_database(backup, target, restore=True)
    restored = Store(target)
    assert snapshot(backup, now + 60)["worker_state"] == "running"
    assert snapshot(target, now + 60)["worker_state"] == "not_started"
    assert restored.portfolio(101, now + 60)["total_value"] == "202"
    assert restored.position_history(101)[0]["quantity"] == "2"
    assert restored.session_user("session-digest", now + 60) is None
    assert store.session_user("session-digest", now + 60) == 101
    assert restored.claim_delivery(now + 61, frozenset({101, 202, 303})) is None
    for uid, status in ((101, "sent"), (202, "unknown"), (303, "failed")):
        item = restored.alerts(uid)[0]["id"]
        assert restored.alert_events(uid, item)[0]["status"] == status


def test_backup_refuses_wrong_source_and_existing_destination(tmp_path):
    bad = tmp_path / "unrelated.db"
    with closing(sqlite3.connect(bad)) as con:
        con.execute("CREATE TABLE unrelated (id INTEGER)")
    target = tmp_path / "new.db"
    with pytest.raises(ValueError, match="not a B2W"):
        copy_database(bad, target)
    assert not target.exists()
    valid = tmp_path / "valid.db"
    Store(valid)
    target.write_bytes(b"do not replace")
    with pytest.raises(FileExistsError):
        copy_database(valid, target)
    assert target.read_bytes() == b"do not replace"
    sidecar = tmp_path / "fresh.db-wal"
    sidecar.touch()
    with pytest.raises(FileExistsError, match="sidecars"):
        copy_database(valid, tmp_path / "fresh.db")


def test_backup_cli_roundtrip_and_no_overwrite(tmp_path, monkeypatch, capsys):
    from app.pilot.backup import main

    source, backup, restored = (tmp_path / n for n in ("source.db", "copy.db", "new.db"))
    Store(source)
    monkeypatch.setattr("sys.argv", ["backup", "backup", str(source), str(backup)])
    main()
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 1
    assert "backup failed" in capsys.readouterr().err
    monkeypatch.setattr("sys.argv", ["backup", "restore", str(backup), str(restored)])
    main()
    assert restored.is_file()
