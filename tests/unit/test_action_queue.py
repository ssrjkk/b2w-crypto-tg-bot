"""Queue payloads are data, not code, and they live in a real SQLite file.

The service writes with raw SQL through `app.api.dependencies.Database`, so the tests
use that same class over a temp file and read every claim back through a second
connection. That is what makes a missing commit, a drifted placeholder list or an
`eval()` visible.
"""

import ast
import json
from pathlib import Path

import pytest
import pytest_asyncio

from app.api.dependencies import Database
from app.core.enums import ActionStatus, ActionType
from app.services.action_queue_service import ActionQueueService, PayloadError

APP_DIR = Path(__file__).resolve().parents[2] / "app"


def _evil_payload(marker: Path) -> str:
    """Python source, quoted as if it had been stored by the old `eval()` writer."""
    return f"__import__('os').system('echo pwned > {marker.as_posix()}')"


@pytest_asyncio.fixture
async def queue_db(tmp_path):
    db = Database(str(tmp_path / "queue.db"))
    await db.connect()
    yield db
    await db.disconnect()


@pytest_asyncio.fixture
async def probe_db(queue_db, tmp_path):
    """A second connection: it only sees rows the service actually committed."""
    db = Database(str(tmp_path / "queue.db"))
    await db.connect()
    yield db
    await db.disconnect()


@pytest_asyncio.fixture
async def service(queue_db):
    svc = ActionQueueService(queue_db)
    svc._processing = True  # storage tests must not race the background pump
    return svc


async def _insert_raw(
    db,
    payload_text,
    *,
    action_id: int = 1,
    user_id: int = 42,
    created_at: str = "2026-12-04T10:00:00",
) -> None:
    await db.execute(
        "INSERT INTO action_queue (id, user_id, action_type, status, payload, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (
            action_id,
            user_id,
            ActionType.TRADE.value,
            ActionStatus.QUEUED.value,
            payload_text,
            created_at,
        ),
    )
    await db.commit()


class TestStorage:
    @pytest.mark.asyncio
    async def test_enqueue_row_is_visible_to_another_connection(self, service, probe_db, tmp_path):
        action_id = await service.enqueue(42, ActionType.TRADE, {"amount": "0.01", "token": "ETH"})

        row = await probe_db.fetchone(
            "SELECT user_id, action_type, status, payload FROM action_queue WHERE id = ?",
            (action_id,),
        )

        assert row is not None, "the queue row was never committed"
        assert row["user_id"] == 42
        assert row["action_type"] == ActionType.TRADE.value
        assert row["status"] == ActionStatus.QUEUED.value
        assert json.loads(row["payload"]) == {"amount": "0.01", "token": "ETH"}

    @pytest.mark.asyncio
    async def test_enqueue_rejects_unserialisable_payload(self, service, probe_db):
        with pytest.raises(PayloadError, match="not JSON serialisable"):
            await service.enqueue(1, ActionType.TRADE, {"when": object()})

        assert await probe_db.fetchone("SELECT id FROM action_queue") is None

    @pytest.mark.asyncio
    async def test_status_reads_json_object_back(self, service, queue_db):
        await _insert_raw(queue_db, '{"amount": "0.01"}')

        action = await service.get_status(1)

        assert action.payload == {"amount": "0.01"}
        assert action.user_id == 42
        assert action.status == ActionStatus.QUEUED

    @pytest.mark.asyncio
    async def test_history_reads_json_objects_back(self, service, queue_db):
        await _insert_raw(queue_db, '{"a": 1}', action_id=1, created_at="2026-12-04T10:00:00")
        await _insert_raw(queue_db, '{"b": 2}', action_id=2, created_at="2026-12-04T11:00:00")

        actions = await service.get_user_actions(42)

        assert [action.payload for action in actions] == [{"b": 2}, {"a": 1}]

    @pytest.mark.asyncio
    async def test_legacy_python_repr_is_refused(self, service, queue_db):
        """The old writer stored repr(), which is not JSON and must not be executed."""
        await _insert_raw(queue_db, "{'amount': '0.01'}")

        with pytest.raises(PayloadError, match="not JSON"):
            await service.get_status(1)

    @pytest.mark.asyncio
    async def test_payload_code_is_not_executed(self, service, queue_db, tmp_path):
        marker = tmp_path / "queue_payload_was_evaluated"
        await _insert_raw(queue_db, _evil_payload(marker))

        with pytest.raises(PayloadError):
            await service.get_status(1)

        assert not marker.exists(), "the stored payload was executed"

    @pytest.mark.asyncio
    async def test_payload_code_is_not_executed_in_history(self, service, queue_db, tmp_path):
        marker = tmp_path / "queue_payload_was_evaluated"
        await _insert_raw(queue_db, _evil_payload(marker))

        with pytest.raises(PayloadError):
            await service.get_user_actions(42)

        assert not marker.exists(), "the stored payload was executed"

    @pytest.mark.asyncio
    async def test_json_scalar_is_refused(self, service, queue_db):
        await _insert_raw(queue_db, '"just-a-string"')

        with pytest.raises(PayloadError, match="JSON object"):
            await service.get_status(1)

    @pytest.mark.asyncio
    async def test_missing_payload_is_refused(self, service, queue_db):
        await _insert_raw(queue_db, None)

        with pytest.raises(PayloadError):
            await service.get_status(1)


