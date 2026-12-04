"""Integration tests over one real SQLite file.

Two code paths create the schema: `app.api.dependencies.Database`, which the action
queue uses with raw SQL, and the SQLAlchemy models. This file runs both against the
same database and reads every claim back through a connection that did not write it.
"""

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.api.dependencies import Database
from app.core.enums import ActionStatus, ActionType, Network, PaymentStatus, SubscriptionStatus
from app.models.base import (
    Base,
    DashboardEventModel,
    PaymentModel,
    RiskLimitModel,
    SubscriptionModel,
    UserModel,
)
from datetime import datetime, timedelta


@pytest_asyncio.fixture
async def shared(tmp_path):
    """A `Database` connection and an ORM session factory over the same file."""
    path = str(tmp_path / "shared.db")
    raw = Database(path)
    await raw.connect()

    engine = create_async_engine(f"sqlite+aiosqlite:///{path}")
    factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    yield raw, factory
    await engine.dispose()
    await raw.disconnect()


class TestOneSchema:
    @pytest.mark.asyncio
    async def test_the_raw_initializer_creates_every_model_table(self, shared):
        raw, _ = shared
        rows = await raw.fetchall(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )

        assert {row["name"] for row in rows} == set(Base.metadata.tables)

    @pytest.mark.asyncio
    async def test_risk_limits_can_be_written_after_the_raw_initializer(self, shared):
        _, factory = shared
        async with factory() as session:
            session.add(RiskLimitModel(name="max_open_trades", value="5"))
            await session.commit()

        async with factory() as probe:
            stored = (await probe.execute(select(RiskLimitModel))).scalar_one()

        assert stored.value == "5"

    @pytest.mark.asyncio
    async def test_dashboard_events_use_the_column_the_model_declares(self, shared):
        raw, factory = shared
        async with factory() as session:
            session.add(
                DashboardEventModel(
                    user_id=7,
                    action_type=ActionType.TRADE,
                    status=ActionStatus.COMPLETED,
                    description="trade filled",
                    reason="risk approved",
                    event_metadata={"amount": "0.01"},
                )
            )
            await session.commit()

        row = await raw.fetchone(
            "SELECT user_id, event_metadata FROM dashboard_events WHERE user_id = 7"
        )

        assert row["event_metadata"] == '{"amount": "0.01"}'


class TestRowsSurviveTheirSession:
    @pytest.mark.asyncio
    async def test_user_defaults_are_persisted(self, shared):
        _, factory = shared
        async with factory() as session:
            user = UserModel(telegram_id="123456", username="testuser", first_name="Test")
            session.add(user)
            await session.commit()
            user_id = user.id

        async with factory() as probe:
            stored = await probe.get(UserModel, user_id)

        assert stored.username == "testuser"
        assert stored.is_active is True
        assert stored.is_admin is False
        assert stored.created_at is not None

    @pytest.mark.asyncio
    async def test_duplicate_telegram_id_is_refused(self, shared):
        _, factory = shared
        async with factory() as session:
            session.add_all([UserModel(telegram_id="999"), UserModel(telegram_id="999")])
            with pytest.raises(IntegrityError):
                await session.commit()

    @pytest.mark.asyncio
    async def test_payment_without_an_expiry_is_refused(self, shared):
        _, factory = shared
        async with factory() as session:
            session.add(
                PaymentModel(
                    user_id=1,
                    amount="0.01",
                    token="ETH",
                    network=Network.ARBITRUM,
                    status=PaymentStatus.PENDING,
                )
            )
            with pytest.raises(IntegrityError):
                await session.commit()

    @pytest.mark.asyncio
    async def test_enum_columns_round_trip_through_the_file(self, shared):
        _, factory = shared
        async with factory() as session:
            payment = PaymentModel(
                user_id=1,
                amount="0.01",
                token="ETH",
                network=Network.ARBITRUM,
                status=PaymentStatus.PAID,
                expires_at=datetime.utcnow() + timedelta(minutes=30),
            )
            subscription = SubscriptionModel(
                user_id=1,
                plan_name="premium",
                status=SubscriptionStatus.ACTIVE,
                start_date=datetime.utcnow(),
                expiry_date=datetime.utcnow() + timedelta(days=30),
            )
            session.add_all([payment, subscription])
            await session.commit()
            payment_id, subscription_id = payment.id, subscription.id

        async with factory() as probe:
            stored_payment = await probe.get(PaymentModel, payment_id)
            stored_subscription = await probe.get(SubscriptionModel, subscription_id)

        assert stored_payment.network is Network.ARBITRUM
        assert stored_payment.status is PaymentStatus.PAID
        assert stored_subscription.status is SubscriptionStatus.ACTIVE
