"""Isolated pilot ASGI app. No legacy trade, wallet or payment routes."""

from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import hmac
import json
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Literal
from urllib.parse import parse_qsl
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from starlette.types import ASGIApp, Receive, Scope, Send

from app.pilot.config import MAX_USERS, enabled, parse_allowlist, parse_token
from app.pilot.ledger import InvalidLedger, MissingOperation, period_report
from app.pilot.store import AlertConflict, MissingAlert, Store, bounded_decimal

Symbol = Literal["BTC", "ETH"]
Direction = Literal["above", "below"]
Operation = Literal["pause", "resume", "rearm"]
_SESSION_TTL = 1800
_INIT_MAX_AGE = 300
_MAX_BODY_BYTES = 32768
_MAX_BODY_SECONDS = 10
_MINI_APP = Path(__file__).resolve().parents[1] / "bot" / "mini_app" / "index.html"
_ASSET_ROOT = Path(__file__).resolve().parents[2] / "docs" / "assets"
_ASSETS = {
    "b2w-pilot.js": _MINI_APP.with_name("b2w-pilot.js"),
    "b2w-brand.css": _ASSET_ROOT / "b2w-brand.css",
    "b2w-mark.webp": _ASSET_ROOT / "b2w-mark.webp",
    **{
        asset: _ASSET_ROOT / "type" / asset
        for asset in (
            "b2w-fonts.css",
            "golos-text.woff2",
            "literata-regular.woff2",
            "literata-italic.woff2",
        )
    },
}


@dataclass(frozen=True)
class Config:
    enabled: bool
    database: str
    bot_token: str = field(repr=False)
    session_secret: str = field(repr=False)
    allowlist: frozenset[int]

    def ready(self) -> bool:
        return (
            self.enabled
            and bool(self.bot_token)
            and len(self.session_secret) >= 32
            and self.session_secret != self.bot_token
            and bool(self.database.strip())
            and 0 < len(self.allowlist) <= MAX_USERS
            and all(0 < user < 2**52 for user in self.allowlist)
        )


def config_from_env() -> Config:
    try:
        allowlist = parse_allowlist(os.getenv("B2W_PILOT_TELEGRAM_IDS", ""))
        token = parse_token(os.getenv("B2W_PILOT_BOT_TOKEN", ""))
    except ValueError:
        allowlist = frozenset()
        token = ""
    return Config(
        enabled=enabled(os.getenv("B2W_PILOT_ENABLED", "")),
        database=os.getenv("B2W_PILOT_DB", "").strip(),
        bot_token=token,
        session_secret=os.getenv("B2W_PILOT_SESSION_SECRET", ""),
        allowlist=allowlist,
    )


class InitData(BaseModel):
    init_data: str = Field(min_length=1, max_length=8192)


class NewAlert(BaseModel):
    symbol: Symbol
    direction: Direction
    threshold: str = Field(max_length=40)


class AlertAction(BaseModel):
    operation: Operation


class Position(BaseModel):
    quantity: str = Field(max_length=40)
    average_cost: str = Field(max_length=40)


class PortfolioImport(BaseModel):
    content: str = Field(min_length=1, max_length=4096)


class OperationEntry(BaseModel):
    request_id: UUID
    day: date
    symbol: Symbol
    side: Literal["buy", "sell"]
    quantity: str = Field(min_length=1, max_length=42)
    price: str = Field(min_length=1, max_length=42)
    fee: str = Field(default="0", min_length=1, max_length=42)


