"""The whole money path in one process: invoice, chain, PAID, CONFIRMED, subscription.

Real SQLite file, real JSON-RPC endpoint over loopback, real `PaymentVerifier` and
`PaymentService`, and the real Celery task wrappers called the way a worker calls them.
Nothing in this file patches a function, and every status is read back through a
session that did not write it.
"""

import asyncio
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.config.settings import PaymentTokenSettings, get_settings
from app.core.enums import Network, PaymentStatus, SubscriptionStatus
from app.core.exceptions import PaymentError
from app.database import manager as manager_module
from app.models.base import PaymentModel, SubscriptionModel
from app.payments.invoice import PaymentService
from app.payments.verifier import PaymentVerifier
from app.tasks.payment_tasks import (
    _activate_subscription,
    _refresh_payment_confirmations,
    activate_subscription_on_payment,
    confirm_payment,
)
from tests.support.payments import TX_HASH, USDC, native_payment, token_payment

AMOUNT = "0.01"


@pytest.fixture
def app_db(tmp_path):
    """The production `DatabaseManager` singleton, aimed at a throwaway file."""
    settings = get_settings()
    saved_path, saved_debug = settings.database.path, settings.debug
    previous = manager_module._db_manager

    settings.database.path = str(tmp_path / "app.db")
    settings.debug = False  # the engine echoes every statement when debug is on
    manager_module._db_manager = None
    db = manager_module.get_db_manager()
    asyncio.run(db.init())
    yield db
    asyncio.run(db.close())
    manager_module._db_manager = previous
    settings.database.path, settings.debug = saved_path, saved_debug


async def _open_subscription(db, user_id: int = 1) -> None:
    now = datetime.utcnow()
    async with db.session() as session:
        session.add(
            SubscriptionModel(
                user_id=user_id,
                plan_name="premium",
                status=SubscriptionStatus.PENDING,
                start_date=now,
                expiry_date=now + timedelta(days=30),
            )
        )


async def _invoice(db, token: str = "ETH", amount: str = AMOUNT):
    async with db.session() as session:
        service = PaymentService(session, verifier=PaymentVerifier())
        return await service.create_invoice(1, amount, token, Network.ARBITRUM)


async def _verify(db, address: str, token: str = "ETH", amount: str = AMOUNT):
    async with db.session() as session:
        service = PaymentService(session, verifier=PaymentVerifier())
        return await service.verify_payment(
            TX_HASH, user_id=1, expected_amount=amount, token=token, network=Network.ARBITRUM
        )


async def _state(db, payment_id: int):
    async with db.session() as session:
        payment = await session.get(PaymentModel, payment_id)
        subscription = (
            await session.execute(
                select(SubscriptionModel).where(SubscriptionModel.user_id == payment.user_id)
            )
        ).scalar_one()
        return payment.status, payment.confirmations, subscription.status


class TestPaidFlow:
    @pytest.mark.asyncio
    async def test_a_confirmed_transfer_ends_with_an_active_subscription(
        self, app_db, chain, payment_settings
    ):
        await _open_subscription(app_db)
        invoice = await _invoice(app_db)
        chain.serve(**native_payment(invoice.invoice_address, 10**16))

        payment = await _verify(app_db, invoice.invoice_address)
        assert payment.status == PaymentStatus.PAID

        outcome = await _refresh_payment_confirmations(payment.id)
        assert outcome == {
            "status": "confirmed",
            "confirmations": 13,
            "payment_id": payment.id,
        }

        activated = await _activate_subscription(payment.user_id, payment.id)
        assert activated["activated"] is True
        assert await _state(app_db, payment.id) == (
            PaymentStatus.CONFIRMED,
            13,
            SubscriptionStatus.ACTIVE,
        )

    @pytest.mark.asyncio
    async def test_a_transfer_to_another_address_credits_nothing(
        self, app_db, chain, payment_settings
    ):
        await _open_subscription(app_db)
        invoice = await _invoice(app_db)
        chain.serve(**native_payment("0x4444444444444444444444444444444444444444", 10**18))

        with pytest.raises(PaymentError, match="not confirmed on-chain"):
            await _verify(app_db, invoice.invoice_address)

        assert await _state(app_db, invoice.id) == (
            PaymentStatus.PENDING,
            0,
            SubscriptionStatus.PENDING,
        )

    @pytest.mark.asyncio
    async def test_a_short_token_transfer_credits_nothing(self, app_db, chain, payment_settings):
        payment_settings.payment.tokens = {
            "arbitrum/usdc": PaymentTokenSettings(contract=USDC, decimals=6)
        }
        await _open_subscription(app_db)
        invoice = await _invoice(app_db, token="USDC", amount="1")
        chain.serve(**token_payment(invoice.invoice_address, 999_999))

        with pytest.raises(PaymentError, match="not confirmed on-chain"):
            await _verify(app_db, invoice.invoice_address, token="USDC", amount="1")

        assert await _state(app_db, invoice.id) == (
            PaymentStatus.PENDING,
            0,
            SubscriptionStatus.PENDING,
        )

    @pytest.mark.asyncio
    async def test_the_beat_task_waits_for_a_hash_the_payer_never_sent(
        self, app_db, chain, payment_settings
    ):
        await _open_subscription(app_db)
        invoice = await _invoice(app_db)

        outcome = await _refresh_payment_confirmations(invoice.id)

        assert outcome["status"] == "awaiting_transaction_hash"
        assert (await _state(app_db, invoice.id))[0] == PaymentStatus.PENDING


class TestCeleryWrappers:
    """The worker calls the sync task bodies; they must not need a running loop."""

    def test_confirm_and_activate_run_as_celery_tasks(self, app_db, chain, payment_settings):
        async def prepare():
            await _open_subscription(app_db)
            invoice = await _invoice(app_db)
            chain.serve(**native_payment(invoice.invoice_address, 10**16))
            payment = await _verify(app_db, invoice.invoice_address)
            return payment.id

        payment_id = asyncio.run(prepare())

        assert confirm_payment(payment_id)["status"] == "confirmed"
        assert activate_subscription_on_payment(1, payment_id)["activated"] is True
        assert asyncio.run(_state(app_db, payment_id)) == (
            PaymentStatus.CONFIRMED,
            13,
            SubscriptionStatus.ACTIVE,
        )
