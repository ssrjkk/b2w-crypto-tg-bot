from datetime import UTC, datetime

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import SendMessage
from aiogram.types import Chat, Message, Update, User

from app.pilot.bot import build_dispatcher, read_settings

ENV = {
    "B2W_PILOT_ENABLED": "1",
    "B2W_PILOT_BOT_TOKEN": "12345:fixture-token",
    "B2W_PILOT_TELEGRAM_IDS": "101,202",
    "B2W_PILOT_MINI_APP_URL": "https://pilot.example.test/mini-app/",
}


class LocalSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.requests = []

    async def make_request(self, bot, method, timeout=None):
        self.requests.append(method)
        return Message(message_id=1, date=datetime.now(UTC), chat=Chat(id=101, type="private"))

    async def close(self):
        pass

    async def stream_content(self, *args, **kwargs):
        for chunk in ():
            yield chunk


def test_bot_off_by_default_and_https_only():
    assert read_settings({}) is None
    assert "fixture-token" not in repr(read_settings(ENV))
    for bad in (
        "http://pilot.example.test/mini-app/",
        "https://user:password@pilot.example.test/mini-app/",
        "https://pilot.example.test/mini-app/?token=example",
        "https://pilot.example.test/",
        "https://pilot.example.test/mini-app/#section",
        "https://pilot.example.test:0/mini-app/",
    ):
        with pytest.raises(ValueError, match="HTTPS"):
            read_settings({**ENV, "B2W_PILOT_MINI_APP_URL": bad})
    with pytest.raises(ValueError, match="B2W_PILOT_TELEGRAM_IDS"):
        read_settings({**ENV, "B2W_PILOT_TELEGRAM_IDS": "101,0"})


@pytest.mark.asyncio
async def test_private_commands_open_mini_app_only_for_allowed_accounts():
    settings = read_settings(ENV)
    dispatch = build_dispatcher(settings)
    session = LocalSession()
    async with Bot(settings.token, session=session) as bot:
        cases = [
            (101, "private", "/start"),
            (202, "private", "/app"),
            (101, "private", "/help"),
            (303, "private", "/start"),
            (101, "group", "/app"),
            (101, "private", "/trading"),
        ]
        for i, (uid, chat_type, text) in enumerate(cases, 1):
            message = Message(
                message_id=i,
                date=datetime.now(UTC),
                chat=Chat(id=uid if chat_type == "private" else -1004, type=chat_type),
                from_user=User(id=uid, first_name="Fixture", is_bot=False),
                text=text,
            )
            await dispatch.feed_update(bot, Update(update_id=i, message=message))
    assert [item.chat_id for item in session.requests] == [101, 202, 101]
    assert all(isinstance(item, SendMessage) for item in session.requests)
    assert all(
        item.reply_markup.inline_keyboard[0][0].web_app.url == settings.mini_app_url
        for item in session.requests
    )
    assert "SSRJKK" in session.requests[-1].text


@pytest.mark.asyncio
async def test_bot_refuses_existing_webhook_without_mutating_it(monkeypatch):
    from types import SimpleNamespace

    from app.pilot import bot as module

    class ExistingWebhook:
        def __init__(self, token):
            assert token == ENV["B2W_PILOT_BOT_TOKEN"]

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        async def get_webhook_info(self):
            return SimpleNamespace(url="https://private.example.test/webhook")

    monkeypatch.setattr(module, "Bot", ExistingWebhook)
    assert await module.run(read_settings(ENV)) == 2


@pytest.mark.asyncio
async def test_bot_navigation_urls_and_channel_entry():
    settings = read_settings(ENV)
    session = LocalSession()
    dispatch = build_dispatcher(settings)
    async with Bot(settings.token, session=session) as bot:
        for i, command in enumerate(
            ("start", "market", "alerts", "portfolio", "journal", "about"), 1
        ):
            message = Message(
                message_id=i,
                date=datetime.now(UTC),
                chat=Chat(id=101, type="private"),
                from_user=User(id=101, first_name="Fixture", is_bot=False),
                text=f"/{command}",
            )
            await dispatch.feed_update(bot, Update(update_id=i, message=message))
    home = session.requests[0].reply_markup.inline_keyboard
    assert [b.web_app.url for row in home for b in row] == [
        settings.mini_app_url,
        *(
            f"{settings.mini_app_url}?view={tab}"
            for tab in ("market", "alerts", "portfolio", "journal")
        ),
    ]
    for request, tab in zip(session.requests[1:5], ("market", "alerts", "portfolio", "journal")):
        assert (
            request.reply_markup.inline_keyboard[0][0].web_app.url
            == f"{settings.mini_app_url}?view={tab}"
        )
    assert session.requests[-1].reply_markup.inline_keyboard[1][0].url == "https://t.me/b2wshitpost"
