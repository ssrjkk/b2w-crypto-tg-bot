"""Payment verification against a real JSON-RPC endpoint on loopback.

Nothing in `app.payments.verifier` is patched here: httpx sends the request, the
response is parsed from bytes, and provider failures arrive as HTTP statuses and
JSON-RPC error objects. Only the chain is a fixture.
"""

import pytest

from app.config.settings import PaymentTokenSettings, get_settings
from app.core.enums import Network
from app.payments.verifier import PaymentVerifier, VerificationOutcome, _minimum_base_units
from tests.support.chain import Behaviour

TX_HASH = "0x" + "ab" * 32
DEPOSIT = "0x1111111111111111111111111111111111111111"
OTHER = "0x2222222222222222222222222222222222222222"
USDC = "0x3333333333333333333333333333333333333333"
TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"


def _topic_address(address: str) -> str:
    return "0x" + address[2:].lower().rjust(64, "0")


def _receipt(status="0x1", block="0x64", to=DEPOSIT, logs=None):
    return {
        "status": status,
        "blockNumber": block,
        "to": to,
        "logs": logs if logs is not None else [],
    }


def _native_case(**overrides):
    responses = {
        "eth_getTransactionReceipt": _receipt(),
        "eth_blockNumber": "0x6e",  # height 110, receipt 100 -> 11 confirmations
        "eth_getTransactionByHash": {"to": DEPOSIT, "value": hex(10**16)},
    }
    responses.update(overrides)
    return responses


@pytest.fixture
def rpc_settings(chain):
    """Point the Arbitrum RPC at the loopback endpoint before the verifier reads it."""
    settings = get_settings()
    settings.payment.rpc_url_arbitrum = chain.url
    settings.payment.confirmations_required = 12
    settings.payment.tokens = {"arbitrum/usdc": PaymentTokenSettings(contract=USDC, decimals=6)}
    yield settings
    settings.payment.rpc_url_arbitrum = ""
    settings.payment.confirmations_required = 12
    settings.payment.tokens = {}


@pytest.fixture
def verifier(rpc_settings, chain):
    return PaymentVerifier()


