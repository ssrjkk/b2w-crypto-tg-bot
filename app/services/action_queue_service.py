"""Action queue service for managing queued actions."""

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Optional

from pydantic import TypeAdapter, ValidationError

from app.core.enums import ActionStatus, ActionType, RiskDecision

logger = logging.getLogger(__name__)

PAYLOAD_ADAPTER: TypeAdapter = TypeAdapter(dict[str, Any])

TERMINAL_STATUSES = frozenset({ActionStatus.COMPLETED, ActionStatus.FAILED, ActionStatus.BLOCKED})


class PayloadError(ValueError):
    """Raised when a stored queue payload is not a JSON object."""


def _decode_payload(raw: Any) -> dict:
    """Read a queue payload back as data.

    The column used to hold a Python repr and the row used to be restored with
    eval(), which turned any write to action_queue into remote code execution.
    """
    if isinstance(raw, dict):
        payload = raw
    elif isinstance(raw, str):
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise PayloadError(f"stored payload is not JSON: {exc}") from exc
    else:
        raise PayloadError(f"stored payload is {type(raw).__name__}, expected a JSON object")

    try:
        return PAYLOAD_ADAPTER.validate_python(payload)
    except ValidationError as exc:
        raise PayloadError(f"stored payload is not a JSON object: {exc}") from exc


def _encode_json(value: Any) -> str:
    """Serialize to JSON text, failing loudly instead of storing a Python repr."""
    try:
        return json.dumps(value)
    except (TypeError, ValueError) as exc:
        raise PayloadError(f"value is not JSON serialisable: {exc}") from exc


@dataclass
class QueuedAction:
    id: int
    user_id: int
    action_type: ActionType
    status: ActionStatus
    payload: dict
    risk_decision: Optional[RiskDecision] = None
    error_message: Optional[str] = None
    created_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None


class ActionQueueService:
    """Queue-based action execution service."""

    def __init__(self, db):
        self.db = db
        self._processing = False
        self._queue: asyncio.Queue = asyncio.Queue()
        self._handlers: dict[ActionType, Callable] = {}

    def register_handler(self, action_type: ActionType, handler: Callable) -> None:
        """Register a handler for an action type."""
        self._handlers[action_type] = handler
        logger.info(f"Registered handler for {action_type.value}")

    async def enqueue(
        self,
        user_id: int,
        action_type: ActionType,
        payload: dict,
    ) -> int:
        """Add action to queue."""
        result = await self.db.execute(
            """
            INSERT INTO action_queue (user_id, action_type, status, payload)
            VALUES (?, ?, ?, ?)
            """,
            (user_id, action_type.value, ActionStatus.QUEUED.value, _encode_json(payload)),
        )
        await self.db.commit()
        action_id = result.lastrowid

        await self._queue.put(action_id)
        logger.info(f"Enqueued action {action_id} for user {user_id}: {action_type.value}")

        if not self._processing:
            asyncio.create_task(self._process_queue())

        return action_id

    async def get_status(self, action_id: int) -> Optional[QueuedAction]:
        """Get action status."""
        row = await self.db.fetchone("SELECT * FROM action_queue WHERE id = ?", (action_id,))
        if not row:
            return None

        return QueuedAction(
            id=row["id"],
            user_id=row["user_id"],
            action_type=ActionType(row["action_type"]),
            status=ActionStatus(row["status"]),
            payload=_decode_payload(row["payload"]),
            risk_decision=RiskDecision(row["risk_decision"]) if row.get("risk_decision") else None,
            error_message=row.get("error_message"),
            created_at=datetime.fromisoformat(row["created_at"]) if row.get("created_at") else None,
            started_at=datetime.fromisoformat(row["started_at"]) if row.get("started_at") else None,
            completed_at=(
                datetime.fromisoformat(row["completed_at"]) if row.get("completed_at") else None
            ),
        )

    async def get_user_actions(
        self,
        user_id: int,
        limit: int = 50,
    ) -> list[QueuedAction]:
        """Get user's action history."""
        rows = await self.db.fetchall(
            """
            SELECT * FROM action_queue
            WHERE user_id = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (user_id, limit),
        )
        return [
            QueuedAction(
                id=row["id"],
                user_id=row["user_id"],
                action_type=ActionType(row["action_type"]),
                status=ActionStatus(row["status"]),
                payload=_decode_payload(row["payload"]),
                risk_decision=(
                    RiskDecision(row["risk_decision"]) if row.get("risk_decision") else None
                ),
                error_message=row.get("error_message"),
                created_at=(
                    datetime.fromisoformat(row["created_at"]) if row.get("created_at") else None
                ),
                started_at=(
                    datetime.fromisoformat(row["started_at"]) if row.get("started_at") else None
                ),
                completed_at=(
                    datetime.fromisoformat(row["completed_at"]) if row.get("completed_at") else None
                ),
            )
            for row in rows
        ]

    async def cancel_action(self, action_id: int, user_id: int) -> bool:
        """Cancel a queued action."""
        action = await self.get_status(action_id)
        if not action or action.user_id != user_id:
            return False

        if action.status != ActionStatus.QUEUED:
            return False

        await self._update_status(action_id, ActionStatus.FAILED)
        logger.info(f"Cancelled action {action_id}")
        return True

    async def _process_queue(self) -> None:
        """Process queued actions."""
        if self._processing:
            return

        self._processing = True
        logger.info("Starting action queue processing")

        try:
            while not self._queue.empty():
                action_id = await self._queue.get()
                await self._execute_action(action_id)
        finally:
            self._processing = False
            logger.info("Action queue processing stopped")

    async def _execute_action(self, action_id: int) -> None:
        """Execute a single action."""
        action = await self.get_status(action_id)
        if not action:
            logger.warning(f"Action {action_id} not found")
            return

        if action.status != ActionStatus.QUEUED:
            logger.info(f"Action {action_id} already processed")
            return

        await self._update_status(action_id, ActionStatus.EXECUTING)

        handler = self._handlers.get(action.action_type)
        if not handler:
            await self._update_status(
                action_id,
                ActionStatus.FAILED,
                error="No handler registered for action type",
            )
            return

        try:
            result = await handler(action.payload)
            await self._update_status(
                action_id,
                ActionStatus.COMPLETED,
                result=result,
            )
            logger.info(f"Executed action {action_id}: {action.action_type.value}")
        except Exception as e:
            await self._update_status(
                action_id,
                ActionStatus.FAILED,
                error=str(e),
            )
            logger.error(f"Failed to execute action {action_id}: {e}")

    async def _update_status(
        self,
        action_id: int,
        status: ActionStatus,
        result: Optional[dict] = None,
        error: Optional[str] = None,
    ) -> None:
        """Update action status in database.

        Columns and placeholders are appended in one pass: an empty error string is a
        value to store, and deciding twice (once for the SQL, once for the parameters)
        used to leave the statement with fewer markers than bindings.
        """
        now = datetime.utcnow().isoformat()
        sets: list[tuple[str, Any]] = [("status = ?", status.value)]
        if result is not None:
            sets.append(("result = ?", _encode_json(result)))
        if error is not None:
            sets.append(("error_message = ?", error))
        if status == ActionStatus.EXECUTING:
            sets.append(("started_at = ?", now))
        if status in TERMINAL_STATUSES:
            sets.append(("completed_at = ?", now))
        sets.append(("updated_at = ?", now))

        columns = ", ".join(column for column, _ in sets)
        params = [value for _, value in sets]
        params.append(action_id)

        await self.db.execute(f"UPDATE action_queue SET {columns} WHERE id = ?", tuple(params))
        await self.db.commit()