class TestExecution:
    @pytest.mark.asyncio
    async def test_handler_result_is_committed(self, queue_db, probe_db):
        service = ActionQueueService(queue_db)
        service.register_handler(ActionType.TRADE, _done_handler)

        action_id = await service.enqueue(42, ActionType.TRADE, {"amount": "0.01"})
        await service._process_queue()

        row = await probe_db.fetchone(
            "SELECT status, result, error_message, started_at, completed_at"
            " FROM action_queue WHERE id = ?",
            (action_id,),
        )
        assert row["status"] == ActionStatus.COMPLETED.value
        assert json.loads(row["result"]) == {"filled": True}
        assert row["error_message"] is None
        assert row["started_at"]
        assert row["completed_at"]

    @pytest.mark.asyncio
    async def test_handler_failure_is_recorded(self, queue_db, probe_db):
        service = ActionQueueService(queue_db)
        service.register_handler(ActionType.TRADE, _boom_handler)

        action_id = await service.enqueue(42, ActionType.TRADE, {"amount": "0.01"})
        await service._process_queue()

        row = await probe_db.fetchone(
            "SELECT status, error_message FROM action_queue WHERE id = ?", (action_id,)
        )
        assert row["status"] == ActionStatus.FAILED.value
        assert row["error_message"] == "boom"

    @pytest.mark.asyncio
    async def test_failure_with_an_empty_message_still_moves_the_row(self, queue_db, probe_db):
        """`str(Exception())` is empty; that used to break the UPDATE bindings."""
        service = ActionQueueService(queue_db)
        service.register_handler(ActionType.TRADE, _silent_handler)

        action_id = await service.enqueue(42, ActionType.TRADE, {"amount": "0.01"})
        await service._process_queue()

        row = await probe_db.fetchone(
            "SELECT status, error_message FROM action_queue WHERE id = ?", (action_id,)
        )
        assert row["status"] == ActionStatus.FAILED.value
        assert row["error_message"] == ""

    @pytest.mark.asyncio
    async def test_action_without_a_handler_fails(self, queue_db, probe_db):
        service = ActionQueueService(queue_db)

        action_id = await service.enqueue(42, ActionType.TRADE, {"amount": "0.01"})
        await service._process_queue()

        row = await probe_db.fetchone(
            "SELECT status, error_message FROM action_queue WHERE id = ?", (action_id,)
        )
        assert row["status"] == ActionStatus.FAILED.value
        assert "No handler registered" in row["error_message"]

    @pytest.mark.asyncio
    async def test_cancel_only_moves_a_queued_row_of_the_same_user(
        self, service, queue_db, probe_db
    ):
        await _insert_raw(queue_db, '{"amount": "0.01"}')

        assert await service.cancel_action(1, user_id=7) is False
        assert await service.cancel_action(1, user_id=42) is True
        assert await service.cancel_action(1, user_id=42) is False

        row = await probe_db.fetchone("SELECT status FROM action_queue WHERE id = 1")
        assert row["status"] == ActionStatus.FAILED.value


async def _done_handler(payload: dict) -> dict:
    return {"filled": True}


async def _boom_handler(payload: dict) -> dict:
    raise RuntimeError("boom")


async def _silent_handler(payload: dict) -> dict:
    raise RuntimeError()


class TestNoEvalAnywhere:
    def test_application_source_contains_no_eval_or_exec(self):
        """Walk call expressions: prose about eval() must not trip the gate, code must."""
        offenders = []
        for source in APP_DIR.rglob("*.py"):
            tree = ast.parse(source.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                name = getattr(func, "id", None) or getattr(func, "attr", None)
                if name in {"eval", "exec"}:
                    offenders.append(f"{source.relative_to(APP_DIR)}:{node.lineno}: {name}()")

        assert not offenders, "dynamic code execution found: " + "; ".join(offenders)
