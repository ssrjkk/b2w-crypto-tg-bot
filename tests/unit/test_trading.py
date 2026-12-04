"""The orchestrator drives a real DEX adapter and writes real rows.

Quotes and order answers arrive over loopback HTTP from `tests.support.chain`, the
risk counters come from committed `trades` rows, and every status claim is read back
through a second session. `unittest.mock` appears nowhere in this path.
"""

from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.adapters.GMX_adapter import GMXAdapter
from app.core.enums import ActionStatus, DexName, Network, OrderSide, OrderType, RiskDecision
from app.core.exceptions import QuoteError
from app.models.base import TradeModel
from app.models.trading import QuoteRequest, TradeRequest
from app.services.risk_service import RiskService
from app.trading.orchestrator import TradingOrchestrator

MARKET = {
    "token": "0xUsdc",
    "symbol": "USDC",
    "index_price": "3000.4",
    "mark_price": "3000.5",
    "price_change_24h": 0.25,
    "size": "1000000",
    "max_size": "5000000",
}
GAS = {"fast": "100000000", "safeLow": "90000000"}
ORDER_ID = "0x11aa22bb33cc"


@pytest_asyncio.fixture
async def adapter(chain):
    """The production GMX adapter, pointed at the loopback endpoint."""
    gmx = GMXAdapter(Network.ARBITRUM)
    gmx.api.api_url = chain.url
    chain.route("GET", "/tokens/USDC", MARKET)
    chain.route("GET", "/gas_price", GAS)
    yield gmx
    await gmx.api.client.aclose()


@pytest_asyncio.fixture
async def orchestrator(db, adapter):
    orch = TradingOrchestrator(db, RiskService(db))
    orch.register_adapter(DexName.GMX, Network.ARBITRUM, adapter)
    return orch


def _request(user_id: int = 1, amount: str = "100") -> TradeRequest:
    return TradeRequest(
        user_id=user_id,
        dex=DexName.GMX,
        network=Network.ARBITRUM,
        from_token="ETH",
        to_token="USDC",
        amount=amount,
        side=OrderSide.BUY,
        order_type=OrderType.MARKET,
    )


def _quote_request(from_token: str = "ETH", to_token: str = "USDC") -> QuoteRequest:
    return QuoteRequest(
        user_id=1,
        dex=DexName.GMX,
        network=Network.ARBITRUM,
        from_token=from_token,
        to_token=to_token,
        amount="100",
        side=OrderSide.BUY,
        order_type=OrderType.MARKET,
    )


async def _reload(real_db, trade_id: int) -> TradeModel:
    async with real_db() as probe:
        result = await probe.execute(select(TradeModel).where(TradeModel.id == trade_id))
        return result.scalar_one()


async def _count(real_db) -> int:
    async with real_db() as probe:
        result = await probe.execute(select(func.count(TradeModel.id)))
        return result.scalar()


class TestAdapterRegistry:
    def test_registered_adapter_is_found(self, orchestrator, adapter):
        assert orchestrator.get_adapter(DexName.GMX, Network.ARBITRUM) is adapter
        assert orchestrator.get_adapter(DexName.GMX, Network.ARBITRUM).name == "gmx"

    def test_unregistered_pair_returns_none(self, orchestrator):
        assert orchestrator.get_adapter(DexName.DYDX, Network.ETHEREUM) is None


class TestQuote:
    @pytest.mark.asyncio
    async def test_price_and_gas_come_from_the_endpoint(self, orchestrator, chain):
        quote = await orchestrator.get_quote(_quote_request())

        assert quote.price == "3000.5"
        assert quote.estimated_gas == str(100000000 * 200000)
        assert quote.slippage_actual == pytest.approx(0.5)
        assert ("GET", "/tokens/USDC", None) in chain.rest_calls

    @pytest.mark.asyncio
    async def test_unknown_market_raises_quote_error(self, orchestrator, chain):
        chain.route("GET", "/tokens/ETH", {"error": "unknown token"})

        with pytest.raises(QuoteError):
            await orchestrator.get_quote(_quote_request(to_token="ETH"))


