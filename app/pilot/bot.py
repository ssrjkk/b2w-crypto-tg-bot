"""Dedicated B2W pilot commands; no legacy payments, trading or database required."""

import asyncio
import logging
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from aiogram import Bot, Dispatcher, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

from app.pilot.worker import CHAT_ID_MAX, TOKEN_PATTERN

LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class BotSettings:
    token: str = field(repr=False)
    allowlist: frozenset[int] = field(repr=False)
    mini_app_url: str


def read_settings(env: Mapping[str, str]) -> BotSettings | None:
    if env.get("B2W_PILOT_ENABLED", "").strip().lower() not in {"1", "true"}:
        return None
    token = env.get("B2W_PILOT_BOT_TOKEN", "").strip()
    if not TOKEN_PATTERN.fullmatch(token):
        raise ValueError("B2W_PILOT_BOT_TOKEN is missing or invalid")
    ids = [part.strip() for part in env.get("B2W_PILOT_TELEGRAM_IDS", "").split(",")]
    if len(ids) > 50 or any(not re.fullmatch(r"[0-9]{1,16}", part) for part in ids):
        raise ValueError("B2W_PILOT_TELEGRAM_IDS requires 1–50 positive numeric IDs")
    allowlist = frozenset(map(int, ids))
    if not all(1 <= uid <= CHAT_ID_MAX for uid in allowlist):
        raise ValueError("B2W_PILOT_TELEGRAM_IDS contains an invalid ID")
    url = env.get("B2W_PILOT_MINI_APP_URL", "").strip()
    parts = urlsplit(url)
    if (
        len(url) > 2048
        or any(char.isspace() or ord(char) < 32 for char in url)
        or parts.scheme != "https"
        or not parts.hostname
        or parts.port == 0
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
        or parts.path != "/mini-app/"
    ):
        raise ValueError("B2W_PILOT_MINI_APP_URL must be an HTTPS URL ending in /mini-app/")
    return BotSettings(token, allowlist, url)


def build_dispatcher(settings: BotSettings) -> Dispatcher:
    router = Router(name="b2w-pilot-commands")
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Открыть B2W", web_app=WebAppInfo(url=settings.mini_app_url)
                )
            ]
        ]
    )

    @router.message(Command("start", "app", "help"))
    async def respond(message: Message, command) -> None:
        sender = message.from_user
        if message.chat.type != "private" or sender is None or sender.id not in settings.allowlist:
            return
        text = (
            "B2W — закрой шум: наблюдай за BTC и ETH, ставь ценовые алерты и веди ручной портфель."
            if command.command != "help"
            else "/app — открыть личный обзор. В Mini App доступны рынок, алерты и ручной портфель."
            "\n\nB2W · проект SSRJKK"
        )
        await message.answer(text, reply_markup=keyboard)

    dispatcher = Dispatcher(disable_fsm=True)
    dispatcher.include_router(router)
    return dispatcher


async def run(settings: BotSettings) -> int:
    async with Bot(settings.token) as bot:
        if (await bot.get_webhook_info()).url:
            LOG.error("The dedicated bot has a webhook. No Telegram settings were changed.")
            return 2
        await build_dispatcher(settings).start_polling(
            bot, allowed_updates=["message"], handle_as_tasks=False, close_bot_session=False
        )
    return 0


def main() -> int:
    try:
        settings = read_settings(os.environ)
    except ValueError:
        LOG.error("Check B2W_PILOT_BOT_TOKEN, B2W_PILOT_TELEGRAM_IDS and B2W_PILOT_MINI_APP_URL.")
        return 2
    if settings is None:
        return 0
    try:
        return asyncio.run(run(settings))
    except TelegramAPIError:
        LOG.error("The pilot bot could not connect to Telegram. Check its configuration.")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
