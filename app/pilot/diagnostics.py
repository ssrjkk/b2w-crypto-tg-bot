"""Read-only operational snapshot. Run on the pilot host, never a public endpoint."""

import argparse
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from app.pilot.store import SYMBOLS, is_fresh

_WORKER_FRESH_FOR = 300


def snapshot(database: Path, now: int) -> dict:
    uri = database.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=3)) as con:
        con.row_factory = sqlite3.Row
        con.execute("BEGIN")
        worker_row = con.execute("SELECT * FROM worker_health WHERE id=1").fetchone()
        quotes = dict(con.execute("SELECT symbol, observed_at FROM quotes"))
        stats = con.execute(
            """SELECT status, COUNT(*) AS count, MIN(observed_at) AS oldest FROM deliveries
               GROUP BY status"""
        ).fetchall()
    worker = dict(worker_row) if worker_row else {}
    finished = worker.get("cycle_finished_at")
    if worker:
        del worker["id"]
        worker["delivery_enabled"] = bool(worker["delivery_enabled"])
    worker_state = (
        "not_started"
        if not worker
        else (
            "running"
            if finished is not None and 0 <= now - finished <= _WORKER_FRESH_FOR
            else "no_recent_completed_cycle"
        )
    )
    queue = {row["status"]: row for row in stats}
    oldest_pending = queue["pending"]["oldest"] if "pending" in queue else None
    return {
        "checked_at": now,
        "worker_state": worker_state,
        "worker": worker,
        "quotes": {
            symbol: {
                "observed_at": quotes.get(symbol),
                "fresh": is_fresh(quotes.get(symbol, 0), now),
            }
            for symbol in SYMBOLS
        },
        "deliveries": {
            status: queue[status]["count"] if status in queue else 0
            for status in ("pending", "sending", "sent", "failed", "unknown")
        },
        "oldest_pending_seconds": (
            max(0, now - oldest_pending) if oldest_pending is not None else None
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Path to the existing pilot SQLite database")
    args = parser.parse_args()
    try:
        result = snapshot(args.database, int(time.time()))
    except sqlite3.Error:
        parser.exit(
            2, "Пилотная база недоступна или не обновлена. Проверьте путь и запуск пилота.\n"
        )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
