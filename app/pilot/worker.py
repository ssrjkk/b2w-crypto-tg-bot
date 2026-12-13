"""Standalone, opt-in polling and at-most-once-attempt delivery for the B2W pilot."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Literal, Protocol

import httpx

from app.pilot.config import enabled, parse_allowlist, parse_token

COINGECKO_PRICE_URL = "https://api.coingecko.com/api/v3/simple/price"
TELEGRAM_BOT_URL = "https://api.telegram.org"
COINS = {"bitcoin": "BTC", "ethereum": "ETH"}
MAX_QUOTE_AGE = 300
POLL_INTERVAL = 60
_MAX_FEED_BYTES = 65536
DELIVERY_BATCH = 20
LOG = logging.getLogger(__name__)


class PilotStore(Protocol):
    def ingest_quote(self, symbol: str, price: Decimal, observed_at: int, now: int) -> int: ...

    def claim_delivery(self, now: int, allowed_user_ids: frozenset[int]) -> dict | None: ...

    def finish_delivery(self, id: int, status: Literal["sent", "failed", "unknown"], now: int) -> None: ...

    def defer_delivery(self, item_id: int, retry_after: int, now: int) -> None: ...

    def reap_uncertain(self, now: int) -> object: ...


@dataclass(frozen=True)
class Quote:
    symbol: str
    price: Decimal
    observed_at: int


@dataclass(frozen=True)
class Config:
    db_path: str
    allowed_chat_ids: frozenset[int]
    token: str | None = field(default=None, repr=False)
    coingecko_key: str | None = field(default=None, repr=False)
    bot_username: str | None = None


def read_config(env: Mapping[str, str]) -> Config | None:
    if not enabled(env.get("B2W_PILOT_ENABLED", "")):
        return None
    path = env.get("B2W_PILOT_DB", "").strip()
    if not path:
        raise ValueError("B2W_PILOT_DB is required")
    key = env.get("B2W_PILOT_COINGECKO_DEMO_KEY", "").strip() or None
    if not enabled(env.get("B2W_PILOT_DELIVERY_ENABLED", "")):
        return Config(path, frozenset(), coingecko_key=key)
    token = parse_token(env.get("B2W_PILOT_BOT_TOKEN", ""))
    values = parse_allowlist(env.get("B2W_PILOT_TELEGRAM_IDS", ""))
    username = env.get("B2W_PILOT_BOT_USERNAME", "").strip().lstrip("@") or None
    if username and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{4,31}", username):
        raise ValueError("B2W_PILOT_BOT_USERNAME is invalid")
    return Config(path, values, token, key, username)


def _epoch() -> int:
    return int(time.time())


def _fresh(observed_at: int, now: int) -> bool:
    return 0 < observed_at <= now and now - observed_at <= MAX_QUOTE_AGE


def _read_feed(response: httpx.Response) -> bytes:
    # Request identity encoding and refuse unexpected compression before decoding.
    if response.headers.get("Content-Encoding", "identity").strip().lower() != "identity":
        raise ValueError("Unexpected pilot response encoding")
    body = bytearray()
    for chunk in response.iter_bytes(chunk_size=4096):
        if len(body) + len(chunk) > _MAX_FEED_BYTES:
            raise ValueError("Pilot feed exceeds response limit")
        body.extend(chunk)
    return bytes(body)


def poll_quotes(
    http: httpx.Client, clock: Callable[[], int] = _epoch, key: str | None = None
) -> tuple[Quote, ...]:
    """Read USD quotes with CoinGecko's observation timestamps, never the poll time."""
    try:
        headers = {"Accept-Encoding": "identity"}
        if key:
            headers["x-cg-demo-api-key"] = key
        with http.stream(
            "GET",
            COINGECKO_PRICE_URL,
            params={
                "ids": ",".join(COINS),
                "vs_currencies": "usd",
                "include_last_updated_at": "true",
            },
            headers=headers,
            follow_redirects=False,
        ) as response:
            if not response.is_success:
                LOG.warning("Pilot price feed returned HTTP %d", response.status_code)
                return ()
            raw = _read_feed(response)
        body = json.loads(raw, parse_float=Decimal)
    except (httpx.RequestError, ValueError, InvalidOperation, RecursionError):
        LOG.warning("Pilot price feed unavailable or malformed")
        return ()
    if not isinstance(body, dict):
        return ()

    quotes = []
    now = clock()
    for provider_id, symbol in COINS.items():
        item = body.get(provider_id)
        if not isinstance(item, dict):
            continue
        observed_at = item.get("last_updated_at")
        price = item.get("usd")
        if (
            type(observed_at) is not int
            or not _fresh(observed_at, now)
            or type(price) not in {int, Decimal}
        ):
            continue
        price = Decimal(price)
        if (
            price.is_finite()
            and Decimal("0.00000001") <= price <= Decimal("1000000000000")
            and price.as_tuple().exponent >= -20
        ):
            quotes.append(Quote(symbol, price, observed_at))
    return tuple(quotes)


def _usd(value: object) -> str:
    price = Decimal(str(value))
    if not price.is_finite() or price <= 0 or abs(price.adjusted()) > 30:
        raise ValueError("Invalid alert amount")
    result = format(price, "f")
    return result.rstrip("0").rstrip(".") if "." in result else result


