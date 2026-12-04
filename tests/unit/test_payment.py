"""Payment flow against a real SQLite database and a real JSON-RPC endpoint.

No mock appears in this file. Rows are committed to a file-backed database and
read back through a second session, and the on-chain answer arrives over HTTP from
`tests.support.chain`, so a regression in the SQL, the commit, the transport or the
verdict shows up here. The invoice-derived deposit address is used as the chain
recipient, which is what the flow must accept and nothing else.
"""

from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.config.settings import PaymentTokenSettings, get_settings
from app.core.enums import Network, PaymentStatus
from app.core.exceptions import (
    InsufficientPaymentError,
    PaymentError,
    PaymentExpiredError,
)
from app.models.base import PaymentModel
from app.payments.addresses import derive_deposit_address
from app.payments.invoice import PaymentService
from app.payments.verifier import PaymentVerifier
from tests.support.payments import (
    ADDRESS_PATTERN,
    INCLUDED_BLOCK,
    OTHER,
    TEST_MNEMONIC,
    TX_HASH,
    USDC,
    native_payment as _native_payment,
    token_payment as _token_payment,
)


@pytest_asyncio.fixture
async def service(db, payment_settings):
    return PaymentService(db, verifier=PaymentVerifier())


async def _reload(real_db, payment_id: int) -> PaymentModel:
    """Read the row back through a second session, so a missing commit is visible."""
    async with real_db() as probe:
        result = await probe.execute(select(PaymentModel).where(PaymentModel.id == payment_id))
        row = result.scalar_one()
        await probe.commit()
        return row


async def _seed(real_db, **overrides) -> PaymentModel:
    row = PaymentModel(
        user_id=1,
        amount="0.01",
        token="ETH",
        network=Network.ARBITRUM,
        status=PaymentStatus.PENDING,
        invoice_address=derive_deposit_address(TEST_MNEMONIC, 0).address,
        address_index=0,
        expires_at=datetime.utcnow() + timedelta(minutes=30),
    )
    for key, value in overrides.items():
        setattr(row, key, value)
    async with real_db() as writer:
        writer.add(row)
        await writer.commit()
        await writer.refresh(row)
    return row


class TestCreateInvoice:
    @pytest.mark.asyncio
    async def test_derives_a_real_address_and_persists_it(self, service, real_db):
        invoice = await service.create_invoice(
            user_id=1, amount="0.01", token="ETH", network=Network.ARBITRUM
        )

        stored = await _reload(real_db, invoice.id)
        assert ADDRESS_PATTERN.match(stored.invoice_address), stored.invoice_address
        assert stored.invoice_address == derive_deposit_address(TEST_MNEMONIC, 0).address
        assert stored.address_index == 0
        assert stored.status == PaymentStatus.PENDING
        assert stored.transaction_hash is None

    @pytest.mark.asyncio
    async def test_reuses_the_users_established_address(self, service):
        first = await service.create_invoice(1, "0.01", "ETH", Network.ARBITRUM)
        second = await service.create_invoice(1, "0.02", "ETH", Network.ARBITRUM)

        assert second.invoice_address == first.invoice_address
        assert second.address_index == first.address_index

    @pytest.mark.asyncio
    async def test_a_different_user_gets_a_different_index(self, service):
        first = await service.create_invoice(1, "0.01", "ETH", Network.ARBITRUM)
        second = await service.create_invoice(2, "0.01", "ETH", Network.ARBITRUM)

        assert second.address_index == first.address_index + 1
        assert second.invoice_address != first.invoice_address

    @pytest.mark.asyncio
    async def test_accepts_network_as_string(self, service):
        invoice = await service.create_invoice(1, "0.01", "ETH", "arbitrum")

        assert invoice.network is Network.ARBITRUM

    @pytest.mark.asyncio
    async def test_refuses_without_a_master_key(self, service, payment_settings):
        payment_settings.payment.deposit_mnemonic = ""

        with pytest.raises(PaymentError, match="DEPOSIT_MNEMONIC"):
            await service.create_invoice(1, "0.01", "ETH", Network.ARBITRUM)

    @pytest.mark.asyncio
    async def test_refuses_unconfigured_token(self, service):
        with pytest.raises(PaymentError, match="not configured"):
            await service.create_invoice(1, "0.01", "USDT", Network.ARBITRUM)

    @pytest.mark.asyncio
    async def test_refuses_network_without_rpc(self, service):
        with pytest.raises(PaymentError, match="no payment RPC"):
            await service.create_invoice(1, "0.01", "BNB", Network.BSC)


