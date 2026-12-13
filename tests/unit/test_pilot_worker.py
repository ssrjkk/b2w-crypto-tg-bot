from __future__ import annotations

import json
from decimal import Decimal

import httpx
import pytest

from app.pilot import worker

NOW = 1_800_000_000
TOKEN = "123456:test_token"
COINGECKO = "api.coingecko.com"
TELEGRAM = "api.telegram.org"
CONFIG = worker.Config("unused.db", frozenset({42}), TOKEN)


def clock() -> int:
    return NOW


class FakeStore:
    def __init__(self, rows: list[dict] | None = None) -> None:
        self.rows = list(rows or [])
        self.quotes: list[tuple] = []
        self.claims: list[tuple] = []
        self.finished: list[tuple] = []
        self.reaped: list[int] = []

    def ingest_quote(self, *args: object) -> int:
        self.quotes.append(args)
        return 0

    def reap_uncertain(self, now: int) -> None:
        self.reaped.append(now)

    def claim_delivery(self, now: int, allowed_user_ids: frozenset[int]) -> dict | None:
        self.claims.append((now, allowed_user_ids))
        return self.rows.pop(0) if self.rows else None

    def finish_delivery(self, *args: object) -> None:
        self.finished.append(args)


def item(id: int = 3, user_id: int = 42) -> dict:
    return {
        "id": id,
        "user_id": user_id,
        "alert_id": 100,
        "symbol": "BTC",
        "threshold": "205.10",
        "price": "206.25",
        "observed_at": NOW - 15,
        "direction": "above",
    }


def test_disabled_cli_does_not_load_store_or_open_network(monkeypatch) -> None:
    monkeypatch.delenv("B2W_PILOT_ENABLED", raising=False)
    monkeypatch.setenv("B2W_PILOT_DELIVERY_ENABLED", "true")

    def prohibited(*args, **kwargs):
        pytest.fail("HTTP client constructed while pilot is off")

    monkeypatch.setattr(worker.httpx, "Client", prohibited)
    assert worker.main() == 0


def test_config_delivery_is_independently_opt_in() -> None:
    assert worker.read_config({"B2W_PILOT_DELIVERY_ENABLED": "true"}) is None
    env = {"B2W_PILOT_ENABLED": "1", "B2W_PILOT_DB": "pilot.db"}
    assert worker.read_config(env) == worker.Config("pilot.db", frozenset())
    env.update(
        B2W_PILOT_DELIVERY_ENABLED="true",
        B2W_PILOT_TELEGRAM_IDS=" 42, 31,42 ",
        B2W_PILOT_BOT_TOKEN=TOKEN,
    )
    assert worker.read_config(env) == worker.Config("pilot.db", frozenset({31, 42}), TOKEN)
    for invalid in ("", "1,-3", "1,,2", "000", "4503599627370496", "ops"):
        with pytest.raises(ValueError, match="TELEGRAM_IDS"):
            worker.read_config(dict(env, B2W_PILOT_TELEGRAM_IDS=invalid))
    with pytest.raises(ValueError, match="TOKEN") as caught:
        worker.read_config(dict(env, B2W_PILOT_BOT_TOKEN="bad/secret"))
    assert "bad/secret" not in str(caught.value)
    with pytest.raises(ValueError, match="PILOT_DB"):
        worker.read_config({"B2W_PILOT_ENABLED": "true"})


def test_poll_coingecko_parses_decimals_and_uses_upstream_timestamps() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert (request.url.scheme, request.url.host, request.url.path) == (
            "https",
            COINGECKO,
            "/api/v3/simple/price",
        )
        assert dict(request.url.params) == {
            "ids": "bitcoin,ethereum",
            "vs_currencies": "usd",
            "include_last_updated_at": "true",
        }
        return httpx.Response(
            200,
            content=(
                '{"ethereum":{"usd":2000,"last_updated_at":1799999998},'
                '"bitcoin":{"usd":123456.123456789012345,"last_updated_at":1799999999},'
                '"other":{"usd":999,"last_updated_at":1800000000}}'
            ),
        )

    store = FakeStore()
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        worker.run_cycle(store, http, worker.Config("unused.db", frozenset()), clock)
    assert store.quotes == [
        ("BTC", Decimal("123456.123456789012345"), NOW - 1, NOW),
        ("ETH", Decimal("2000"), NOW - 2, NOW),
    ]
    assert not store.claims and not store.finished