def _message(item: dict) -> str:
    symbol = item["symbol"]
    if symbol not in COINS.values():
        raise ValueError("Unsupported alert symbol")
    direction = {"above": "вверх", "below": "вниз"}[item["direction"]]
    time_utc = datetime.fromtimestamp(item["observed_at"], UTC).strftime("%d.%m.%Y %H:%M UTC")
    return (
        f"{symbol}: цена пересекла порог {direction}\n"
        f"Порог: {_usd(item['threshold'])} USD\n"
        f"Цена при пересечении: {_usd(item['price'])} USD\n"
        f"Источник: CoinGecko · {time_utc}"
    )


def _send(
    http: httpx.Client, token: str, chat_id: int, text: str, alert_url: str | None = None
) -> Literal["sent", "failed", "rejected"] | int | None:
    """Return an explicit 429 delay only for a confirmed Telegram rejection."""
    body = {"chat_id": chat_id, "text": text}
    if alert_url:
        body["reply_markup"] = {"inline_keyboard": [[{"text": "Открыть алерт", "url": alert_url}]]}
    try:
        with http.stream(
            "POST",
            f"{TELEGRAM_BOT_URL}/bot{token}/sendMessage",
            json=body,
            headers={"Accept-Encoding": "identity"},
            follow_redirects=False,
        ) as response:
            if response.status_code == 429:
                limited = json.loads(_read_feed(response))
                parameters = limited.get("parameters") if isinstance(limited, dict) else None
                delay = parameters.get("retry_after") if isinstance(parameters, dict) else None
                if (
                    isinstance(limited, dict)
                    and limited.get("ok") is False
                    and type(delay) is int
                    and 1 <= delay <= 86400
                ):
                    return delay
                return None
            if 400 <= response.status_code < 500 and response.status_code != 408:
                LOG.warning("Pilot Telegram rejected send with HTTP %d", response.status_code)
                return "rejected" if response.status_code in (400, 403) else "failed"
            if not response.is_success:
                LOG.warning(
                    "Pilot Telegram send outcome is unknown (HTTP %d)", response.status_code
                )
                return None
            raw = _read_feed(response)
        body = json.loads(raw)
    except (httpx.RequestError, ValueError, RecursionError):
        # The server may have sent the alert even if its response was unusable.
        # Never log request URLs or exceptions: the path contains the bot token.
        LOG.warning("Pilot Telegram send outcome is unknown")
        return None
    if isinstance(body, dict) and body.get("ok") is True:
        return "sent"
    if isinstance(body, dict) and body.get("ok") is False:
        return "failed"
    return None


def _deliver_next(
    store: PilotStore,
    http: httpx.Client,
    config: Config,
    clock: Callable[[], int],
) -> bool:
    if not config.token:
        return False
    item = store.claim_delivery(clock(), config.allowed_chat_ids)
    if item is None:
        return False
    chat_id = item["user_id"]
    if type(chat_id) is not int or chat_id not in config.allowed_chat_ids:
        store.finish_delivery(item["id"], "failed", clock())
        return True
    try:
        text = _message(item)
    except (KeyError, ValueError, TypeError, OverflowError, OSError, InvalidOperation):
        store.finish_delivery(item["id"], "failed", clock())
        return True
    alert_url = (
        f"https://t.me/{config.bot_username}?startapp=alert_{int(item['alert_id'])}"
        if config.bot_username
        else None
    )
    status = _send(http, config.token, chat_id, text, alert_url)
    if status is None:
        # The recipient may already have received it. Do not retry an uncertain attempt.
        store.finish_delivery(item["id"], "unknown", clock())
        return False
    if isinstance(status, int):
        store.defer_delivery(item["id"], status, clock())
        return False
    if status == "rejected":
        store.finish_delivery(item["id"], "failed", clock())
        return True
    store.finish_delivery(item["id"], status, clock())
    return status == "sent"


def run_cycle(
    store: PilotStore,
    http: httpx.Client,
    config: Config,
    clock: Callable[[], int] = _epoch,
) -> int:
    valid = 0
    for quote in poll_quotes(http, clock, config.coingecko_key):
        now = clock()
        if _fresh(quote.observed_at, now):
            store.ingest_quote(quote.symbol, quote.price, quote.observed_at, now)
            valid += 1

    if not config.token or not config.allowed_chat_ids:
        return valid
    store.reap_uncertain(clock())
    for _ in range(DELIVERY_BATCH):
        if not _deliver_next(store, http, config, clock):
            break
    return valid


def main() -> int:
    try:
        config = read_config(os.environ)
    except ValueError as exc:
        LOG.error("%s", exc)
        return 2
    if config is None:
        return 0

    # Delay importing/opening the database until the pilot is explicitly enabled.
    from app.pilot.store import Store

    store = Store(config.db_path)
    store.worker_started(_epoch(), bool(config.token and config.allowed_chat_ids))
    # httpx logs request URLs at INFO (including the Telegram token).
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    try:
        with httpx.Client(timeout=10.0, follow_redirects=False, trust_env=False) as http:
            while True:
                store.worker_cycle_started(_epoch())
                count = run_cycle(store, http, config)
                store.worker_cycle_finished(_epoch(), count)
                time.sleep(POLL_INTERVAL)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
