"""Copy a pilot SQLite database safely, or restore it with delivery quarantined."""

from __future__ import annotations

import argparse
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

_REQUIRED_TABLES = {"alerts", "deliveries", "sessions", "positions", "watchlist", "quotes"}


def copy_database(source: Path, target: Path, *, restore: bool = False) -> None:
    # Never replace a running database or reuse a path with stale SQLite sidecars.
    if any(Path(str(target) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise FileExistsError("Choose a new destination name without SQLite sidecars.")
    source_uri = source.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(source_uri, uri=True, timeout=5)) as original:
        tables = {
            row[0] for row in original.execute("SELECT name FROM sqlite_schema WHERE type='table'")
        }
        if not _REQUIRED_TABLES <= tables:
            raise ValueError("The source is not a B2W pilot database.")
        fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        try:
            _copy_and_check(original, target, restore=restore)
        except BaseException:
            target.unlink(missing_ok=True)
            raise


def _copy_and_check(original: sqlite3.Connection, target: Path, *, restore: bool) -> None:
    with closing(sqlite3.connect(target, timeout=5)) as snapshot:
        original.backup(snapshot)
        snapshot.execute("PRAGMA journal_mode=DELETE")
        result = snapshot.execute("PRAGMA quick_check").fetchall()
        if result != [("ok",)]:
            raise ValueError("The SQLite copy failed its consistency check.")
        if snapshot.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ValueError("The SQLite copy contains invalid foreign key references.")
        if restore:
            with snapshot:
                snapshot.execute("DELETE FROM sessions")
                # Old prices are not a valid crossing baseline after recovery.
                snapshot.execute("UPDATE alerts SET baseline=NULL WHERE status='waiting'")
                if snapshot.execute(
                    "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='worker_health'"
                ).fetchone():
                    snapshot.execute("DELETE FROM worker_health")
                snapshot.execute(
                    """UPDATE deliveries SET status=CASE WHEN status='sending' THEN 'unknown' ELSE 'failed' END,
                    finished_at=?
                    WHERE status IN ('pending', 'sending')""",
                    (int(time.time()),),
                )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("backup", "restore"))
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    try:
        copy_database(args.source, args.target, restore=args.action == "restore")
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"B2W SQLite {args.action} failed: {exc}\n")


if __name__ == "__main__":
    main()