@pytest.mark.parametrize(
    "bitcoin",
    [
        {"usd": 100},
        {"usd": 100, "last_updated_at": NOW - worker.MAX_QUOTE_AGE - 1},
        {"usd": 100, "last_updated_at": NOW + 1},
        {"usd": 100, "last_updated_at": str(NOW)},
        {"usd": 100, "last_updated_at": True},
        {"usd": "100", "last_updated_at": NOW},
        {"usd": 0, "last_updated_at": NOW},
        {"usd": -100, "last_updated_at": NOW},
        {"usd": True, "last_updated_at": NOW},
    ],
)
def test_invalid_quote_does_not_hide_fresh_other_symbol(bitcoin: dict) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "bitcoin": bitcoin,
                "ethereum": {"usd": 2000, "last_updated_at": NOW - worker.MAX_QUOTE_AGE},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        assert worker.poll_quotes(http, clock) == (
            worker.Quote("ETH", Decimal(2000), NOW - worker.MAX_QUOTE_AGE),
        )


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, content="{malformed"),
        httpx.Response(200, json=[]),
        httpx.Response(429, json={"error": "quota"}),
        httpx.Response(302, headers={"Location": "https://example.com/"}),
    ],
)
def test_upstream_failure_has_no_fallback_or_redirect(response: httpx.Response) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        return response

    with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True) as http:
        assert worker.poll_quotes(http, clock) == ()
    assert seen == [COINGECKO]


def test_allowlist_is_checked_twice_and_only_basic_sendmessage_is_called() -> None:
    store = FakeStore([item(2, 123), item()])
    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == COINGECKO:
            return httpx.Response(200, json={})
        assert request.method == "POST"
        assert str(request.url) == f"https://{TELEGRAM}/bot{TOKEN}/sendMessage"
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 21}})

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        worker.run_cycle(store, http, CONFIG, clock)
    assert store.reaped == [NOW]
    assert store.claims == [(NOW, frozenset({42}))] * 3
    assert store.finished == [(2, "failed", NOW), (3, "sent", NOW)]
    assert len(sent) == 1
    assert set(sent[0]) == {"chat_id", "text"}
    assert sent[0]["chat_id"] == 42
    assert "BTC" in sent[0]["text"] and "205.1 USD" in sent[0]["text"]
    assert "206.25 USD" in sent[0]["text"] and "CoinGecko" in sent[0]["text"]


@pytest.mark.parametrize(
    ("delivery_response", "expected"),
    [
        (None, [(3, "unknown", NOW)]),
        (httpx.Response(429, json={"ok": False}), [(3, "unknown", NOW)]),
        (httpx.Response(502, content="bad gateway"), [(3, "unknown", NOW)]),
        (httpx.Response(408, content="request timeout"), [(3, "unknown", NOW)]),
        (httpx.Response(200, content="unexpected HTML"), [(3, "unknown", NOW)]),
        (httpx.Response(302, headers={"Location": "https://example.com/"}), [(3, "unknown", NOW)]),
        (httpx.Response(200, json={"ok": False}), [(3, "failed", NOW)]),
    ],
)
def test_failure_does_not_retry_or_continue_batch(
    delivery_response: httpx.Response | None, expected: list[tuple], caplog
) -> None:
    store = FakeStore([item(), item(4)])
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == COINGECKO:
            return httpx.Response(200, json={})
        if delivery_response is None:
            raise httpx.ReadTimeout(f"server timed out for {TOKEN}", request=request)
        return delivery_response

    with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True) as http:
        worker.run_cycle(store, http, CONFIG, clock)
    assert calls == [COINGECKO, TELEGRAM]
    assert store.finished == expected
    assert store.rows == [item(4)]
    assert TOKEN not in caplog.text


