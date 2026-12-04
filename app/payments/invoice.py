"""Payment service - SQLAlchemy version."""

import logging
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import get_settings
from app.core.enums import Network
from app.models.base import PaymentModel, PaymentStatus
from app.core.exceptions import (
    InsufficientPaymentError,
    NotFoundError,
    PaymentExpiredError,
    PaymentError,
)
from app.payments.addresses import DepositAddressError, derive_deposit_address
from app.payments.tokens import UnknownTokenError, get_token_spec
from app.payments.verifier import PaymentVerifier

logger = logging.getLogger(__name__)


class PaymentService:
    """Handles crypto payment invoicing and verification."""

    def __init__(self, db: AsyncSession, verifier: Optional[PaymentVerifier] = None):
        self.db = db
        self.settings = get_settings()
        self.verifier = verifier if verifier is not None else PaymentVerifier()

    async def create_invoice(
        self,
        user_id: int,
        amount: str,
        token: str,
        network: Network,
    ) -> PaymentModel:
        """Create a payment invoice."""
        network = Network(network)
        try:
            get_token_spec(network, token)
        except UnknownTokenError as exc:
            raise PaymentError(str(exc)) from exc

        expiry = datetime.utcnow() + timedelta(minutes=self.settings.payment.invoice_expiry_minutes)
        address_index = await self._next_deposit_index(user_id)
        try:
            deposit = derive_deposit_address(self.settings.payment.deposit_mnemonic, address_index)
        except DepositAddressError as exc:
            raise PaymentError(str(exc)) from exc

        payment = PaymentModel(
            user_id=user_id,
            amount=amount,
            token=token,
            network=network,
            status=PaymentStatus.PENDING,
            invoice_address=deposit.address,
            address_index=deposit.index,
            expires_at=expiry,
        )
        self.db.add(payment)
        await self.db.commit()
        await self.db.refresh(payment)

        logger.info(
            f"Created invoice {payment.id} for user {user_id}: {amount} {token} on {network.value}"
        )
        return payment

    async def verify_payment(
        self,
        transaction_hash: str,
        user_id: int,
        expected_amount: str,
        token: str,
        network: Network,
    ) -> PaymentModel:
        """Verify a payment transaction."""
        network = Network(network)
        payment = await self._get_payment_by_user(user_id) or await self._get_credited_payment(
            user_id, transaction_hash
        )
        if not payment:
            raise NotFoundError("Payment")

        if payment.status != PaymentStatus.PENDING:
            return payment

        if datetime.utcnow() > payment.expires_at:
            payment.status = PaymentStatus.EXPIRED
            await self.db.commit()
            raise PaymentExpiredError()

        if payment.transaction_hash and payment.transaction_hash != transaction_hash:
            raise PaymentError("Transaction hash mismatch")

        if not self._amounts_equal(expected_amount, payment.amount):
            raise InsufficientPaymentError()

        if payment.transaction_hash == transaction_hash:
            return payment

        if await self._transaction_already_used(transaction_hash, payment.id):
            raise PaymentError("Transaction already credited to another payment")

        # The invoice row, not the caller, decides what a correct payment looks like:
        # trusting expected_amount here would let a payer underpay and still get PAID.
        outcome = await self.verifier.evaluate_transaction(
            tx_hash=transaction_hash,
            network=payment.network,
            expected_amount=payment.amount,
            expected_token=payment.token,
            payment_address=payment.invoice_address,
        )
        if not outcome.verified:
            raise PaymentError(f"Payment not confirmed on-chain: {outcome.reason}")

        payment.status = PaymentStatus.PAID
        payment.transaction_hash = transaction_hash
        payment.confirmations = outcome.confirmations
        await self.db.commit()
        await self.db.refresh(payment)

        logger.info(f"Payment {payment.id} marked as paid")
        return payment

    async def confirm_payment(self, payment_id: int) -> PaymentModel:
        """Confirm payment after required confirmations."""
        payment = await self._get_payment(payment_id)
        if not payment:
            raise NotFoundError("Payment")

        if payment.status != PaymentStatus.PAID:
            raise PaymentError(f"Cannot confirm payment with status {payment.status}")

        payment.status = PaymentStatus.CONFIRMED
        await self.db.commit()
        await self.db.refresh(payment)

        logger.info(f"Payment {payment.id} confirmed")
        return payment

    async def get_invoice(self, invoice_id: int) -> Optional[PaymentModel]:
        """Get invoice by ID."""
        return await self._get_payment(invoice_id)

    async def check_payment_status(self, user_id: int) -> Optional[PaymentModel]:
        """Check pending payment for user."""
        return await self._get_payment_by_user(user_id)

    async def _get_payment(self, payment_id: int) -> Optional[PaymentModel]:
        """Internal method to get payment by ID."""
        result = await self.db.execute(select(PaymentModel).where(PaymentModel.id == payment_id))
        return result.scalar_one_or_none()

    async def _get_payment_by_user(self, user_id: int) -> Optional[PaymentModel]:
        """Internal method to get the newest pending payment for user."""
        result = await self.db.execute(
            select(PaymentModel)
            .where(PaymentModel.user_id == user_id)
            .where(PaymentModel.status == PaymentStatus.PENDING)
            .order_by(PaymentModel.created_at.desc(), PaymentModel.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def _get_credited_payment(
        self, user_id: int, transaction_hash: str
    ) -> Optional[PaymentModel]:
        """The invoice this hash already paid, so a repeat submission says PAID."""
        result = await self.db.execute(
            select(PaymentModel)
            .where(PaymentModel.user_id == user_id)
            .where(PaymentModel.transaction_hash == transaction_hash)
            .where(PaymentModel.status != PaymentStatus.PENDING)
            .order_by(PaymentModel.created_at.desc(), PaymentModel.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def _transaction_already_used(self, transaction_hash: str, payment_id: Optional[int]):
        """Guard against one transaction crediting two invoices."""
        stmt = select(PaymentModel.id).where(PaymentModel.transaction_hash == transaction_hash)
        if payment_id is not None:
            stmt = stmt.where(PaymentModel.id != payment_id)
        result = await self.db.execute(stmt.limit(1))
        return result.first() is not None

    async def _next_deposit_index(self, user_id: int) -> int:
        """Reuse the user's established deposit address, otherwise take the free index."""
        result = await self.db.execute(
            select(PaymentModel.address_index)
            .where(PaymentModel.user_id == user_id)
            .where(PaymentModel.address_index.is_not(None))
            .order_by(PaymentModel.created_at.desc(), PaymentModel.id.desc())
            .limit(1)
        )
        reused = result.scalar_one_or_none()
        if reused is not None:
            return reused

        result = await self.db.execute(
            select(PaymentModel.address_index).order_by(PaymentModel.address_index.desc()).limit(1)
        )
        highest = result.scalar_one_or_none()
        if highest is None:
            return self.settings.payment.deposit_start_index
        return highest + 1

    @staticmethod
    def _amounts_equal(left: str, right: str) -> bool:
        """Compare invoice amounts without string formatting side effects."""
        try:
            return Decimal(str(left)) == Decimal(str(right))
        except (InvalidOperation, ValueError):
            return False
