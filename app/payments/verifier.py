"""Payment verifier for on-chain confirmation."""

import logging
import math
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Optional, Union

import httpx
from eth_utils import keccak

from app.config.settings import get_settings
from app.core.enums import Network
from app.payments.tokens import TokenSpec, UnknownTokenError, get_token_spec

logger = logging.getLogger(__name__)

TRANSFER_TOPIC = "0x" + keccak(text="Transfer(address,address,uint256)").hex()
SUCCESS_STATUS = "0x1"


class VerificationError(RuntimeError):
    """Raised when the chain state needed to verify a payment is unavailable."""


@dataclass(frozen=True)
class VerificationOutcome:
    verified: bool
    confirmations: int
    reason: str


def _as_int(raw: Any, default: Optional[int] = None) -> Optional[int]:
    """Decode a hex quantity from an RPC response."""
    if raw is None:
        return default
    if isinstance(raw, int):
        return raw
    try:
        return int(str(raw), 16)
    except ValueError:
        return default


def _address_from_topic(topic: str) -> Optional[str]:
    """Read the address packed into a 32-byte indexed event topic."""
    if not isinstance(topic, str):
        return None
    body = topic.lower().removeprefix("0x")
    if len(body) != 64:
        return None
    return "0x" + body[-40:]


def _minimum_base_units(amount: str, decimals: int) -> Optional[int]:
    """Smallest on-chain unit count that satisfies `amount`, rounded up."""
    try:
        value = Decimal(str(amount).strip())
    except (InvalidOperation, ValueError):
        return None
    if value <= 0:
        return None
    return math.ceil(value.scaleb(decimals))


