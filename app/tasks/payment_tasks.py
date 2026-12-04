"""Background payment tasks."""

import asyncio
import logging
from datetime import datetime

from celery import shared_task

logger = logging.getLogger(__name__)


async def _expire_pending_payments() -> dict:
    from app.database.manager import get_db_manager
    from app.models.base import PaymentModel, PaymentStatus
    from sqlalchemy import update

    db = get_db_manager()
    now = datetime.utcnow()

    async with db.session() as session:
        stmt = (
            update(PaymentModel)
            .where(PaymentModel.status == PaymentStatus.PENDING)
            .where(PaymentModel.expires_at < now)
            .values(status=PaymentStatus.EXPIRED)
        )
        result = await session.execute(stmt)

        return {
            "expired": result.rowcount,
            "timestamp": datetime.utcnow().isoformat(),
        }


async def _refresh_payment_confirmations(payment_id: int) -> dict:
    from app.config.settings import get_settings
    from app.database.manager import get_db_manager
    from app.models.base import PaymentModel, PaymentStatus
    from app.payments.verifier import PaymentVerifier
    from sqlalchemy import select

    settings = get_settings()
    verifier = PaymentVerifier()
    db = get_db_manager()

    async with db.session() as session:
        result = await session.execute(select(PaymentModel).where(PaymentModel.id == payment_id))
        payment = result.scalar_one_or_none()

        if not payment:
            return {"error": "Payment not found"}

        if payment.status not in (PaymentStatus.PENDING, PaymentStatus.PAID):
            return {"status": payment.status.value, "payment_id": payment_id}

        if not payment.transaction_hash:
            return {"status": "awaiting_transaction_hash", "payment_id": payment_id}

        confirmations = await verifier.get_confirmations(payment.transaction_hash, payment.network)
        payment.confirmations = confirmations

        if confirmations < settings.payment.confirmations_required:
            await session.commit()
            return {
                "status": "pending_confirmations",
                "confirmations": confirmations,
                "payment_id": payment_id,
            }

        payment.status = PaymentStatus.CONFIRMED
        await session.commit()
        return {
            "status": "confirmed",
            "confirmations": confirmations,
            "payment_id": payment_id,
        }


async def _activate_subscription(user_id: int, payment_id: int) -> dict:
    from app.database.manager import get_db_manager
    from app.models.base import SubscriptionModel, SubscriptionStatus
    from sqlalchemy import update

    db = get_db_manager()

    async with db.session() as session:
        stmt = (
            update(SubscriptionModel)
            .where(SubscriptionModel.user_id == user_id)
            .where(SubscriptionModel.status == SubscriptionStatus.PENDING)
            .values(status=SubscriptionStatus.ACTIVE)
        )
        result = await session.execute(stmt)

        return {
            "activated": result.rowcount > 0,
            "user_id": user_id,
            "payment_id": payment_id,
        }


@shared_task(bind=True, max_retries=3)
def check_expired_payments(self) -> dict:
    """Check and expire pending payments."""
    try:
        return asyncio.run(_expire_pending_payments())
    except Exception as e:
        logger.error(f"Error checking expired payments: {e}")
        self.retry(countdown=60)


@shared_task(bind=True, max_retries=3)
def confirm_payment(self, payment_id: int) -> dict:
    """Confirm payment once the chain reports enough confirmations."""
    try:
        return asyncio.run(_refresh_payment_confirmations(payment_id))
    except Exception as e:
        logger.error(f"Error confirming payment: {e}")
        self.retry(countdown=30)


@shared_task
def activate_subscription_on_payment(user_id: int, payment_id: int) -> dict:
    """Activate subscription after payment confirmation."""
    try:
        return asyncio.run(_activate_subscription(user_id, payment_id))
    except Exception as e:
        logger.error(f"Error activating subscription: {e}")
        return {"error": str(e)}