class TestExecuteTrade:
    @pytest.mark.asyncio
    async def test_completed_trade_stores_the_order_id_from_the_venue(
        self, orchestrator, real_db, chain
    ):
        chain.route("POST", "/orders", {"orderId": ORDER_ID})

        result = await orchestrator.execute_trade(_request())

        assert result.success is True
        stored = await _reload(real_db, result.trade_id)
        assert stored.status == ActionStatus.COMPLETED
        assert stored.transaction_hash == ORDER_ID
        assert stored.executed_price == MARKET["mark_price"]
        assert stored.completed_at is not None
        assert stored.risk_decision == RiskDecision.APPROVED.value

    @pytest.mark.asyncio
    async def test_risk_rejection_is_recorded_and_nothing_is_sent(
        self, orchestrator, real_db, chain
    ):
        chain.route("POST", "/orders", {"orderId": ORDER_ID})

        result = await orchestrator.execute_trade(_request(amount="5000"))

        assert result.success is False
        assert result.risk_decision == RiskDecision.REJECTED
        stored = await _reload(real_db, result.trade_id)
        assert stored.status == ActionStatus.BLOCKED
        assert "exceeds max position" in stored.error_message
        assert stored.transaction_hash is None
        assert [call for call in chain.rest_calls if call[0] == "POST"] == []

    @pytest.mark.asyncio
    async def test_rejected_order_leaves_the_trade_failed(self, orchestrator, real_db, chain):
        chain.route("POST", "/orders", {})

        result = await orchestrator.execute_trade(_request())

        assert result.success is False
        assert result.error == "Order creation failed"
        stored = await _reload(real_db, result.trade_id)
        assert stored.status == ActionStatus.FAILED
        assert stored.error_message == "Order creation failed"

    @pytest.mark.asyncio
    async def test_unreachable_market_writes_no_row(self, db, real_db, chain):
        orch = TradingOrchestrator(db, RiskService(db))
        orch.register_adapter(
            DexName.GMX,
            Network.ARBITRUM,
            GMXAdapter(Network.ARBITRUM),  # api_url stays on the real host, unreachable offline
        )

        result = await orch.execute_trade(_request())

        assert result.success is False
        assert result.error == "Failed to get quote"
        assert result.trade_id == 0
        assert await _count(real_db) == 0

    @pytest.mark.asyncio
    async def test_second_trade_is_blocked_by_the_row_the_first_one_wrote(
        self, orchestrator, real_db, chain
    ):
        chain.route("POST", "/orders", {"orderId": ORDER_ID})
        await orchestrator.execute_trade(_request())

        second = await orchestrator.execute_trade(_request(amount="200"))

        assert second.success is False
        assert second.error == "Action cooldown not elapsed"
        assert (await _reload(real_db, second.trade_id)).status == ActionStatus.BLOCKED


class TestHistory:
    @pytest.mark.asyncio
    async def test_history_is_newest_first_and_scoped_to_the_user(self, real_db):
        older = TradeModel(
            user_id=1,
            dex="gmx",
            network="arbitrum",
            from_token="ETH",
            to_token="USDC",
            amount="1",
            side="buy",
            status=ActionStatus.COMPLETED,
            created_at=datetime.utcnow() - timedelta(hours=2),
        )
        newer = TradeModel(
            user_id=1,
            dex="gmx",
            network="arbitrum",
            from_token="ETH",
            to_token="USDC",
            amount="2",
            side="buy",
            status=ActionStatus.COMPLETED,
            created_at=datetime.utcnow() - timedelta(minutes=5),
        )
        foreign = TradeModel(
            user_id=2,
            dex="gmx",
            network="arbitrum",
            from_token="ETH",
            to_token="USDC",
            amount="3",
            side="buy",
            status=ActionStatus.COMPLETED,
            created_at=datetime.utcnow(),
        )
        async with real_db() as writer:
            writer.add_all([older, newer, foreign])
            await writer.commit()

        async with real_db() as probe:
            orch = TradingOrchestrator(probe, RiskService(probe))
            history = await orch.get_trade_history(1)

        assert [trade.amount for trade in history] == ["2", "1"]