def telegram_user(init_data: str, bot_token: str, now: int) -> int | None:
    """Validate Telegram's signed launch data; never use the unsafe JS projection."""
    try:
        fields = parse_qsl(
            init_data, keep_blank_values=True, strict_parsing=True, max_num_fields=30
        )
        data = dict(fields)
        if len(data) != len(fields) or any(
            not re.fullmatch(r"[A-Za-z0-9_]+", key) or "\n" in value or "\r" in value
            for key, value in fields
        ):
            return None
        signature = data.pop("hash")
        if len(signature) != 64:
            return None
        payload = "\n".join(f"{key}={value}" for key, value in sorted(data.items()))
        signing_key = hmac.digest(b"WebAppData", bot_token.encode(), "sha256")
        expected = hmac.new(signing_key, payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            return None
        issued_at = int(data["auth_date"])
        if not now - _INIT_MAX_AGE <= issued_at <= now + 30:
            return None
        user = json.loads(data["user"])
        user_id = user.get("id") if isinstance(user, dict) else None
        return user_id if type(user_id) is int and 0 < user_id < 2**52 else None
    except (ValueError, KeyError, TypeError, RecursionError):
        return None


def _iso(ts: int | None) -> str | None:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat() if ts is not None else None


def _alert_json(item: dict) -> dict:
    return {**item, "triggered_at": _iso(item["triggered_at"])}


def _amount(raw: str, *, zero: bool = False):
    try:
        return bounded_decimal(raw, zero=zero)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def get_store(request: Request) -> Store:
    store = getattr(request.app.state, "store", None)
    if store is None:
        raise HTTPException(503, "Pilot unavailable")
    return store


def now(request: Request) -> int:
    return int(request.app.state.clock())


def digest(value: str, request: Request) -> str:
    cfg = request.app.state.config
    return hmac.new(cfg.session_secret.encode(), value.encode(), hashlib.sha256).hexdigest()


def own_user(request: Request, authorization: str | None = Header(default=None)) -> int:
    store = get_store(request)
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Session required")
    token = authorization[7:]
    if not 30 <= len(token) <= 72:
        raise HTTPException(401, "Session required")
    uid = store.session_user(digest(token, request), now(request))
    if uid is None:
        raise HTTPException(401, "Session expired")
    if uid not in request.app.state.config.allowlist:
        raise HTTPException(403, "Pilot access is not enabled for this account")
    return uid


routes = APIRouter()


@routes.get("/health/live")
def live():
    return {"status": "ok"}


@routes.get("/health/ready")
def ready(request: Request):
    get_store(request).market(now(request))
    return {"status": "ready"}


@routes.get("/mini-app/")
def mini_app():
    return FileResponse(_MINI_APP, headers={"Cache-Control": "no-cache"})


@routes.get("/mini-app/assets/{asset}", include_in_schema=False)
def mini_app_asset(asset: str):
    path = _ASSETS.get(asset)
    if path is None or not path.is_file():
        raise HTTPException(404, "Asset unavailable")
    return FileResponse(path, headers={"Cache-Control": "public, max-age=3600"})


@routes.post("/api/pilot/session")
def session(body: InitData, request: Request):
    store = get_store(request)
    cfg = request.app.state.config
    timestamp = now(request)
    uid = telegram_user(body.init_data, cfg.bot_token, timestamp)
    if uid is None:
        raise HTTPException(401, "Telegram session could not be verified")
    if uid not in cfg.allowlist:
        raise HTTPException(403, "Pilot access is not enabled for this account")
    token = secrets.token_urlsafe(32)
    store.start_session(digest(token, request), uid, timestamp + _SESSION_TTL, timestamp)
    result = {"access_token": token, "expires_in": _SESSION_TTL}
    started = dict(parse_qsl(body.init_data, keep_blank_values=True)).get("start_param", "")
    match = re.fullmatch(r"alert_([1-9][0-9]{0,17})", started)
    if match:
        item_id = int(match[1])
        if any(item["id"] == item_id for item in store.alerts(uid)):
            result["start_alert_id"] = item_id
    return result


@routes.delete("/api/pilot/session")
def revoke_session(
    request: Request,
    authorization: str = Header(),
    uid: int = Depends(own_user),
):
    get_store(request).revoke_session(digest(authorization[7:], request), uid)
    return {"revoked": True}


@routes.get("/api/pilot/status")
def market_status(request: Request, _uid: int = Depends(own_user)):
    status = get_store(request).market_status(now(request))
    return {**status, "last_cycle_at": _iso(status["last_cycle_at"])}


@routes.get("/api/pilot/market")
def market(request: Request, _uid: int = Depends(own_user)):
    items = get_store(request).market(now(request))
    return {"items": [{**item, "observed_at": _iso(item["observed_at"])} for item in items]}


@routes.get("/api/pilot/market/{symbol}/history")
def market_history(symbol: Symbol, request: Request, _uid: int = Depends(own_user)):
    items = get_store(request).price_history(symbol, now(request))
    return {
        "source": "CoinGecko",
        "items": [{**row, "observed_at": _iso(row["observed_at"])} for row in items],
    }


@routes.get("/api/pilot/watchlist")
def watchlist(request: Request, uid: int = Depends(own_user)):
    return {"symbols": get_store(request).watchlist(uid)}


@routes.put("/api/pilot/watchlist/{symbol}")
def add_watch(symbol: Symbol, request: Request, uid: int = Depends(own_user)):
    return {"symbols": get_store(request).change_watchlist(uid, symbol, True)}


@routes.delete("/api/pilot/watchlist/{symbol}")
def remove_watch(symbol: Symbol, request: Request, uid: int = Depends(own_user)):
    return {"symbols": get_store(request).change_watchlist(uid, symbol, False)}


@routes.get("/api/pilot/alerts")
def alerts(request: Request, uid: int = Depends(own_user)):
    return {"items": [_alert_json(item) for item in get_store(request).alerts(uid)]}


@routes.post("/api/pilot/alerts", status_code=201)
def create_alert(body: NewAlert, request: Request, uid: int = Depends(own_user)):
    try:
        alert = get_store(request).create_alert(
            uid, body.symbol, body.direction, _amount(body.threshold), now(request)
        )
    except AlertConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    return _alert_json(alert)


@routes.patch("/api/pilot/alerts/{item_id}")
def change_alert(item_id: int, body: AlertAction, request: Request, uid: int = Depends(own_user)):
    try:
        alert = get_store(request).change_alert(uid, item_id, body.operation, now(request))
    except MissingAlert as exc:
        raise HTTPException(404, "Alert not found") from exc
    except AlertConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    return _alert_json(alert)


@routes.put("/api/pilot/alerts/{item_id}")
def edit_alert(item_id: int, body: NewAlert, request: Request, uid: int = Depends(own_user)):
    try:
        alert = get_store(request).edit_alert(
            uid, item_id, body.symbol, body.direction, _amount(body.threshold), now(request)
        )
    except MissingAlert as exc:
        raise HTTPException(404, "Алерт не найден") from exc
    except AlertConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    return _alert_json(alert)


@routes.delete("/api/pilot/alerts/{item_id}")
def delete_alert(item_id: int, request: Request, uid: int = Depends(own_user)):
    try:
        get_store(request).delete_alert(uid, item_id)
    except MissingAlert as exc:
        raise HTTPException(404, "Alert not found") from exc
    except AlertConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"deleted": True}