class TestNativePayments:
    @pytest.mark.asyncio
    async def test_matching_transfer_is_verified(self, verifier, chain):
        chain.serve(**_native_case(eth_blockNumber="0x70"))  # height 112 -> 13 confirmations

        ok, confirmations = await verifier.check_transaction(
            TX_HASH, Network.ARBITRUM, "0.01", "ETH", DEPOSIT
        )

        assert ok is True
        assert confirmations == 13

    @pytest.mark.asyncio
    async def test_confirmations_come_from_block_heights(self, verifier, chain):
        """eth_getTransactionReceipt has no `confirmations` field; the old code relied on one."""
        chain.serve(**_native_case())

        outcome = await verifier.evaluate_transaction(
            TX_HASH, Network.ARBITRUM, "0.01", "ETH", DEPOSIT
        )

        assert outcome.confirmations == 11
        assert outcome.verified is False
        assert "12 required confirmations" in outcome.reason

    @pytest.mark.asyncio
    async def test_reverted_transaction_is_rejected(self, verifier, chain):
        chain.serve(**_native_case(eth_getTransactionReceipt=_receipt(status="0x0", block="0x70")))

        outcome = await verifier.evaluate_transaction(
            TX_HASH, Network.ARBITRUM, "0.01", "ETH", DEPOSIT
        )

        assert outcome.verified is False
        assert "reverted" in outcome.reason

    @pytest.mark.asyncio
    async def test_payment_to_another_address_is_rejected(self, verifier, chain):
        chain.serve(
            **_native_case(
                eth_getTransactionReceipt=_receipt(block="0x70"),
                eth_getTransactionByHash={"to": OTHER, "value": hex(10**16)},
            )
        )

        outcome = await verifier.evaluate_transaction(
            TX_HASH, Network.ARBITRUM, "0.01", "ETH", DEPOSIT
        )

        assert outcome.verified is False
        assert f"not {DEPOSIT}" in outcome.reason

    @pytest.mark.asyncio
    async def test_short_payment_is_rejected(self, verifier, chain):
        chain.serve(
            **_native_case(
                eth_getTransactionReceipt=_receipt(block="0x70"),
                eth_getTransactionByHash={"to": DEPOSIT, "value": hex(10**15)},
            )
        )

        outcome = await verifier.evaluate_transaction(
            TX_HASH, Network.ARBITRUM, "0.01", "ETH", DEPOSIT
        )

        assert outcome.verified is False
        assert "need at least 10000000000000000" in outcome.reason

    @pytest.mark.asyncio
    async def test_missing_receipt_is_rejected(self, verifier, chain):
        chain.serve(**_native_case(eth_getTransactionReceipt=None))

        ok, confirmations = await verifier.check_transaction(
            TX_HASH, Network.ARBITRUM, "0.01", "ETH", DEPOSIT
        )

        assert (ok, confirmations) == (False, 0)

    @pytest.mark.asyncio
    async def test_pending_receipt_without_block_is_rejected(self, verifier, chain):
        """A receipt with no blockNumber is not mined, so confirmations cannot exist."""
        chain.serve(
            **_native_case(eth_getTransactionReceipt=_receipt(block=None), eth_blockNumber="0x70")
        )

        outcome = await verifier.evaluate_transaction(
            TX_HASH, Network.ARBITRUM, "0.01", "ETH", DEPOSIT
        )

        assert outcome.verified is False
        assert outcome.confirmations == 0

    @pytest.mark.asyncio
    async def test_unreachable_block_height_is_rejected(self, verifier, chain):
        """Without the chain head, confirmations cannot be counted, so nothing is credited."""
        chain.serve(**_native_case())
        chain.fail("eth_blockNumber", Behaviour.rpc_error("connection refused"))

        outcome = await verifier.evaluate_transaction(
            TX_HASH, Network.ARBITRUM, "0.01", "ETH", DEPOSIT
        )

        assert outcome.verified is False
        assert "connection refused" in outcome.reason

    @pytest.mark.asyncio
    async def test_provider_http_failure_is_not_credited(self, verifier, chain):
        chain.serve(**_native_case())
        chain.fail("eth_getTransactionReceipt", Behaviour.http_status(502))

        outcome = await verifier.evaluate_transaction(
            TX_HASH, Network.ARBITRUM, "0.01", "ETH", DEPOSIT
        )

        assert outcome.verified is False
        assert "RPC eth_getTransactionReceipt failed" in outcome.reason

    @pytest.mark.asyncio
    async def test_non_json_response_is_not_credited(self, verifier, chain):
        """Load balancers answer JSON-RPC proxies with HTML; that is not a payment."""
        chain.serve(**_native_case())
        chain.fail("eth_getTransactionReceipt", Behaviour.garbage("<html>502 Bad Gateway</html>"))

        outcome = await verifier.evaluate_transaction(
            TX_HASH, Network.ARBITRUM, "0.01", "ETH", DEPOSIT
        )

        assert outcome.verified is False
        assert "RPC eth_getTransactionReceipt failed" in outcome.reason

    @pytest.mark.asyncio
    async def test_network_without_rpc_is_rejected(self, verifier, chain):
        chain.serve(**_native_case())

        outcome = await verifier.evaluate_transaction(
            TX_HASH, Network.OPTIMISM, "0.01", "ETH", DEPOSIT
        )

        assert outcome.verified is False
        assert "no RPC URL configured" in outcome.reason
        assert chain.requests == []