class TestVerifyPayment:
    @pytest.mark.asyncio
    async def test_marks_paid_only_after_on_chain_match(self, service, real_db, chain):
        invoice = await service.create_invoice(1, "0.01", "ETH", Network.ARBITRUM)
        chain.serve(**_native_payment(invoice.invoice_address, 10**16))

        payment = await service.verify_payment(
            TX_HASH, user_id=1, expected_amount="0.01", token="ETH", network=Network.ARBITRUM
        )

        stored = await _reload(real_db, payment.id)
        assert stored.status == PaymentStatus.PAID
        assert stored.transaction_hash == TX_HASH
        assert stored.confirmations == 13
        assert ("eth_getTransactionReceipt", [TX_HASH]) in chain.requests

    @pytest.mark.asyncio
    async def test_chain_saying_no_leaves_the_row_pending(self, service, real_db, chain):
        invoice = await service.create_invoice(1, "0.01", "ETH", Network.ARBITRUM)
        chain.serve(**_native_payment(invoice.invoice_address, 10**15))  # one tenth of the due sum

        with pytest.raises(PaymentError, match="not confirmed on-chain"):
            await service.verify_payment(
                TX_HASH, user_id=1, expected_amount="0.01", token="ETH", network=Network.ARBITRUM
            )

        stored = await _reload(real_db, invoice.id)
        assert stored.status == PaymentStatus.PENDING
        assert stored.transaction_hash is None

    @pytest.mark.asyncio
    async def test_payment_to_another_address_is_not_credited(self, service, real_db, chain):
        invoice = await service.create_invoice(1, "0.01", "ETH", Network.ARBITRUM)
        chain.serve(**_native_payment(OTHER, 10**18))

        with pytest.raises(PaymentError, match="not confirmed on-chain"):
            await service.verify_payment(
                TX_HASH, user_id=1, expected_amount="0.01", token="ETH", network=Network.ARBITRUM
            )

        stored = await _reload(real_db, invoice.id)
        assert stored.status == PaymentStatus.PENDING

    @pytest.mark.asyncio
    async def test_too_few_confirmations_is_not_credited(self, service, real_db, chain):
        invoice = await service.create_invoice(1, "0.01", "ETH", Network.ARBITRUM)
        answers = _native_payment(invoice.invoice_address, 10**16)
        answers["eth_blockNumber"] = hex(INCLUDED_BLOCK + 5)
        chain.serve(**answers)

        with pytest.raises(PaymentError, match="not confirmed on-chain"):
            await service.verify_payment(
                TX_HASH, user_id=1, expected_amount="0.01", token="ETH", network=Network.ARBITRUM
            )

        assert (await _reload(real_db, invoice.id)).status == PaymentStatus.PENDING

    @pytest.mark.asyncio
    async def test_underpayment_claim_cannot_shrink_the_required_amount(
        self, service, real_db, chain
    ):
        """The invoice decides the amount, not whatever the caller passes as expected."""
        invoice = await service.create_invoice(1, "0.01", "ETH", Network.ARBITRUM)
        chain.serve(**_native_payment(invoice.invoice_address, 10**15))

        with pytest.raises(InsufficientPaymentError):
            await service.verify_payment(
                TX_HASH,
                user_id=1,
                expected_amount="0.0000001",
                token="ETH",
                network=Network.ARBITRUM,
            )

        assert chain.requests == []
        assert (await _reload(real_db, invoice.id)).status == PaymentStatus.PENDING

    @pytest.mark.asyncio
    async def test_rejects_transaction_already_credited_elsewhere(self, service, real_db, chain):
        paid = await _seed(
            real_db,
            user_id=1,
            status=PaymentStatus.PAID,
            transaction_hash=TX_HASH,
            address_index=0,
            invoice_address=derive_deposit_address(TEST_MNEMONIC, 0).address,
        )
        other = await _seed(
            real_db,
            user_id=2,
            address_index=1,
            invoice_address=derive_deposit_address(TEST_MNEMONIC, 1).address,
        )
        chain.serve(**_native_payment(other.invoice_address, 10**16))

        with pytest.raises(PaymentError, match="already credited"):
            await service.verify_payment(
                TX_HASH, user_id=2, expected_amount="0.01", token="ETH", network=Network.ARBITRUM
            )

        assert chain.requests == []
        assert (await _reload(real_db, other.id)).status == PaymentStatus.PENDING
        assert paid.status == PaymentStatus.PAID

    @pytest.mark.asyncio
    async def test_wrong_hash_for_a_recorded_transaction(self, service, real_db, chain):
        invoice = await _seed(
            real_db, user_id=3, transaction_hash="0x" + "ee" * 32, address_index=2
        )

        with pytest.raises(PaymentError, match="hash mismatch"):
            await service.verify_payment(
                TX_HASH, user_id=3, expected_amount="0.01", token="ETH", network=Network.ARBITRUM
            )

        assert chain.requests == []
        assert (await _reload(real_db, invoice.id)).transaction_hash == "0x" + "ee" * 32

    @pytest.mark.asyncio
    async def test_repeat_of_the_same_hash_is_idempotent(self, service, real_db, chain):
        invoice = await service.create_invoice(1, "0.01", "ETH", Network.ARBITRUM)
        chain.serve(**_native_payment(invoice.invoice_address, 10**16))
        await service.verify_payment(
            TX_HASH, user_id=1, expected_amount="0.01", token="ETH", network=Network.ARBITRUM
        )
        requests_before = list(chain.requests)

        again = await service.verify_payment(
            TX_HASH, user_id=1, expected_amount="0.01", token="ETH", network=Network.ARBITRUM
        )

        assert again.status == PaymentStatus.PAID
        assert chain.requests == requests_before

    @pytest.mark.asyncio
    async def test_expired_invoice_is_marked_expired(self, service, real_db, chain):
        invoice = await _seed(
            real_db, user_id=4, expires_at=datetime.utcnow() - timedelta(minutes=1)
        )
        chain.serve(**_native_payment(invoice.invoice_address, 10**16))

        with pytest.raises(PaymentExpiredError):
            await service.verify_payment(
                TX_HASH, user_id=4, expected_amount="0.01", token="ETH", network=Network.ARBITRUM
            )

        assert (await _reload(real_db, invoice.id)).status == PaymentStatus.EXPIRED

    @pytest.mark.asyncio
    async def test_two_pending_invoices_do_not_raise(self, service, real_db):
        """`scalar_one_or_none` over all PENDING rows used to blow up here."""
        older = await _seed(real_db, user_id=5)
        newer = await _seed(
            real_db, user_id=5, amount="0.02", created_at=datetime.utcnow() + timedelta(minutes=1)
        )

        current = await service.check_payment_status(user_id=5)

        assert current.id == newer.id
        assert current.id != older.id

    @pytest.mark.asyncio
    async def test_erc20_payment_is_credited_on_an_exact_transfer(self, service, real_db, chain):
        payment_settings = get_settings()
        payment_settings.payment.tokens = {
            "arbitrum/usdc": PaymentTokenSettings(contract=USDC, decimals=6)
        }
        invoice = await service.create_invoice(1, "1", "USDC", Network.ARBITRUM)
        chain.serve(**_token_payment(invoice.invoice_address, 1_000_000))

        payment = await service.verify_payment(
            TX_HASH, user_id=1, expected_amount="1", token="USDC", network=Network.ARBITRUM
        )

        assert (await _reload(real_db, payment.id)).status == PaymentStatus.PAID

    @pytest.mark.asyncio
    async def test_erc20_short_transfer_is_not_credited(self, service, real_db, chain):
        payment_settings = get_settings()
        payment_settings.payment.tokens = {
            "arbitrum/usdc": PaymentTokenSettings(contract=USDC, decimals=6)
        }
        invoice = await service.create_invoice(1, "1", "USDC", Network.ARBITRUM)
        chain.serve(**_token_payment(invoice.invoice_address, 999_999))

        with pytest.raises(PaymentError, match="not confirmed on-chain"):
            await service.verify_payment(
                TX_HASH, user_id=1, expected_amount="1", token="USDC", network=Network.ARBITRUM
            )

        assert (await _reload(real_db, invoice.id)).status == PaymentStatus.PENDING


class TestConfirmPayment:
    @pytest.mark.asyncio
    async def test_paid_becomes_confirmed(self, service, real_db):
        invoice = await _seed(real_db, status=PaymentStatus.PAID, transaction_hash=TX_HASH)

        await service.confirm_payment(invoice.id)

        assert (await _reload(real_db, invoice.id)).status == PaymentStatus.CONFIRMED

    @pytest.mark.asyncio
    async def test_pending_cannot_be_confirmed(self, service, real_db):
        invoice = await _seed(real_db)

        with pytest.raises(PaymentError, match="Cannot confirm"):
            await service.confirm_payment(invoice.id)

        assert (await _reload(real_db, invoice.id)).status == PaymentStatus.PENDING

    @pytest.mark.asyncio
    async def test_missing_invoice_raises(self, service):
        with pytest.raises(Exception):
            await service.confirm_payment(4242)