class PaymentVerifier:
    """Verifies crypto payments on-chain."""

    def __init__(self):
        self.settings = get_settings()
        self._rpc_urls = {
            Network.ETHEREUM: self.settings.payment.rpc_url_eth,
            Network.ARBITRUM: self.settings.payment.rpc_url_arbitrum,
            Network.OPTIMISM: self.settings.payment.rpc_url_optimism,
        }

    async def check_transaction(
        self,
        tx_hash: str,
        network: Network,
        expected_amount: str,
        expected_token: str,
        payment_address: str,
    ) -> tuple[bool, int]:
        """Check that a transaction really paid `payment_address` the expected sum."""
        outcome = await self.evaluate_transaction(
            tx_hash, network, expected_amount, expected_token, payment_address
        )
        return outcome.verified, outcome.confirmations

    async def evaluate_transaction(
        self,
        tx_hash: str,
        network: Network,
        expected_amount: str,
        expected_token: str,
        payment_address: str,
    ) -> VerificationOutcome:
        """Same verdict as `check_transaction`, plus the reason behind it."""
        rpc_url = self._rpc_urls.get(network)
        if not rpc_url:
            return self._reject(f"no RPC URL configured for {network.value}")

        if not tx_hash:
            return self._reject("transaction hash is empty")

        resolved = self._resolve_requirement(network, expected_amount, expected_token)
        if isinstance(resolved, VerificationOutcome):
            return resolved
        spec, minimum = resolved

        try:
            async with httpx.AsyncClient() as client:
                return await self._assess(client, rpc_url, tx_hash, spec, minimum, payment_address)
        except VerificationError as exc:
            logger.error(str(exc))
            return VerificationOutcome(False, 0, str(exc))
        except Exception as exc:
            logger.error(f"Failed to verify transaction {tx_hash}: {exc}")
            return VerificationOutcome(False, 0, f"verification failed: {exc}")

    def _reject(self, reason: str) -> VerificationOutcome:
        logger.warning(reason)
        return VerificationOutcome(False, 0, reason)

    def _resolve_requirement(
        self, network: Network, expected_amount: str, expected_token: str
    ) -> Union[VerificationOutcome, tuple[TokenSpec, int]]:
        """Turn the invoice into on-chain requirements, or say why it cannot be done."""
        try:
            spec = get_token_spec(network, expected_token)
        except UnknownTokenError as exc:
            return self._reject(str(exc))

        minimum = _minimum_base_units(expected_amount, spec.decimals)
        if minimum is None:
            return self._reject(f"expected amount {expected_amount!r} is not a positive decimal")

        return spec, minimum

    async def _assess(
        self,
        client: httpx.AsyncClient,
        rpc_url: str,
        tx_hash: str,
        spec: TokenSpec,
        minimum: int,
        payment_address: str,
    ) -> VerificationOutcome:
        """Ask the chain whether this transaction actually settled the invoice."""
        receipt = await self._query(client, rpc_url, "eth_getTransactionReceipt", [tx_hash])
        if not receipt:
            reason = f"transaction {tx_hash} has no receipt yet"
            logger.info(reason)
            return VerificationOutcome(False, 0, reason)

        confirmations = await self._confirmations(client, rpc_url, receipt)

        if str(receipt.get("status", "")).lower() not in (SUCCESS_STATUS, "0x01"):
            return VerificationOutcome(
                False,
                confirmations,
                f"transaction reverted (status={receipt.get('status')})",
            )

        if not payment_address:
            return VerificationOutcome(False, confirmations, "invoice has no payment address")

        if spec.is_native:
            ok, reason = await self._matches_native_payment(
                client, rpc_url, tx_hash, receipt, payment_address, minimum
            )
        else:
            ok, reason = self._matches_token_transfer(receipt, spec, payment_address, minimum)

        if not ok:
            return VerificationOutcome(False, confirmations, reason)

        required = self.settings.payment.confirmations_required
        if confirmations < required:
            return VerificationOutcome(
                False,
                confirmations,
                f"only {confirmations} of {required} required confirmations",
            )

        return VerificationOutcome(True, confirmations, "payment matched on-chain")

    async def get_confirmations(self, tx_hash: str, network: Network) -> int:
        """Get current confirmation count for transaction."""
        rpc_url = self._rpc_urls.get(network)
        if not rpc_url:
            return 0

        try:
            async with httpx.AsyncClient() as client:
                receipt = await self._query(client, rpc_url, "eth_getTransactionReceipt", [tx_hash])
                if not receipt or receipt.get("blockNumber") is None:
                    return 0
                return await self._confirmations(client, rpc_url, receipt)
        except Exception as exc:
            logger.error(f"Failed to get confirmations for {tx_hash}: {exc}")
            return 0

    async def _confirmations(self, client: httpx.AsyncClient, rpc_url: str, receipt: dict) -> int:
        """Confirmations implied by block height: eth_getTransactionReceipt has no such field."""
        included = _as_int(receipt.get("blockNumber"))
        if included is None:
            return 0
        latest = _as_int(await self._query(client, rpc_url, "eth_blockNumber", []))
        if latest is None:
            raise VerificationError(
                "RPC did not return eth_blockNumber; cannot count confirmations"
            )
        return max(latest - included + 1, 0)

    async def _matches_native_payment(
        self,
        client: httpx.AsyncClient,
        rpc_url: str,
        tx_hash: str,
        receipt: dict,
        payment_address: str,
        minimum: int,
    ) -> tuple[bool, str]:
        tx = await self._query(client, rpc_url, "eth_getTransactionByHash", [tx_hash])
        if not tx:
            return False, f"transaction {tx_hash} not found by hash"

        recipient = (tx.get("to") or "").lower()
        if recipient != payment_address.lower():
            return False, f"transaction paid {recipient or 'a contract'}, not {payment_address}"

        value = _as_int(tx.get("value"), 0) or 0
        if value < minimum:
            return False, f"sent {value} wei, need at least {minimum}"
        return True, "payment matched on-chain"

    def _matches_token_transfer(
        self,
        receipt: dict,
        spec: TokenSpec,
        payment_address: str,
        minimum: int,
    ) -> tuple[bool, str]:
        contract = (spec.contract or "").lower()
        if (receipt.get("to") or "").lower() != contract:
            return False, f"transaction called {receipt.get('to')}, not token contract {contract}"

        for log in receipt.get("logs") or []:
            if (log.get("address") or "").lower() != contract:
                continue
            topics = log.get("topics") or []
            if len(topics) != 3 or topics[0].lower() != TRANSFER_TOPIC:
                continue
            recipient = _address_from_topic(topics[2])
            if recipient != payment_address.lower():
                continue
            value = _as_int(log.get("data"), 0) or 0
            if value >= minimum:
                return True, "payment matched on-chain"
            return False, f"sent {value} base units, need at least {minimum}"

        return False, f"no Transfer of {spec.symbol} to {payment_address} in this receipt"

    async def _query(
        self,
        client: httpx.AsyncClient,
        rpc_url: str,
        method: str,
        params: list,
    ) -> Optional[Any]:
        """Call one JSON-RPC method and return its `result`."""
        payload = {"jsonrpc": "2.0", "method": method, "params": params, "id": 1}
        try:
            response = await client.post(rpc_url, json=payload, timeout=30.0)
            response.raise_for_status()
            data = response.json()
        except Exception as exc:
            raise VerificationError(f"RPC {method} failed: {exc}") from exc

        if data.get("error"):
            raise VerificationError(f"RPC {method} returned error: {data['error']}")
        return data.get("result")