def test_oversized_feed_is_closed_without_using_partial_quotes():
    class LargeFeed(httpx.SyncByteStream):
        closed = False
        chunks = 0

        def __iter__(self):
            for _ in range(100):
                self.chunks += 1
                yield b" " * 4096

        def close(self):
            self.closed = True

    stream = LargeFeed()

    def handler(request):
        assert request.headers["Accept-Encoding"] == "identity"
        return httpx.Response(200, stream=stream)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        assert worker.poll_quotes(http, clock) == ()
    assert stream.closed
    assert stream.chunks == worker._MAX_FEED_BYTES // 4096 + 1


@pytest.mark.parametrize("encoding", [None, "gzip", "br"])
def test_unusable_delivery_body_is_closed_without_retry(encoding):
    class DeliveryBody(httpx.SyncByteStream):
        closed = False
        chunks = 0

        def __iter__(self):
            for _ in range(100):
                self.chunks += 1
                yield b" " * 4096

        def close(self):
            self.closed = True

    stream = DeliveryBody()
    store = FakeStore([item(), item(4)])
    calls = []

    def handler(request):
        calls.append(request.url.host)
        if request.url.host == COINGECKO:
            return httpx.Response(200, json={})
        assert request.headers["Accept-Encoding"] == "identity"
        headers = {"Content-Encoding": encoding} if encoding else {}
        return httpx.Response(200, headers=headers, stream=stream)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        worker.run_cycle(store, http, CONFIG, clock)
    assert calls == [COINGECKO, TELEGRAM]
    assert store.finished == [(3, "unknown", NOW)]
    assert store.rows == [item(4)]
    assert stream.closed
    assert stream.chunks == (0 if encoding else worker._MAX_FEED_BYTES // 4096 + 1)


def test_confirmed_rate_limit_survives_restart_and_retries_only_fresh_delivery(tmp_path):
    from app.pilot.store import Store

    store = Store(tmp_path / "pilot.db")
    store.ingest_quote("BTC", Decimal("90"), NOW - 1, NOW - 1)
    first = store.create_alert(42, "BTC", "above", Decimal("100"), NOW - 1)
    second = store.create_alert(42, "BTC", "above", Decimal("100"), NOW - 1)
    assert store.ingest_quote("BTC", Decimal("110"), NOW, NOW) == 2
    responses = iter(
        [
            httpx.Response(429, json={"ok": False, "parameters": {"retry_after": 90}}),
            httpx.Response(403, json={"ok": False}),
            httpx.Response(200, json={"ok": True}),
        ]
    )
    calls = []

    def handler(request):
        if request.url.host == COINGECKO:
            return httpx.Response(200, json={})
        calls.append(request.url.host)
        return next(responses)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        worker.run_cycle(store, http, CONFIG, lambda: NOW)
        assert len(calls) == 1
        assert store.alert_events(42, first["id"])[0]["status"] == "pending"
        reopened = Store(store.path)
        worker.run_cycle(reopened, http, CONFIG, lambda: NOW + 89)
        assert len(calls) == 1
        worker.run_cycle(reopened, http, CONFIG, lambda: NOW + 90)
    assert len(calls) == 3
    assert store.alert_events(42, first["id"])[0]["status"] == "failed"
    assert store.alert_events(42, second["id"])[0]["status"] == "sent"


def test_confirmed_retry_limit_and_stale_deadline(tmp_path):
    from app.pilot.store import Store

    store = Store(tmp_path / "pilot.db")
    store.ingest_quote("BTC", Decimal("90"), NOW - 1, NOW - 1)
    first = store.create_alert(42, "BTC", "above", Decimal("100"), NOW - 1)
    second = store.create_alert(42, "BTC", "above", Decimal("100"), NOW - 1)
    store.ingest_quote("BTC", Decimal("110"), NOW, NOW)
    for offset in (0, 10, 20):
        item = store.claim_delivery(NOW + offset, frozenset({42}))
        assert item["alert_id"] == first["id"]
        store.defer_delivery(item["id"], 10, NOW + offset)
    assert store.alert_events(42, first["id"])[0]["status"] == "failed"
    item = store.claim_delivery(NOW + 30, frozenset({42}))
    assert item["alert_id"] == second["id"]
    store.defer_delivery(item["id"], 300, NOW + 30)
    assert store.alert_events(42, second["id"])[0]["status"] == "failed"
    assert store.claim_delivery(NOW + 330, frozenset({42})) is None