@routes.get("/api/pilot/alerts/{item_id}/events")
def alert_events(item_id: int, request: Request, uid: int = Depends(own_user)):
    try:
        rows = get_store(request).alert_events(uid, item_id)
    except MissingAlert as exc:
        raise HTTPException(404, "Alert not found") from exc
    return {
        "items": [
            {
                **row,
                "observed_at": _iso(row["observed_at"]),
                "finished_at": _iso(row["finished_at"]),
            }
            for row in rows
        ]
    }


def _journal_period(request: Request, uid: int, days: int) -> dict:
    end = datetime.fromtimestamp(now(request), tz=timezone.utc).date()
    start = end - timedelta(days=days - 1)
    return period_report(get_store(request).operations(uid), start.isoformat(), end.isoformat())


@routes.get("/api/pilot/operations")
def list_operations(
    request: Request, days: int = Query(30, ge=1, le=365), uid: int = Depends(own_user)
):
    report = _journal_period(request, uid, days)
    return {**report, "items": report["items"][:100]}


@routes.get("/api/pilot/operations.csv")
def export_operations(
    request: Request, days: int = Query(30, ge=1, le=365), uid: int = Depends(own_user)
):
    output = io.StringIO(newline="")
    columns = (
        "id",
        "day",
        "symbol",
        "side",
        "quantity",
        "price",
        "fee",
        "voided",
        "gross_usd",
        "realized_usd",
    )
    writer = csv.writer(output)
    writer.writerow(columns)
    for row in _journal_period(request, uid, days)["items"]:
        writer.writerow(row[key] for key in columns)
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="b2w-operations-{days}d.csv"'},
    )


@routes.get("/api/pilot/operations/attempt/{request_id}")
def operation_attempt(request_id: UUID, request: Request, uid: int = Depends(own_user)):
    item_id = get_store(request).operation_attempt(uid, str(request_id))
    if item_id is None:
        raise HTTPException(404, "Сохранение записи пока не подтверждено.")
    return {"id": item_id}


@routes.post("/api/pilot/operations", status_code=201)
def record_operation(body: OperationEntry, request: Request, uid: int = Depends(own_user)):
    today = datetime.fromtimestamp(now(request), tz=timezone.utc).date()
    if not date(2009, 1, 3) <= body.day <= today:
        raise HTTPException(422, "Укажите дату операции от 03.01.2009 до сегодняшней (UTC).")
    values = [_amount(body.quantity), _amount(body.price), _amount(body.fee, zero=True)]
    canonical = tuple(format(value.normalize(), "f") if value else "0" for value in values)
    try:
        item_id = get_store(request).add_operation(
            uid, str(body.request_id), (body.day.isoformat(), body.symbol, body.side, *canonical)
        )
    except InvalidLedger as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"id": item_id}


