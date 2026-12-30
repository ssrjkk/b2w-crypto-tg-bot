"""Pilot SQLite persistence. Mutations serialize and use one transaction."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Iterator

from app.pilot.ledger import InvalidLedger, MissingOperation, evaluate

SYMBOLS = ("BTC", "ETH")
MAX_QUOTE_AGE = 300
_HISTORY_WINDOW = 86_400
_HISTORY_BUCKET = 900
POSITION_HISTORY_LIMIT = 500
_LEDGER_LIMIT = 2000
_SESSION_LIMIT = 8
_SCHEMA = """
CREATE TABLE IF NOT EXISTS quotes (
    symbol TEXT PRIMARY KEY, price TEXT NOT NULL, observed_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS quote_history (
    symbol TEXT NOT NULL, bucket INTEGER NOT NULL, observed_at INTEGER NOT NULL,
    price TEXT NOT NULL, PRIMARY KEY(symbol, bucket)
);
CREATE TABLE IF NOT EXISTS watchlist (
    user_id INTEGER NOT NULL, symbol TEXT NOT NULL, PRIMARY KEY(user_id, symbol)
);
CREATE TABLE IF NOT EXISTS positions (
    user_id INTEGER NOT NULL, symbol TEXT NOT NULL, quantity TEXT NOT NULL,
    average_cost TEXT NOT NULL, PRIMARY KEY(user_id, symbol)
);
CREATE TABLE IF NOT EXISTS position_history (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL, symbol TEXT NOT NULL, changed_at INTEGER NOT NULL,
    action TEXT NOT NULL CHECK(action IN ('added', 'updated', 'removed')),
    prior_quantity TEXT, prior_average_cost TEXT, quantity TEXT, average_cost TEXT
);
CREATE INDEX IF NOT EXISTS pilot_position_history_owner ON position_history(user_id, id DESC);
CREATE INDEX IF NOT EXISTS pilot_position_history_date ON position_history(user_id, changed_at);
CREATE TABLE IF NOT EXISTS position_history_retention (
    user_id INTEGER PRIMARY KEY, omitted_from INTEGER NOT NULL, omitted_through INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, symbol TEXT NOT NULL,
    direction TEXT NOT NULL, threshold TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'waiting',
    baseline INTEGER, triggered_at INTEGER
);
CREATE INDEX IF NOT EXISTS pilot_alert_owner ON alerts(user_id, id);
CREATE INDEX IF NOT EXISTS pilot_alert_symbol ON alerts(symbol, status);
CREATE TABLE IF NOT EXISTS deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT, alert_id INTEGER NOT NULL REFERENCES alerts(id) ON DELETE CASCADE,
    price TEXT NOT NULL, observed_at INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
    claimed_at INTEGER, finished_at INTEGER
);
CREATE INDEX IF NOT EXISTS pilot_delivery_state ON deliveries(status, id);
CREATE INDEX IF NOT EXISTS pilot_delivery_alert ON deliveries(alert_id, id);
CREATE TABLE IF NOT EXISTS delivery_retries (
    delivery_id INTEGER PRIMARY KEY REFERENCES deliveries(id) ON DELETE CASCADE,
    attempts INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS delivery_gate (
    id INTEGER PRIMARY KEY CHECK(id=1), blocked_until INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS operations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    request_id TEXT NOT NULL,
    day TEXT NOT NULL,
    symbol TEXT NOT NULL CHECK(symbol IN ('BTC', 'ETH')),
    side TEXT NOT NULL CHECK(side IN ('buy', 'sell')),
    quantity TEXT NOT NULL,
    price TEXT NOT NULL,
    fee TEXT NOT NULL,
    voided INTEGER NOT NULL DEFAULT 0 CHECK(voided IN (0, 1)),
    UNIQUE (user_id, request_id)
);
CREATE INDEX IF NOT EXISTS pilot_operation_order ON operations(user_id, day, id);
CREATE TABLE IF NOT EXISTS worker_health (
    id INTEGER PRIMARY KEY CHECK(id=1),
    started_at INTEGER NOT NULL,
    cycle_started_at INTEGER,
    cycle_finished_at INTEGER,
    quotes_last_cycle INTEGER,
    delivery_enabled INTEGER NOT NULL CHECK(delivery_enabled IN (0, 1))
);
CREATE TABLE IF NOT EXISTS sessions (
    digest TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS pilot_session_expiry ON sessions(expires_at);
CREATE INDEX IF NOT EXISTS pilot_session_owner ON sessions(user_id);
CREATE TABLE IF NOT EXISTS session_clock (
    id INTEGER PRIMARY KEY CHECK(id=1), observed_at INTEGER NOT NULL
);
"""


class MissingAlert(LookupError):
    """No alert with that ID for the current user."""


class AlertConflict(ValueError):
    """A state transition is not valid for that alert."""


def bounded_decimal(raw: str | Decimal, *, zero: bool = False, places: int = 8) -> Decimal:
    try:
        if len(str(raw)) > 42:
            raise ValueError("Invalid amount")
        value = Decimal(raw)
    except (InvalidOperation, TypeError) as exc:
        raise ValueError("Invalid amount") from exc
    if (
        not value.is_finite()
        or not Decimal(0) <= value <= Decimal("1000000000000")
        or (not zero and not value)
    ):
        raise ValueError("Amount out of range")
    if value.as_tuple().exponent < -places:
        raise ValueError(f"Use up to {places} decimal places")
    # Canonicalize zero before fixed-point formatting: a huge positive exponent
    # on Decimal zero is otherwise capable of allocating a huge string.
    return Decimal(0) if value.is_zero() else value


def number_text(value: Decimal) -> str:
    return format(value, "f")


def is_fresh(observed_at: int, now: int) -> bool:
    return 0 < observed_at <= now and now - observed_at <= MAX_QUOTE_AGE


def _condition(direction: str, threshold: str, price: Decimal) -> bool:
    return price >= Decimal(threshold) if direction == "above" else price <= Decimal(threshold)


class Store:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript(_SCHEMA)

    @contextmanager
    def _connection(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA foreign_keys=ON")
            if write:
                con.execute("BEGIN IMMEDIATE")
            yield con
            if write:
                con.commit()
        except BaseException:
            if write:
                con.rollback()
            raise
        finally:
            con.close()

    def worker_started(self, now: int, delivery_enabled: bool) -> None:
        with self._connection(True) as con:
            con.execute(
                "INSERT OR REPLACE INTO worker_health VALUES (1, ?, NULL, NULL, NULL, ?)",
                (now, int(delivery_enabled)),
            )

    def worker_cycle_started(self, now: int) -> None:
        with self._connection(True) as con:
            con.execute("UPDATE worker_health SET cycle_started_at=? WHERE id=1", (now,))

    def worker_cycle_finished(self, now: int, quotes: int) -> None:
        with self._connection(True) as con:
            con.execute(
                "UPDATE worker_health SET cycle_finished_at=?, quotes_last_cycle=? WHERE id=1",
                (now, quotes),
            )

    @staticmethod
    def _session_time(con: sqlite3.Connection, now: int) -> int:
        row = con.execute("SELECT observed_at FROM session_clock WHERE id=1").fetchone()
        if row is not None and now < row["observed_at"] - 30:
            # Significant rollback: no existing bearer may regain validity.
            con.execute("DELETE FROM sessions")
        elif row is not None:
            # Small out-of-order observations must not extend token lifetimes.
            now = max(now, row["observed_at"])
        con.execute("INSERT OR REPLACE INTO session_clock VALUES (1, ?)", (now,))
        con.execute("DELETE FROM sessions WHERE expires_at<=?", (now,))
        return now

    def start_session(self, digest: str, user_id: int, expires_at: int, now: int) -> None:
        with self._connection(True) as con:
            effective = self._session_time(con, now)
            if expires_at <= effective:
                raise ValueError("Session already expired")
            con.execute(
                "INSERT INTO sessions (digest, user_id, expires_at) VALUES (?, ?, ?)",
                (digest, user_id, expires_at),
            )
            con.execute(
                """DELETE FROM sessions WHERE user_id=? AND rowid IN (
                   SELECT rowid FROM sessions WHERE user_id=? ORDER BY rowid DESC
                   LIMIT -1 OFFSET ?)""",
                (user_id, user_id, _SESSION_LIMIT),
            )

    def session_user(self, digest: str, now: int) -> int | None:
        with self._connection(True) as con:
            effective = self._session_time(con, now)
            row = con.execute(
                "SELECT user_id FROM sessions WHERE digest=? AND expires_at>?", (digest, effective)
            ).fetchone()
        return int(row["user_id"]) if row else None

    def revoke_session(self, digest: str, user_id: int) -> None:
        with self._connection(True) as con:
            con.execute("DELETE FROM sessions WHERE digest=? AND user_id=?", (digest, user_id))

    def market_status(self, now: int) -> dict:
        """Participant-safe health summary; no account or delivery queue data."""
        with self._connection() as con:
            con.execute("BEGIN")
            worker = con.execute(
                "SELECT cycle_finished_at FROM worker_health WHERE id=1"
            ).fetchone()
            quotes = dict(con.execute("SELECT symbol, observed_at FROM quotes"))
        finished = worker["cycle_finished_at"] if worker else None
        return {
            "worker_state": (
                "not_started"
                if worker is None
                else (
                    "running"
                    if finished is not None and is_fresh(finished, now)
                    else "no_recent_completed_cycle"
                )
            ),
            "last_cycle_at": finished,
            "fresh_assets": sum(is_fresh(quotes.get(symbol, 0), now) for symbol in SYMBOLS),
            "total_assets": len(SYMBOLS),
        }

    def market(self, now: int) -> list[dict]:
        with self._connection() as con:
            quotes = {row["symbol"]: row for row in con.execute("SELECT * FROM quotes")}
        return [
            {
                "symbol": symbol,
                "source": "CoinGecko",
                "price": quotes[symbol]["price"] if symbol in quotes else None,
                "observed_at": quotes[symbol]["observed_at"] if symbol in quotes else None,
                "stale": symbol not in quotes or not is_fresh(quotes[symbol]["observed_at"], now),
            }
            for symbol in SYMBOLS
        ]

    def price_history(self, symbol: str, now: int) -> list[dict]:
        with self._connection() as con:
            return [
                dict(row)
                for row in con.execute(
                    """SELECT observed_at, price FROM quote_history
                    WHERE symbol=? AND observed_at BETWEEN ? AND ? ORDER BY bucket""",
                    (symbol, now - _HISTORY_WINDOW, now),
                )
            ]

    def watchlist(self, user: int) -> list[str]:
        with self._connection() as con:
            return [
                r["symbol"]
                for r in con.execute(
                    "SELECT symbol FROM watchlist WHERE user_id=? ORDER BY symbol", (user,)
                )
            ]

    def change_watchlist(self, user: int, symbol: str, keep: bool) -> list[str]:
        with self._connection(True) as con:
            if keep:
                con.execute("INSERT OR IGNORE INTO watchlist VALUES (?, ?)", (user, symbol))
            else:
                con.execute("DELETE FROM watchlist WHERE user_id=? AND symbol=?", (user, symbol))
        return self.watchlist(user)

    def portfolio(self, user: int, now: int) -> dict:
        # One read snapshot: positions and prices must refer to the same database state.
        with self._connection() as con:
            con.execute("BEGIN")
            positions = con.execute(
                """SELECT p.symbol, p.quantity, p.average_cost, q.price, q.observed_at
                   FROM positions p LEFT JOIN quotes q ON p.symbol=q.symbol
                   WHERE p.user_id=? ORDER BY p.symbol""",
                (user,),
            ).fetchall()
        items, total, complete = [], Decimal(0), bool(positions)
        for row in positions:
            quantity, cost = Decimal(row["quantity"]), Decimal(row["average_cost"])
            stale = row["observed_at"] is None or not is_fresh(row["observed_at"], now)
            value = pnl = None
            if not stale and row["price"] is not None:
                with localcontext() as ctx:
                    ctx.prec = 60
                    value = Decimal(row["price"]) * quantity
                    pnl = value - cost * quantity
                    total += value
            else:
                complete = False
            items.append(
                {
                    "symbol": row["symbol"],
                    "quantity": row["quantity"],
                    "average_cost": row["average_cost"],
                    "price": row["price"],
                    "value": number_text(value) if value is not None else None,
                    "pnl": number_text(pnl) if pnl is not None else None,
                    "stale": stale,
                }
            )
        return {"items": items, "total_value": number_text(total) if complete else None}

    @staticmethod
    def _operations(con: sqlite3.Connection, user: int) -> list[dict]:
        return [
            dict(row)
            for row in con.execute(
                """SELECT id, day, symbol, side, quantity, price, fee, voided
                   FROM operations WHERE user_id=? ORDER BY day, id""",
                (user,),
            )
        ]

    def operations(self, user: int) -> list[dict]:
        with self._connection() as con:
            return self._operations(con, user)

    def operation_attempt(self, user: int, request_id: str) -> int | None:
        with self._connection() as con:
            row = con.execute(
                "SELECT id FROM operations WHERE user_id=? AND request_id=?",
                (user, request_id),
            ).fetchone()
        return int(row["id"]) if row else None

    def add_operation(self, user: int, request_id: str, fields: tuple[str, ...]) -> int:
        with self._connection(True) as con:
            prior = con.execute(
                """SELECT id, day, symbol, side, quantity, price, fee FROM operations
                   WHERE user_id=? AND request_id=?""",
                (user, request_id),
            ).fetchone()
            if prior:
                if tuple(prior)[1:] != fields:
                    raise InvalidLedger("Этот ключ сохранения уже использован для другой записи.")
                return int(prior["id"])
            size = con.execute(
                "SELECT COUNT(*) FROM operations WHERE user_id=?", (user,)
            ).fetchone()[0]
            if size >= _LEDGER_LIMIT:
                raise InvalidLedger("Достигнут предел журнала пилота (2000 записей).")
            cur = con.execute(
                """INSERT INTO operations(user_id, request_id, day, symbol, side, quantity, price, fee)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?)""",
                (user, request_id, *fields),
            )
            evaluate(self._operations(con, user))
            return int(cur.lastrowid)

    def void_operation(self, user: int, item_id: int) -> None:
        if not 1 <= item_id <= (1 << 63) - 1:
            raise MissingOperation
        with self._connection(True) as con:
            cursor = con.execute(
                "UPDATE operations SET voided=1 WHERE user_id=? AND id=?", (user, item_id)
            )
            if not cursor.rowcount:
                raise MissingOperation
            evaluate(self._operations(con, user))

    def position_activity(self, user: int, start: int, through: int) -> tuple[list[dict], bool]:
        """Count the owner's own edits by UTC day; this is not a trade ledger."""
        with self._connection() as con:
            con.execute("BEGIN")
            oldest = con.execute(
                "SELECT MIN(changed_at), COUNT(*) FROM position_history WHERE user_id=?", (user,)
            ).fetchone()
            omitted = con.execute(
                "SELECT omitted_from, omitted_through FROM position_history_retention WHERE user_id=?",
                (user,),
            ).fetchone()
            # Retention follows insertion order while the report follows UTC
            # timestamps. After a clock rollback the oldest retained timestamp
            # is not a reliable upper bound on discarded edits.
            capped = oldest[1] >= POSITION_HISTORY_LIMIT and start <= oldest[0]
            if omitted is not None:
                capped = capped or (
                    start <= omitted["omitted_through"] and through >= omitted["omitted_from"]
                )
            rows = con.execute(
                """SELECT date(changed_at, 'unixepoch') AS day, symbol,
                          SUM(CASE WHEN action='added' THEN 1 ELSE 0 END) AS added,
                          SUM(CASE WHEN action='updated' THEN 1 ELSE 0 END) AS updated,
                          SUM(CASE WHEN action='removed' THEN 1 ELSE 0 END) AS removed
                   FROM position_history
                   WHERE user_id=? AND changed_at BETWEEN ? AND ?
                   GROUP BY day, symbol ORDER BY day DESC, symbol""",
                (user, start, through),
            )
            return [dict(row) for row in rows], capped

    def change_position(
        self, user: int, symbol: str, quantity: Decimal | None, cost: Decimal | None, now: int
    ) -> None:
        with self._connection(True) as con:
            self._write_position(con, user, symbol, quantity, cost, now)

    def import_positions(
        self, user: int, positions: list[tuple[str, Decimal, Decimal]], now: int
    ) -> None:
        with self._connection(True) as con:
            for symbol, quantity, cost in positions:
                self._write_position(con, user, symbol, quantity, cost, now)

    def _write_position(
        self,
        con: sqlite3.Connection,
        user: int,
        symbol: str,
        quantity: Decimal | None,
        cost: Decimal | None,
        now: int,
    ) -> None:
        old = con.execute(
            "SELECT quantity, average_cost FROM positions WHERE user_id=? AND symbol=?",
            (user, symbol),
        ).fetchone()
        if quantity is None or cost is None:
            if not old:
                return
            con.execute("DELETE FROM positions WHERE user_id=? AND symbol=?", (user, symbol))
            action, new = "removed", (None, None)
        else:
            if old and (Decimal(old["quantity"]), Decimal(old["average_cost"])) == (
                quantity,
                cost,
            ):
                return
            action, new = ("updated" if old else "added"), (
                number_text(quantity),
                number_text(cost),
            )
            con.execute(
                """INSERT INTO positions VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id, symbol) DO UPDATE SET
                  quantity=excluded.quantity, average_cost=excluded.average_cost""",
                (user, symbol, *new),
            )
        con.execute(
            """INSERT INTO position_history
            (user_id, symbol, changed_at, action, prior_quantity, prior_average_cost, quantity, average_cost)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (user, symbol, now, action, *(tuple(old) if old else (None, None)), *new),
        )
        cutoff = con.execute(
            """SELECT id FROM position_history WHERE user_id=?
               ORDER BY id DESC LIMIT 1 OFFSET ?""",
            (user, POSITION_HISTORY_LIMIT),
        ).fetchone()
        if cutoff is not None:
            # Record the range of discarded timestamps before deleting rows,
            # atomically with the position write. Keep it through backups.
            omitted = con.execute(
                "SELECT MIN(changed_at), MAX(changed_at) FROM position_history WHERE user_id=? AND id<=?",
                (user, cutoff["id"]),
            ).fetchone()
            con.execute(
                """INSERT INTO position_history_retention VALUES (?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET
                   omitted_from=min(omitted_from, excluded.omitted_from),
                   omitted_through=max(omitted_through, excluded.omitted_through)""",
                (user, omitted[0], omitted[1]),
            )
            con.execute(
                "DELETE FROM position_history WHERE user_id=? AND id<=?",
                (user, cutoff["id"]),
            )

    def position_history(self, user: int, limit: int = POSITION_HISTORY_LIMIT) -> list[dict]:
        with self._connection() as con:
            return [
                dict(row)
                for row in con.execute(
                    """SELECT symbol, changed_at, action, prior_quantity, prior_average_cost, quantity, average_cost
                    FROM position_history WHERE user_id=? ORDER BY id DESC LIMIT ?""",
                    (user, limit),
                )
            ]

    def _alert_select(
        self, con: sqlite3.Connection, user: int, item_id: int | None = None
    ) -> list[dict]:
        sql = """SELECT a.id, a.symbol, a.direction, a.threshold, a.status, a.triggered_at,
                      EXISTS(SELECT 1 FROM deliveries d WHERE d.alert_id=a.id) AS has_history,
                      (SELECT d.status FROM deliveries d WHERE d.alert_id=a.id ORDER BY d.id DESC LIMIT 1)
                        AS delivery_status
                 FROM alerts a WHERE a.user_id=?"""
        params = (user,) if item_id is None else (user, item_id)
        if item_id is not None:
            sql += " AND a.id=?"
        items = [dict(row) for row in con.execute(sql + " ORDER BY a.id DESC", params)]
        for item in items:
            item["has_history"] = bool(item["has_history"])
            if item["status"] != "triggered":
                item["delivery_status"] = None
            elif item["delivery_status"] == "sending":
                item["delivery_status"] = "pending"
        return items

    def alerts(self, user: int) -> list[dict]:
        with self._connection() as con:
            return self._alert_select(con, user)

    def _baseline(
        self, con: sqlite3.Connection, symbol: str, direction: str, threshold: str, now: int
    ):
        quote = con.execute(
            "SELECT price, observed_at FROM quotes WHERE symbol=?", (symbol,)
        ).fetchone()
        if not quote or not is_fresh(quote["observed_at"], now):
            return None
        return int(_condition(direction, threshold, Decimal(quote["price"])))

    def create_alert(
        self, user: int, symbol: str, direction: str, threshold: Decimal, now: int
    ) -> dict:
        with self._connection(True) as con:
            count = con.execute("SELECT COUNT(*) FROM alerts WHERE user_id=?", (user,)).fetchone()[
                0
            ]
            if count >= 20:
                raise AlertConflict("Alert limit reached")
            amount = number_text(threshold)
            baseline = self._baseline(con, symbol, direction, amount, now)
            cur = con.execute(
                "INSERT INTO alerts (user_id,symbol,direction,threshold,baseline) VALUES (?,?,?,?,?)",
                (user, symbol, direction, amount, baseline),
            )
            return self._alert_select(con, user, cur.lastrowid)[0]

    def change_alert(self, user: int, item_id: int, operation: str, now: int) -> dict:
        if not 1 <= item_id <= (1 << 63) - 1:
            raise MissingAlert
        table = {
            "pause": ("waiting", "paused"),
            "resume": ("paused", "waiting"),
            "rearm": ("triggered", "waiting"),
        }
        previous, new = table[operation]
        with self._connection(True) as con:
            a = con.execute(
                "SELECT * FROM alerts WHERE user_id=? AND id=?", (user, item_id)
            ).fetchone()
            if not a:
                raise MissingAlert
            if a["status"] != previous:
                raise AlertConflict("Invalid alert state")
            if operation == "rearm":
                delivery = con.execute(
                    "SELECT status FROM deliveries WHERE alert_id=? ORDER BY id DESC LIMIT 1",
                    (item_id,),
                ).fetchone()
                if delivery and delivery["status"] in ("pending", "sending"):
                    raise AlertConflict("Wait for delivery to finish")
            baseline = (
                None
                if new == "paused"
                else self._baseline(con, a["symbol"], a["direction"], a["threshold"], now)
            )
            con.execute(
                "UPDATE alerts SET status=?, baseline=?, triggered_at=NULL WHERE id=? AND user_id=?",
                (new, baseline, item_id, user),
            )
            return self._alert_select(con, user, item_id)[0]

    def edit_alert(
        self, user: int, item_id: int, symbol: str, direction: str, threshold: Decimal, now: int
    ) -> dict:
        if not 1 <= item_id <= (1 << 63) - 1:
            raise MissingAlert
        with self._connection(True) as con:
            alert = con.execute(
                "SELECT status FROM alerts WHERE id=? AND user_id=?", (item_id, user)
            ).fetchone()
            if not alert:
                raise MissingAlert
            has_history = con.execute(
                "SELECT 1 FROM deliveries WHERE alert_id=? LIMIT 1", (item_id,)
            ).fetchone()
            if has_history:
                raise AlertConflict("Создайте новый алерт, чтобы сохранить историю этого")
            amount = number_text(threshold)
            base = (
                self._baseline(con, symbol, direction, amount, now)
                if alert["status"] == "waiting"
                else None
            )
            con.execute(
                "UPDATE alerts SET symbol=?,direction=?,threshold=?,baseline=? WHERE id=? AND user_id=?",
                (symbol, direction, amount, base, item_id, user),
            )
            return self._alert_select(con, user, item_id)[0]

    def delete_alert(self, user: int, item_id: int) -> None:
        if not 1 <= item_id <= (1 << 63) - 1:
            raise MissingAlert
        with self._connection(True) as con:
            in_flight = con.execute(
                """SELECT 1 FROM deliveries d JOIN alerts a ON a.id=d.alert_id
                WHERE a.id=? AND a.user_id=? AND d.status='sending'""",
                (item_id, user),
            ).fetchone()
            if in_flight:
                raise AlertConflict("Wait for delivery to finish")
            cur = con.execute("DELETE FROM alerts WHERE id=? AND user_id=?", (item_id, user))
            if not cur.rowcount:
                raise MissingAlert

    def alert_events(self, user: int, item_id: int) -> list[dict]:
        if not 1 <= item_id <= (1 << 63) - 1:
            raise MissingAlert
        with self._connection() as con:
            if not self._alert_select(con, user, item_id):
                raise MissingAlert
            return [
                dict(r)
                for r in con.execute(
                    """SELECT d.id,d.price,d.observed_at,d.finished_at,
                   CASE WHEN d.status='sending' THEN 'pending' ELSE d.status END AS status
                   FROM deliveries d JOIN alerts a ON a.id=d.alert_id
                   WHERE a.id=? AND a.user_id=? ORDER BY d.id DESC LIMIT 100""",
                    (item_id, user),
                )
            ]

    def ingest_quote(self, symbol: str, price: Decimal, observed_at: int, now: int) -> int:
        if symbol not in SYMBOLS or not is_fresh(observed_at, now):
            return 0
        price = bounded_decimal(price, places=20)
        with self._connection(True) as con:
            previous = con.execute(
                "SELECT observed_at FROM quotes WHERE symbol=?", (symbol,)
            ).fetchone()
            if previous and previous["observed_at"] > now:
                # Clock correction: do not let a future observation block the feed
                # indefinitely or serve as the baseline for a new alert.
                con.execute(
                    "DELETE FROM quote_history WHERE symbol=? AND observed_at>?", (symbol, now)
                )
                con.execute(
                    "UPDATE alerts SET baseline=NULL WHERE symbol=? AND status='waiting'", (symbol,)
                )
                previous = None
            if previous and previous["observed_at"] >= observed_at:
                return 0
            con.execute(
                """INSERT INTO quotes VALUES (?, ?, ?) ON CONFLICT(symbol)
                DO UPDATE SET price=excluded.price, observed_at=excluded.observed_at""",
                (symbol, number_text(price), observed_at),
            )
            con.execute(
                """INSERT INTO quote_history (symbol, bucket, observed_at, price) VALUES (?, ?, ?, ?)
                ON CONFLICT(symbol, bucket) DO UPDATE SET observed_at=excluded.observed_at, price=excluded.price""",
                (symbol, observed_at // _HISTORY_BUCKET, observed_at, number_text(price)),
            )
            con.execute(
                "DELETE FROM quote_history WHERE symbol=? AND bucket<?",
                (symbol, (now - _HISTORY_WINDOW) // _HISTORY_BUCKET),
            )
            alerts = con.execute(
                "SELECT id,direction,threshold,baseline FROM alerts WHERE symbol=? AND status='waiting'",
                (symbol,),
            ).fetchall()
            triggered = 0
            for row in alerts:
                active = _condition(row["direction"], row["threshold"], price)
                if (
                    row["baseline"] == 0
                    and active
                    and previous
                    and is_fresh(previous["observed_at"], now)
                ):
                    con.execute(
                        "UPDATE alerts SET status='triggered', triggered_at=?, baseline=1 WHERE id=?",
                        (observed_at, row["id"]),
                    )
                    con.execute(
                        "INSERT INTO deliveries (alert_id, price, observed_at) VALUES (?, ?, ?)",
                        (row["id"], number_text(price), observed_at),
                    )
                    triggered += 1
                else:
                    con.execute("UPDATE alerts SET baseline=? WHERE id=?", (int(active), row["id"]))
            return triggered

    def claim_delivery(self, now: int, allowed_user_ids: frozenset[int]) -> dict | None:
        if not allowed_user_ids:
            return None
        placeholders = ",".join("?" for _ in allowed_user_ids)
        with self._connection(True) as con:
            con.execute(
                """UPDATE deliveries SET status='failed',finished_at=?
                   WHERE status='pending' AND (observed_at<? OR observed_at>?)""",
                (now, now - MAX_QUOTE_AGE, now),
            )
            gate = con.execute("SELECT blocked_until FROM delivery_gate WHERE id=1").fetchone()
            if gate and gate["blocked_until"] > now:
                return None
            sql = f"""SELECT d.id,d.alert_id,d.price,d.observed_at,a.user_id,a.symbol,a.threshold,a.direction
                    FROM deliveries d JOIN alerts a ON a.id=d.alert_id
                    WHERE d.status='pending' AND a.user_id IN ({placeholders})
                    ORDER BY d.id LIMIT 1"""
            row = con.execute(sql, tuple(allowed_user_ids)).fetchone()
            if row is None:
                return None
            con.execute(
                "UPDATE deliveries SET status='sending',claimed_at=? WHERE id=?", (now, row["id"])
            )
            return dict(row)

    def defer_delivery(self, item_id: int, retry_after: int, now: int) -> None:
        """Only an explicit provider rejection can return a claimed item to pending."""
        with self._connection(True) as con:
            item = con.execute(
                "SELECT observed_at FROM deliveries WHERE id=? AND status='sending'", (item_id,)
            ).fetchone()
            if item is None:
                return
            until = now + max(1, retry_after)
            con.execute(
                """INSERT INTO delivery_gate VALUES (1, ?)
                   ON CONFLICT(id) DO UPDATE SET blocked_until=max(blocked_until,excluded.blocked_until)""",
                (until,),
            )
            con.execute(
                """INSERT INTO delivery_retries VALUES (?,1)
                   ON CONFLICT(delivery_id) DO UPDATE SET attempts=attempts+1""",
                (item_id,),
            )
            attempts = con.execute(
                "SELECT attempts FROM delivery_retries WHERE delivery_id=?", (item_id,)
            ).fetchone()[0]
            if (
                attempts <= 2
                and item["observed_at"] <= now
                and until <= item["observed_at"] + MAX_QUOTE_AGE
            ):
                con.execute(
                    "UPDATE deliveries SET status='pending',claimed_at=NULL WHERE id=?", (item_id,)
                )
            else:
                con.execute(
                    "UPDATE deliveries SET status='failed',finished_at=? WHERE id=?", (now, item_id)
                )

    def finish_delivery(self, item_id: int, status: str, now: int) -> None:
        if status not in ("sent", "failed", "unknown"):
            raise ValueError("Invalid delivery status")
        with self._connection(True) as con:
            con.execute(
                "UPDATE deliveries SET status=?,finished_at=? WHERE id=? AND status='sending'",
                (status, now, item_id),
            )

    def reap_uncertain(self, now: int) -> None:
        with self._connection(True) as con:
            con.execute(
                "UPDATE deliveries SET status='unknown',finished_at=? "
                "WHERE status='sending' AND (claimed_at<=? OR claimed_at>?)",
                (now, now - MAX_QUOTE_AGE, now),
            )
