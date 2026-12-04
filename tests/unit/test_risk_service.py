"""Risk decisions computed from real SQLite rows.

The counters and the cooldown window are SQL, so the tests seed committed `trades`
rows and let the service count them. Nothing here scripts a query result.
"""

from datetime import datetime, timedelta

import pytest

from app.core.enums import ActionStatus, Network, RiskDecision
from app.models.base import TradeModel
from app.services.risk_service import RiskService


async def _trade(
    real_db, user_id: int = 1, *, age_seconds: float = 0, status=ActionStatus.COMPLETED
):
    row = TradeModel(
        user_id=user_id,
        dex="gmx",
        network="arbitrum",
        from_token="ETH",
        to_token="USDC",
        amount="100",
        side="buy",
        status=status,
        created_at=datetime.utcnow() - timedelta(seconds=age_seconds),
    )
    async with real_db() as writer:
        writer.add(row)
        await writer.commit()
        await writer.refresh(row)
    return row


@pytest.fixture
def risk_service(db):
    return RiskService(db)


class TestValidateTrade:
    @pytest.mark.asyncio
    async def test_clean_user_is_approved(self, risk_service):
        result = await risk_service.validate_trade(
            user_id=1, amount="100", network=Network.ARBITRUM, dex_name="gmx", balance="1000"
        )

        assert result.decision == RiskDecision.APPROVED
        assert result.reason == "All risk checks passed"

    @pytest.mark.asyncio
    async def test_unsupported_network(self, risk_service):
        result = await risk_service.validate_trade(
            user_id=1, amount="100", network=Network.BSC, dex_name="gmx", balance="1000"
        )

        assert result.decision == RiskDecision.REJECTED
        assert "not supported" in result.reason

    @pytest.mark.asyncio
    async def test_unsupported_dex(self, risk_service):
        result = await risk_service.validate_trade(
            user_id=1,
            amount="100",
            network=Network.ARBITRUM,
            dex_name="unknown_dex",
            balance="1000",
        )

        assert result.decision == RiskDecision.REJECTED
        assert "not supported" in result.reason

    @pytest.mark.asyncio
    async def test_amount_over_max_position(self, risk_service):
        result = await risk_service.validate_trade(
            user_id=1, amount="500", network=Network.ARBITRUM, dex_name="gmx", balance="1000"
        )

        assert result.decision == RiskDecision.REJECTED
        assert "exceeds max position" in result.reason

    @pytest.mark.asyncio
    async def test_hourly_cap_counts_completed_trades_of_this_user(self, risk_service, real_db):
        for _ in range(10):
            await _trade(real_db, user_id=1, age_seconds=30)
        for _ in range(10):
            await _trade(real_db, user_id=2, age_seconds=30)

        result = await risk_service.validate_trade(
            user_id=1, amount="100", network=Network.ARBITRUM, dex_name="gmx", balance="100000"
        )

        assert result.decision == RiskDecision.REJECTED
        assert "Max trades per hour exceeded (10/10)" in result.reason

    @pytest.mark.asyncio
    async def test_hourly_cap_ignores_trades_older_than_an_hour(self, risk_service, real_db):
        for _ in range(10):
            await _trade(real_db, age_seconds=2 * 3600)

        result = await risk_service.validate_trade(
            user_id=1, amount="100", network=Network.ARBITRUM, dex_name="gmx", balance="100000"
        )

        assert result.decision == RiskDecision.APPROVED

    @pytest.mark.asyncio
    async def test_hourly_cap_ignores_trades_that_did_not_complete(self, risk_service, real_db):
        for _ in range(10):
            await _trade(real_db, age_seconds=1, status=ActionStatus.FAILED)

        result = await risk_service.validate_trade(
            user_id=1, amount="100", network=Network.ARBITRUM, dex_name="gmx", balance="100000"
        )

        assert result.decision == RiskDecision.REJECTED
        assert result.reason == "Action cooldown not elapsed"

    @pytest.mark.asyncio
    async def test_cooldown_blocks_below_the_hourly_cap(self, risk_service, real_db):
        await _trade(real_db, age_seconds=1)

        result = await risk_service.validate_trade(
            user_id=1, amount="100", network=Network.ARBITRUM, dex_name="gmx", balance="1000"
        )

        assert result.decision == RiskDecision.REJECTED
        assert result.reason == "Action cooldown not elapsed"

    @pytest.mark.asyncio
    async def test_cooldown_releases_after_the_configured_window(self, risk_service, real_db):
        """The default window is five seconds, so a nine-second-old trade is free."""
        await _trade(real_db, age_seconds=9)

        result = await risk_service.validate_trade(
            user_id=1, amount="100", network=Network.ARBITRUM, dex_name="gmx", balance="1000"
        )

        assert result.decision == RiskDecision.APPROVED

    @pytest.mark.asyncio
    async def test_cooldown_only_waits_for_this_user(self, risk_service, real_db):
        await _trade(real_db, user_id=2, age_seconds=1)

        result = await risk_service.validate_trade(
            user_id=1, amount="100", network=Network.ARBITRUM, dex_name="gmx", balance="1000"
        )

        assert result.decision == RiskDecision.APPROVED


class TestSwapAndKillSwitch:
    @pytest.mark.asyncio
    async def test_swap_respects_the_cooldown(self, risk_service, real_db):
        await _trade(real_db, age_seconds=1)

        blocked = await risk_service.validate_swap(1, "ETH", "USDC", "100")
        assert blocked.decision == RiskDecision.REJECTED

    @pytest.mark.asyncio
    async def test_swap_is_allowed_with_a_clear_window(self, risk_service, real_db):
        await _trade(real_db, age_seconds=9)

        result = await risk_service.validate_swap(1, "ETH", "USDC", "100")
        assert result.decision == RiskDecision.APPROVED

    @pytest.mark.asyncio
    async def test_kill_switch_overrides_everything(self, risk_service, real_db):
        risk_service.activate_kill_switch()
        assert risk_service.is_kill_switch_active() is True

        result = await risk_service.validate_trade(
            user_id=1, amount="100", network=Network.ARBITRUM, dex_name="gmx", balance="1000"
        )

        assert result.decision == RiskDecision.KILL_SWITCH

    @pytest.mark.asyncio
    async def test_kill_switch_release_restores_approval(self, risk_service, real_db):
        risk_service.activate_kill_switch()
        risk_service.deactivate_kill_switch()

        result = await risk_service.validate_trade(
            user_id=1, amount="100", network=Network.ARBITRUM, dex_name="gmx", balance="1000"
        )

        assert result.decision == RiskDecision.APPROVED


class TestPositionSize:
    @pytest.mark.parametrize(
        "balance,expected",
        [("1000", 100.0), ("0", 0.0), (None, 0.0), ("12345.5", 1234.55)],
    )
    def test_max_position_is_a_share_of_balance(self, risk_service, balance, expected):
        assert risk_service._calculate_max_position(balance) == pytest.approx(expected)