@routes.post("/api/pilot/operations/{item_id}/void")
def void_operation(item_id: int, request: Request, uid: int = Depends(own_user)):
    if not 1 <= item_id <= (1 << 63) - 1:
        raise HTTPException(404, "Запись не найдена.")
    try:
        get_store(request).void_operation(uid, item_id)
    except MissingOperation as exc:
        raise HTTPException(404, "Запись не найдена.") from exc
    except InvalidLedger as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"voided": True}


@routes.get("/api/pilot/portfolio")
def portfolio(request: Request, uid: int = Depends(own_user)):
    return get_store(request).portfolio(uid, now(request))


@routes.get("/api/pilot/portfolio.csv")
def export_portfolio(request: Request, uid: int = Depends(own_user)):
    snapshot = get_store(request).portfolio(uid, now(request))
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(("symbol", "quantity", "average_cost_usd", "value_usd", "pnl_usd"))
    # Symbols and numeric values come from the same validated records as the portfolio.
    for row in snapshot["items"]:
        writer.writerow(
            tuple(row[key] for key in ("symbol", "quantity", "average_cost", "value", "pnl"))
        )
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="b2w-portfolio.csv"'},
    )


@routes.get("/api/pilot/portfolio/history")
def portfolio_history(request: Request, uid: int = Depends(own_user)):
    items = get_store(request).position_history(uid, limit=20)
    return {"items": [{**row, "changed_at": _iso(row["changed_at"])} for row in items]}


@routes.get("/api/pilot/portfolio/history.csv")
def export_portfolio_history(request: Request, uid: int = Depends(own_user)):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        (
            "changed_at",
            "symbol",
            "action",
            "prior_quantity",
            "prior_average_cost_usd",
            "quantity",
            "average_cost_usd",
        )
    )
    for row in get_store(request).position_history(uid):
        writer.writerow(
            (
                _iso(row["changed_at"]),
                row["symbol"],
                row["action"],
                row["prior_quantity"],
                row["prior_average_cost"],
                row["quantity"],
                row["average_cost"],
            )
        )
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="b2w-portfolio-history.csv"'},
    )


def _portfolio_activity(request: Request, uid: int, days: int) -> dict:
    through = now(request)
    start = through - through % 86400 - (days - 1) * 86400
    items, capped = get_store(request).position_activity(uid, start, through)
    totals = {field: sum(row[field] for row in items) for field in ("added", "updated", "removed")}
    return {
        "days": days,
        "start_at": _iso(start),
        "through_at": _iso(through),
        "history_limit_reached": capped,
        "totals": totals,
        "items": items,
    }


@routes.get("/api/pilot/portfolio/activity")
def portfolio_activity(
    request: Request, days: int = Query(7, ge=1, le=90), uid: int = Depends(own_user)
):
    return _portfolio_activity(request, uid, days)


@routes.get("/api/pilot/portfolio/activity.csv")
def export_portfolio_activity(
    request: Request, days: int = Query(7, ge=1, le=90), uid: int = Depends(own_user)
):
    report = _portfolio_activity(request, uid, days)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    columns = ("day", "symbol", "added", "updated", "removed")
    writer.writerow(("period_start_utc", "period_through_utc", "history_limit_reached", *columns))
    # Keep the period and completeness flag even when no retained events match.
    # Empty event columns identify a metadata-only row, not a zero-count event.
    if not report["items"]:
        writer.writerow(
            (
                report["start_at"],
                report["through_at"],
                report["history_limit_reached"],
                *("" for _ in columns),
            )
        )
    for row in report["items"]:
        writer.writerow(
            (
                report["start_at"],
                report["through_at"],
                report["history_limit_reached"],
                *(row[key] for key in columns),
            )
        )
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="b2w-portfolio-activity-{days}d.csv"'
        },
    )


