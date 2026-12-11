"""Public help attribution, exercised without connecting to Telegram."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.bot.handlers.commands import cmd_help


@pytest.mark.asyncio
async def test_help_includes_the_credit_once():
    message = SimpleNamespace(answer=AsyncMock())
    await cmd_help(message)
    message.answer.assert_awaited_once()
    (text,) = message.answer.call_args.args
    assert text.count("Made by ssrjkk") == 1
    assert text.endswith("\n\nMade by ssrjkk")
    assert message.answer.call_args.kwargs == {"parse_mode": "Markdown"}
