"""Роли WebSocket-подключения считает сервер, а не клиент.

Тесты говорят с приложением по настоящему протоколу: Starlette поднимает реальный
ASGI-сокет, поэтому проверяется и маршрут, и кадры, и отключение. До правки любой
клиент, не приславший user_id, попадал в админский канал (`connect()` трактовал
отсутствующего пользователя как админа), а `is_admin` брался прямо из тела сообщения.
"""

import pytest
from fastapi.testclient import TestClient

from app.api import websocket as ws
from app.api.main import create_app


@pytest.fixture
def fresh_manager():
    original = ws.manager
    ws.manager = ws.ConnectionManager()
    yield ws.manager
    ws.manager = original


@pytest.fixture
def admins(fresh_manager, monkeypatch):
    monkeypatch.setattr(ws.settings.telegram, "admin_ids", [7])
    return fresh_manager


@pytest.fixture
def client(fresh_manager):
    return TestClient(create_app())


def test_anonymous_socket_gets_pong_but_no_admin_channel(client, fresh_manager):
    with client.websocket_connect("/ws") as socket:
        socket.send_json({"type": "ping"})

        assert socket.receive_json() == {"type": "pong"}
        assert fresh_manager._admin_connections == set()
        assert fresh_manager.get_connected_users() == []


def test_admin_role_comes_from_the_server_side_list(client, admins):
    with client.websocket_connect("/ws") as socket:
        socket.send_json({"type": "auth", "user_id": 7})

        assert socket.receive_json() == {"type": "auth_confirmed", "user_id": 7}
        assert admins.get_connected_users() == [7]
        assert len(admins._admin_connections) == 1

    assert admins._admin_connections == set()
    assert admins.get_connection_count() == 0


def test_client_claimed_admin_is_ignored(client, admins):
    with client.websocket_connect("/ws") as socket:
        socket.send_json({"type": "auth", "user_id": 42, "is_admin": True})

        assert socket.receive_json() == {"type": "auth_confirmed", "user_id": 42}
        assert admins._admin_connections == set()
        assert admins.get_connected_users() == [42]


def test_two_sockets_of_one_user_share_one_entry(client, admins):
    with client.websocket_connect("/ws") as first, client.websocket_connect("/ws") as second:
        first.send_json({"type": "auth", "user_id": 9})
        first.receive_json()
        second.send_json({"type": "auth", "user_id": 9})
        second.receive_json()

        assert admins.get_connected_users() == [9]
        assert admins.get_connection_count() == 2


def test_non_numeric_user_id_is_not_registered_as_a_user(client, admins):
    with client.websocket_connect("/ws") as socket:
        socket.send_json({"type": "auth", "user_id": "seven"})

        assert socket.receive_json() == {"type": "auth_confirmed", "user_id": None}
        assert admins.get_connected_users() == []


def test_malformed_frame_answers_and_the_socket_keeps_working(client, admins):
    with client.websocket_connect("/ws") as socket:
        socket.send_text("{not json")

        assert socket.receive_json() == {"type": "error", "message": "Invalid JSON"}

        socket.send_json({"type": "ping"})
        assert socket.receive_json() == {"type": "pong"}


def test_subscribe_and_unsubscribe_change_nothing_yet(client, admins):
    """The channel frames are logged, not stored; they must not disturb the session."""
    with client.websocket_connect("/ws") as socket:
        socket.send_json({"type": "auth", "user_id": 42})
        socket.receive_json()
        socket.send_json({"type": "subscribe", "channel": "trades"})
        socket.send_json({"type": "unsubscribe", "channel": "trades"})
        socket.send_json({"type": "ping"})

        assert socket.receive_json() == {"type": "pong"}
        assert admins._admin_connections == set()
