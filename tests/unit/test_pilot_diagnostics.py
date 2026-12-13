import json
from decimal import Decimal

import pytest

from app.pilot import diagnostics
from app.pilot.store import Store


def test_diagnostics_reports_freshness_worker_restart_and_queue(tmp_path):
    db = tmp_path / "pilot.db"
    stamp = 1_800_000_000
    store = Store(db)
    assert diagnostics.snapshot(db, stamp)["worker_state"] == "not_started"
    store.worker_started(stamp, False)
    store.worker_cycle_started(stamp)
    assert diagnostics.snapshot(db, stamp)["worker_state"] == "no_recent_completed_cycle"
    store.ingest_quote("BTC", Decimal(90), stamp, stamp)
    store.create_alert(987654321, "BTC", "above", Decimal(100), stamp)
    store.ingest_quote("BTC", Decimal(110), stamp + 60, stamp + 60)
    store.worker_cycle_finished(stamp + 60, 1)
    report = diagnostics.snapshot(db, stamp + 61)
    assert report["worker_state"] == "running"
    assert report["worker"]["delivery_enabled"] is False
    assert report["worker"]["quotes_last_cycle"] == 1
    assert report["quotes"]["BTC"]["fresh"] is True
    assert report["quotes"]["ETH"] == {"observed_at": None, "fresh": False}
    assert report["deliveries"] == {
        "pending": 1,
        "sending": 0,
        "sent": 0,
        "failed": 0,
        "unknown": 0,
    }
    assert report["oldest_pending_seconds"] == 1
    assert "987654321" not in json.dumps(report)
    assert diagnostics.snapshot(db, stamp + 361)["worker_state"] == "no_recent_completed_cycle"
    assert diagnostics.snapshot(db, stamp + 361)["quotes"]["BTC"]["fresh"] is False
    store.worker_started(stamp + 362, True)
    restarted = diagnostics.snapshot(db, stamp + 362)
    assert restarted["worker"]["started_at"] == stamp + 362
    assert restarted["worker"]["quotes_last_cycle"] is None
    assert restarted["worker"]["delivery_enabled"] is True


def test_diagnostics_cli_does_not_create_missing_db(tmp_path, monkeypatch, capsys):
    db = tmp_path / "missing.db"
    monkeypatch.setattr("sys.argv", ["diagnostics", str(db)])
    with pytest.raises(SystemExit) as exc:
        diagnostics.main()
    assert exc.value.code == 2
    assert not db.exists()
    assert "недоступна" in capsys.readouterr().err
