"""Offline contract tests for the Telegram dashboard entry points."""

import sys
from types import ModuleType, SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from app.bot.handlers.callbacks import cb_dashboard
from app.bot.handlers.commands import cmd_dashboard


class DashboardIdentityTests(IsolatedAsyncioTestCase):
    async def test_command_loads_message_senders_dashboard(self):
        message = SimpleNamespace(from_user=SimpleNamespace(id=42), answer=AsyncMock())
        dashboard = self.dashboard_service()
        with self.mock_main(dashboard):
            await cmd_dashboard(message)
        dashboard.get_summary.assert_awaited_once_with(42)
        self.assertIn("Total Actions:* 7", message.answer.await_args.args[0])

    async def test_button_loads_clicking_users_dashboard(self):
        # The callback's message came from the bot, not the user.
        message = SimpleNamespace(from_user=SimpleNamespace(id=99), answer=AsyncMock())
        callback = SimpleNamespace(
            message=message, from_user=SimpleNamespace(id=42), answer=AsyncMock()
        )
        dashboard = self.dashboard_service()
        with self.mock_main(dashboard):
            await cb_dashboard(callback)
        dashboard.get_summary.assert_awaited_once_with(42)
        self.assertIn("Total Actions:* 7", message.answer.await_args.args[0])
        callback.answer.assert_awaited_once()

    @staticmethod
    def dashboard_service():
        summary = SimpleNamespace(
            total_actions=7,
            completed_actions=5,
            failed_actions=1,
            blocked_actions=1,
            recent_events=[],
        )
        return SimpleNamespace(get_summary=AsyncMock(return_value=summary))

    @staticmethod
    def mock_main(dashboard):
        app_main = ModuleType("app.main")
        app_main.get_services = lambda: {"dashboard": dashboard}
        return patch.dict(sys.modules, {"app.main": app_main})