class TestRequestHygiene:
    @pytest.mark.asyncio
    async def test_transaction_hash_reaches_the_provider_unchanged(self, verifier, chain):
        chain.serve(**_native_case())

        await verifier.check_transaction(TX_HASH, Network.ARBITRUM, "0.01", "ETH", DEPOSIT)

        assert ("eth_getTransactionReceipt", [TX_HASH]) in chain.requests
        assert chain.methods_called().count("eth_blockNumber") == 1

    @pytest.mark.asyncio
    async def test_empty_hash_is_rejected_before_any_request(self, verifier, chain):
        chain.serve(**_native_case())

        outcome = await verifier.evaluate_transaction("", Network.ARBITRUM, "0.01", "ETH", DEPOSIT)

        assert outcome.verified is False
        assert "hash is empty" in outcome.reason
        assert chain.requests == []


class TestTokenPayments:
    def _transfer_log(self, recipient=DEPOSIT, value=1_000_000, contract=USDC):
        return {
            "address": contract,
            "topics": [TRANSFER_TOPIC, _topic_address(OTHER), _topic_address(recipient)],
            "data": hex(value),
        }

    @pytest.mark.asyncio
    async def test_matching_erc20_transfer_is_verified(self, verifier, chain):
        chain.serve(
            eth_getTransactionReceipt=_receipt(block="0x70", to=USDC, logs=[self._transfer_log()]),
            eth_blockNumber="0x7b",
        )

        ok, confirmations = await verifier.check_transaction(
            TX_HASH, Network.ARBITRUM, "1", "USDC", DEPOSIT
        )

        assert ok is True
        assert confirmations == 12

    @pytest.mark.asyncio
    async def test_unconfigured_token_is_refused_not_guessed(self, verifier, chain):
        chain.serve(**_native_case())

        outcome = await verifier.evaluate_transaction(
            TX_HASH, Network.ARBITRUM, "1", "USDT", DEPOSIT
        )

        assert outcome.verified is False
        assert "not configured in PAYMENT__TOKENS" in outcome.reason

    @pytest.mark.asyncio
    async def test_call_to_another_contract_is_rejected(self, verifier, chain):
        chain.serve(
            eth_getTransactionReceipt=_receipt(block="0x70", to=OTHER, logs=[self._transfer_log()]),
            eth_blockNumber="0x7b",
        )

        outcome = await verifier.evaluate_transaction(
            TX_HASH, Network.ARBITRUM, "1", "USDC", DEPOSIT
        )

        assert outcome.verified is False
        assert "not token contract" in outcome.reason

    @pytest.mark.asyncio
    async def test_transfer_to_another_recipient_is_rejected(self, verifier, chain):
        chain.serve(
            eth_getTransactionReceipt=_receipt(
                block="0x70", to=USDC, logs=[self._transfer_log(recipient=OTHER)]
            ),
            eth_blockNumber="0x7b",
        )

        outcome = await verifier.evaluate_transaction(
            TX_HASH, Network.ARBITRUM, "1", "USDC", DEPOSIT
        )

        assert outcome.verified is False
        assert f"no Transfer of USDC to {DEPOSIT}" in outcome.reason

    @pytest.mark.asyncio
    async def test_short_token_payment_is_rejected(self, verifier, chain):
        chain.serve(
            eth_getTransactionReceipt=_receipt(
                block="0x70", to=USDC, logs=[self._transfer_log(value=999_999)]
            ),
            eth_blockNumber="0x7b",
        )

        outcome = await verifier.evaluate_transaction(
            TX_HASH, Network.ARBITRUM, "1", "USDC", DEPOSIT
        )

        assert outcome.verified is False
        assert "need at least 1000000" in outcome.reason

    @pytest.mark.asyncio
    async def test_log_from_another_token_contract_is_ignored(self, verifier, chain):
        chain.serve(
            eth_getTransactionReceipt=_receipt(
                block="0x70",
                to=USDC,
                logs=[self._transfer_log(contract="0x4444444444444444444444444444444444444444")],
            ),
            eth_blockNumber="0x7b",
        )

        outcome = await verifier.evaluate_transaction(
            TX_HASH, Network.ARBITRUM, "1", "USDC", DEPOSIT
        )

        assert outcome.verified is False
        assert "no Transfer" in outcome.reason

    @pytest.mark.asyncio
    async def test_event_with_extra_indexed_topics_is_ignored(self, verifier, chain):
        """A Transfer-like log with a fourth topic is a different event signature."""
        log = self._transfer_log()
        log["topics"].append(_topic_address(DEPOSIT))
        chain.serve(
            eth_getTransactionReceipt=_receipt(block="0x70", to=USDC, logs=[log]),
            eth_blockNumber="0x7b",
        )

        outcome = await verifier.evaluate_transaction(
            TX_HASH, Network.ARBITRUM, "1", "USDC", DEPOSIT
        )

        assert outcome.verified is False
        assert "no Transfer" in outcome.reason

    @pytest.mark.asyncio
    async def test_receipt_without_transfer_log_is_rejected(self, verifier, chain):
        chain.serve(
            eth_getTransactionReceipt=_receipt(block="0x70", to=USDC, logs=[]),
            eth_blockNumber="0x7b",
        )

        outcome = await verifier.evaluate_transaction(
            TX_HASH, Network.ARBITRUM, "1", "USDC", DEPOSIT
        )

        assert outcome.verified is False
        assert "no Transfer" in outcome.reason

    @pytest.mark.asyncio
    async def test_empty_invoice_address_is_rejected(self, verifier, chain):
        chain.serve(
            eth_getTransactionReceipt=_receipt(block="0x70", to=USDC, logs=[self._transfer_log()]),
            eth_blockNumber="0x7b",
        )

        outcome = await verifier.evaluate_transaction(TX_HASH, Network.ARBITRUM, "1", "USDC", "")

        assert outcome.verified is False
        assert "no payment address" in outcome.reason


