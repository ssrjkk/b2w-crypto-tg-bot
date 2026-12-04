"""Subscription lifecycle against a real SQLite database.

Rows are written by one session and read back by another, so a missing commit, a
wrong status filter or a query that matches several rows shows up here instead of
being hidden by a scripted return value.
"""

from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.core.exceptions import NotFoundError, SubscriptionError
from app.models.base import SubscriptionModel, SubscriptionStatus
from app.services.subscription_service import SubscriptionService


async def _reload(real_db, subscription_id: int) -> SubscriptionModel:
    async with real_db() as probe:
        result = await probe.execute(
            select(SubscriptionModel).where(SubscriptionModel.id == subscription_id)
        )
        return result.scalar_one()


async def _count(real_db) -> int:
    async with real_db() as probe:
        result = await probe.execute(select(func.count(SubscriptionModel.id)))
        return result.scalar()


async def _seed(real_db, **overrides) -> SubscriptionModel:
    row = SubscriptionModel(
        user_id=1,
        plan_name="premium",
        status=SubscriptionStatus.ACTIVE,
        start_date=datetime.utcnow(),
        expiry_date=datetime.utcnow() + timedelta(days=30),
    )
    for key, value in overrides.items():
        setattr(row, key, value)
    async with real_db() as writer:
        writer.add(row)
        await writer.commit()
        await writer.refresh(row)
    return row


@pytest_asyncio.fixture
async def service(db):
    return SubscriptionService(db)


class TestCreateSubscription:
    @pytest.mark.asyncio
    async def test_persists_a_pending_subscription(self, service, real_db):
        created = await service.create_subscription(user_id=7, duration_days=14)

        stored = await _reload(real_db, created.id)
        assert stored.user_id == 7
        assert stored.status == SubscriptionStatus.PENDING
        assert 13 <= (stored.expiry_date - stored.start_date).days <= 14

    @pytest.mark.asyncio
    async def test_refuses_to_stack_on_an_active_row(self, service, real_db):
        await _seed(real_db, user_id=7, status=SubscriptionStatus.ACTIVE)

        with pytest.raises(SubscriptionError, match="already has active"):
            await service.create_subscription(user_id=7)

        assert await _count(real_db) == 1

    @pytest.mark.asyncio
    async def test_renewal_works_once_access_flipped_the_stale_row(self, service, real_db):
        row = await _seed(
            real_db,
            user_id=7,
            expiry_date=datetime.utcnow() - timedelta(days=1),
        )

        assert await service.check_access(7) is False
        assert (await _reload(real_db, row.id)).status == SubscriptionStatus.EXPIRED

        created = await service.create_subscription(user_id=7)
        assert created.status == SubscriptionStatus.PENDING


class TestActivateSubscription:
    @pytest.mark.asyncio
    async def test_pending_becomes_active_in_the_database(self, service, real_db):
        row = await _seed(real_db, status=SubscriptionStatus.PENDING)

        await service.activate_subscription(row.id)

        assert (await _reload(real_db, row.id)).status == SubscriptionStatus.ACTIVE

    @pytest.mark.asyncio
    async def test_active_cannot_be_activated_again(self, service, real_db):
        row = await _seed(real_db, status=SubscriptionStatus.ACTIVE)

        with pytest.raises(SubscriptionError, match="Cannot activate"):
            await service.activate_subscription(row.id)

        assert (await _reload(real_db, row.id)).status == SubscriptionStatus.ACTIVE

    @pytest.mark.asyncio
    async def test_missing_subscription_raises(self, service):
        with pytest.raises(NotFoundError):
            await service.activate_subscription(4242)


class TestAccess:
    @pytest.mark.asyncio
    async def test_active_unexpired_subscription_grants_access(self, service, real_db):
        await _seed(real_db, status=SubscriptionStatus.ACTIVE)

        assert await service.check_access(1) is True

    @pytest.mark.asyncio
    async def test_pending_subscription_does_not_grant_access(self, service, real_db):
        await _seed(real_db, status=SubscriptionStatus.PENDING)

        assert await service.check_access(1) is False

    @pytest.mark.asyncio
    async def test_no_subscription_does_not_grant_access(self, service):
        assert await service.check_access(1) is False

    @pytest.mark.asyncio
    async def test_expired_access_is_written_back_as_expired(self, service, real_db):
        row = await _seed(
            real_db,
            status=SubscriptionStatus.ACTIVE,
            expiry_date=datetime.utcnow() - timedelta(days=1),
        )

        assert await service.check_access(1) is False

        assert (await _reload(real_db, row.id)).status == SubscriptionStatus.EXPIRED

    @pytest.mark.asyncio
    async def test_another_users_subscription_is_not_readable(self, service, real_db):
        await _seed(real_db, user_id=2, status=SubscriptionStatus.ACTIVE)

        assert await service.check_access(1) is False
        assert await service.get_user_subscription(2) is not None

    @pytest.mark.asyncio
    async def test_two_active_rows_do_not_raise(self, service, real_db):
        """Access checks run over every ACTIVE row; a second one used to blow up."""
        older = await _seed(
            real_db,
            plan_name="premium",
            status=SubscriptionStatus.ACTIVE,
            created_at=datetime.utcnow() - timedelta(hours=2),
        )
        newer = await _seed(
            real_db,
            plan_name="pro",
            status=SubscriptionStatus.ACTIVE,
            created_at=datetime.utcnow() - timedelta(hours=1),
        )

        current = await service.get_user_subscription(1)

        assert current.id == newer.id
        assert current.id != older.id


class TestExpireSubscription:
    @pytest.mark.asyncio
    async def test_active_becomes_expired_in_the_database(self, service, real_db):
        row = await _seed(real_db, status=SubscriptionStatus.ACTIVE)

        await service.expire_subscription(row.id)

        assert (await _reload(real_db, row.id)).status == SubscriptionStatus.EXPIRED

    @pytest.mark.asyncio
    async def test_missing_subscription_raises(self, service):
        with pytest.raises(NotFoundError):
            await service.expire_subscription(4242)
