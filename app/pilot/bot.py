"""Dedicated B2W pilot commands; no legacy payments, trading or database required."""

import asyncio
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlsplit

from aiogram import Bot, Dispatcher, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

from app.pilot.config import enabled, parse_allowlist, parse_token

LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class BotSettings:
    token: str = field(repr=False)
    allowlist: frozenset[int] = field(repr=False)
    mini_app_url: str


def read_settings(env: Mapping[str, str]) -> BotSettings | None:
    if not enabled(env.get("B2W_PILOT_ENABLED", "")):
        return None
    token = parse_token(env.get("B2W_PILOT_BOT_TOKEN", ""))
    allowlist = parse_allowlist(env.get("B2W_PILOT_TELEGRAM_IDS", ""))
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


_SECTIONS = {
    "market": ("Рынок", "Цены BTC/ETH, история наблюдений и твоё избранное."),
    "alerts": ("Алерты", "Поставь порог и проверь историю срабатываний."),
    "portfolio": ("Портфель", "Твои ручные позиции, сводка изменений и CSV."),
    "journal": ("Журнал", "Записи операций, результаты за период и карточка для пересылки."),
}


def build_dispatcher(settings: BotSettings) -> Dispatcher:
    router = Router(name="b2w-pilot-commands")

    def button(title: str, section: str | None = None) -> InlineKeyboardButton:
        url = settings.mini_app_url
        if section is not None:
            url += "?" + urlencode({"view": section})
        return InlineKeyboardButton(text=title, web_app=WebAppInfo(url=url))

    home = [
        [button("Открыть B2W")],
        [button(title, key) for key, (title, _) in list(_SECTIONS.items())[:2]],
        [button(title, key) for key, (title, _) in list(_SECTIONS.items())[2:]],
    ]

    @router.message(Command("start", "app", "help", "about", *_SECTIONS))
    async def respond(message: Message, command) -> None:
        sender = message.from_user
        if message.chat.type != "private" or sender is None or sender.id not in settings.allowlist:
            return
        name = command.command
        keyboard = home
        if name in _SECTIONS:
            title, text = _SECTIONS[name]
            keyboard = [[button("Открыть: " + title, name)]]
        elif name == "help":
            text = (
                "/market — рынок · /alerts — алерты\n"
                "/portfolio — позиции · /journal — операции\n\nB2W · проект SSRJKK"
            )
        elif name == "about":
            text = "B2W вырос рядом с каналом @b2wshitpost. Здесь только личное наблюдение и учёт, без сделок."
            keyboard = [
                [button("Открыть B2W")],
                [InlineKeyboardButton(text="Канал B2W", url="https://t.me/b2wshitpost")],
            ]
        else:
            text = "B2W: цены BTC и ETH, ценовые уведомления и ручной портфель."
        await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard))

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