class TestAmountParsing:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("amount", ["abc", "", "-1", "0"])
    async def test_unusable_amounts_never_verify(self, verifier, chain, amount):
        chain.serve(**_native_case(eth_getTransactionReceipt=_receipt(block="0x70")))

        outcome = await verifier.evaluate_transaction(
            TX_HASH, Network.ARBITRUM, amount, "ETH", DEPOSIT
        )

        assert outcome.verified is False
        assert "not a positive decimal" in outcome.reason

    @pytest.mark.parametrize(
        "amount,decimals,expected",
        [
            ("0.01", 18, 10**16),
            ("1", 6, 1_000_000),
            ("0.0000001", 6, 1),  # finer than the token rounds up, never down
            ("2.5", 18, 25 * 10**17),
        ],
    )
    def test_minimum_units(self, amount, decimals, expected):
        assert _minimum_base_units(amount, decimals) == expected

    def test_non_positive_amounts_have_no_minimum(self):
        assert _minimum_base_units("0", 18) is None
        assert _minimum_base_units("-5", 18) is None
        assert _minimum_base_units("many", 18) is None


class TestOutcomeShape:
    @pytest.mark.asyncio
    async def test_check_transaction_returns_public_tuple(self, verifier, chain):
        chain.serve(**_native_case())

        result = await verifier.check_transaction(TX_HASH, Network.ARBITRUM, "0.01", "ETH", DEPOSIT)

        assert isinstance(result, tuple)
        assert isinstance(result[0], bool)
        assert isinstance(result[1], int)
        assert isinstance(VerificationOutcome(True, 1, "x").verified, bool)

    @pytest.mark.asyncio
    async def test_get_confirmations_counts_blocks(self, verifier, chain):
        chain.serve(**_native_case())

        assert await verifier.get_confirmations(TX_HASH, Network.ARBITRUM) == 11

    @pytest.mark.asyncio
    async def test_get_confirmations_zero_without_receipt(self, verifier, chain):
        chain.serve(eth_getTransactionReceipt=None, eth_blockNumber="0x6e")

        assert await verifier.get_confirmations(TX_HASH, Network.ARBITRUM) == 0