def parse_portfolio_import(content: str):
    required = ["symbol", "quantity", "average_cost_usd"]
    try:
        rows = list(
            csv.reader(io.StringIO(content.removeprefix("\ufeff"), newline=""), strict=True)
        )
    except csv.Error:
        raise HTTPException(422, "Некорректный CSV.") from None
    if not 2 <= len(rows) <= 3 or rows[0] not in (required, required + ["value_usd", "pnl_usd"]):
        raise HTTPException(422, "Загрузите CSV портфеля B2W с одной или двумя позициями.")
    symbols = set()
    positions = []
    for row in rows[1:]:
        if len(row) != len(rows[0]) or row[0] not in ("BTC", "ETH") or row[0] in symbols:
            raise HTTPException(422, "В CSV допустима одна строка для BTC и одна для ETH.")
        symbol, quantity, cost = row[:3]
        symbols.add(symbol)
        positions.append((symbol, _amount(quantity), _amount(cost, zero=True)))
    return positions


@routes.post("/api/pilot/portfolio/import")
def import_portfolio(
    body: PortfolioImport, request: Request, preview: bool = True, uid: int = Depends(own_user)
):
    positions = parse_portfolio_import(body.content)
    if preview:
        return {
            "items": [
                {
                    "symbol": symbol,
                    "quantity": format(quantity, "f"),
                    "average_cost": format(cost, "f"),
                }
                for symbol, quantity, cost in positions
            ]
        }
    stamp = now(request)
    store = get_store(request)
    store.import_positions(uid, positions, stamp)
    return store.portfolio(uid, stamp)


@routes.put("/api/pilot/portfolio/{symbol}")
def put_position(symbol: Symbol, body: Position, request: Request, uid: int = Depends(own_user)):
    store = get_store(request)
    stamp = now(request)
    store.change_position(
        uid, symbol, _amount(body.quantity), _amount(body.average_cost, zero=True), stamp
    )
    return store.portfolio(uid, stamp)


@routes.delete("/api/pilot/portfolio/{symbol}")
def delete_position(symbol: Symbol, request: Request, uid: int = Depends(own_user)):
    store = get_store(request)
    stamp = now(request)
    store.change_position(uid, symbol, None, None, stamp)
    return store.portfolio(uid, stamp)


class PilotBodyLimit:
    """Bound actual body bytes and total upload time before dispatch."""

    def __init__(self, app: ASGIApp):
        self.app = app

    @staticmethod
    async def _reject(scope: Scope, receive: Receive, send: Send, status: int, detail: str):
        response = JSONResponse(
            {"detail": detail},
            status_code=status,
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
            },
        )
        await response(scope, receive, send)

    @staticmethod
    async def _read_body(receive: Receive) -> tuple[int, bytes]:
        body = bytearray()
        async with asyncio.timeout(_MAX_BODY_SECONDS):
            while True:
                event = await receive()
                if event["type"] == "http.disconnect":
                    return 0, b""
                chunk = event.get("body", b"")
                if len(body) + len(chunk) > _MAX_BODY_BYTES:
                    return 413, b""
                body.extend(chunk)
                if not event.get("more_body", False):
                    return 200, bytes(body)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/pilot/"):
            await self.app(scope, receive, send)
            return

        try:
            status, body = await self._read_body(receive)
        except TimeoutError:
            await self._reject(scope, receive, send, 408, "Request body timeout")
            return
        if status == 0:
            return
        if status == 413:
            await self._reject(scope, receive, send, 413, "Request body too large")
            return

        replayed = False

        async def replay():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


def create_app(config: Config | None = None, clock: Callable[[], float] = time.time) -> FastAPI:
    cfg = config or config_from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.store = Store(cfg.database) if cfg.ready() else None
        yield

    app = FastAPI(
        title="B2W closed monitoring pilot",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )

    app.state.config = cfg
    app.state.clock = clock
    app.include_router(routes)

    @app.middleware("http")
    async def response_headers(request: Request, call_next):
        result = await call_next(request)
        result.headers["X-Content-Type-Options"] = "nosniff"
        result.headers["Referrer-Policy"] = "no-referrer"
        result.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if request.url.path == "/mini-app/":
            result.headers["Content-Security-Policy"] = (
                "default-src 'none'; script-src 'self' https://telegram.org; "
                "style-src 'self' 'unsafe-inline'; font-src 'self'; "
                "img-src 'self' data: blob:; connect-src 'self'; "
                "base-uri 'none'; object-src 'none'; form-action 'self'; "
                "frame-ancestors 'self' https://web.telegram.org"
            )
        if request.url.path.startswith("/api/pilot/"):
            result.headers["Cache-Control"] = "no-store"
        return result

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _exc: RequestValidationError):
        return JSONResponse({"detail": "Invalid request"}, status_code=422)

    app.add_middleware(PilotBodyLimit)
    return app


app = create_app()
