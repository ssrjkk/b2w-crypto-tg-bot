"""A real HTTP endpoint on the loopback interface for the money-path tests.

Payment verification is a network protocol and DEX adapters are HTTP clients, so the
tests drive them over sockets instead of patching the client. The request body, the
JSON envelope, the hex quantities, the provider error objects and the transport
failures all go through `app.payments.verifier` for real; only the chain is a fixture.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional

_UNSET = object()


class Behaviour:
    """How the endpoint must answer one JSON-RPC method."""

    def __init__(self, kind: str, value: Any = None):
        self.kind = kind
        self.value = value

    @classmethod
    def result(cls, value: Any) -> "Behaviour":
        return cls("result", value)

    @classmethod
    def rpc_error(cls, message: str) -> "Behaviour":
        return cls("rpc_error", message)

    @classmethod
    def http_status(cls, code: int) -> "Behaviour":
        return cls("http_status", code)

    @classmethod
    def garbage(cls, body: str = "<html>bad gateway</html>") -> "Behaviour":
        return cls("garbage", body)


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802 - required by BaseHTTPRequestHandler
        length = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(length)
        try:
            request = json.loads(body or b"null")
        except json.JSONDecodeError:
            self._write(400, b"request is not json")
            return

        if self._rest("POST", request):
            return

        method = (request or {}).get("method", "")
        chain = self.server.chain
        chain.record(method, (request or {}).get("params"))
        behaviour = chain.behaviour(method)

        if behaviour.kind == "http_status":
            self._write(behaviour.value, b"")
            return
        if behaviour.kind == "garbage":
            self._write(200, behaviour.value.encode())
            return

        envelope: dict[str, Any] = {"jsonrpc": "2.0", "id": (request or {}).get("id")}
        if behaviour.kind == "rpc_error":
            envelope["error"] = {"code": -32000, "message": behaviour.value}
        else:
            envelope["result"] = behaviour.value
        self._write(200, json.dumps(envelope).encode())

    def do_GET(self):  # noqa: N802
        self._rest("GET", None)

    def do_DELETE(self):  # noqa: N802
        self._rest("DELETE", None)

    def _rest(self, verb: str, body: Any) -> bool:
        """Answer a REST path; report whether one was registered for it."""
        path = self.path.split("?")[0]
        chain = self.server.chain
        behaviour = chain.route(verb, path)
        if behaviour is None:
            return False

        chain.record_rest(verb, path, body)
        if behaviour.kind == "http_status":
            self._write(behaviour.value, b"")
        else:
            self._write(200, json.dumps(behaviour.value).encode())
        return True

    def _write(self, status: int, body: bytes) -> None:
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        """Keep the test output readable."""


class ChainServer:
    """Answers a fixed set of JSON-RPC methods and REST paths until stopped."""

    def __init__(self) -> None:
        self._behaviours: dict[str, Behaviour] = {}
        self._routes: dict[tuple[str, str], Behaviour] = {}
        self._lock = threading.Lock()
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._httpd.chain = self
        self.requests: list[tuple[str, Optional[list]]] = []
        self.rest_calls: list[tuple[str, str, Any]] = []

    @property
    def url(self) -> str:
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}"

    def start(self) -> "ChainServer":
        # The default 0.5s shutdown poll would add half a second to every test.
        self._thread = threading.Thread(
            target=self._httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        self._thread.start()
        return self

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()

    def serve(self, **results: Any) -> "ChainServer":
        """Answer each method with a plain JSON-RPC result."""
        for method, value in results.items():
            self._behaviours[method] = Behaviour.result(value)
        return self

    def fail(self, method: str, behaviour: Behaviour) -> "ChainServer":
        self._behaviours[method] = behaviour
        return self

    def route(self, verb: str, path: str, payload: Any = _UNSET) -> Any:
        """Read or register a REST answer, for adapters that speak plain HTTP."""
        with self._lock:
            key = (verb, path)
            if payload is _UNSET:
                return self._routes.get(key)
            self._routes[key] = Behaviour("rest", payload)
            return self

    def record_rest(self, verb: str, path: str, body: Any = None) -> None:
        with self._lock:
            self.rest_calls.append((verb, path, body))

    def behaviour(self, method: str) -> Behaviour:
        with self._lock:
            return self._behaviours.get(method, Behaviour.result(None))

    def record(self, method: str, params: Optional[list]) -> None:
        with self._lock:
            self.requests.append((method, params))

    def methods_called(self) -> list[str]:
        return [method for method, _ in self.requests]
