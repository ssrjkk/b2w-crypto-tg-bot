"""Token specs used for on-chain payment verification."""

import re
from dataclasses import dataclass
from typing import Optional

from app.config.settings import get_settings
from app.core.enums import Network

ADDRESS_PATTERN = re.compile(r"^0x[0-9a-fA-F]{40}$")
NATIVE_DECIMALS = 18

# Verification of an ERC-20 transfer needs the contract address and its decimals;
# both are operator input, never inferred from the symbol.
NATIVE_SYMBOL_BY_NETWORK: dict[Network, str] = {
    Network.ETHEREUM: "ETH",
    Network.ARBITRUM: "ETH",
    Network.OPTIMISM: "ETH",
}


class UnknownTokenError(ValueError):
    """Raised when a payment token or network has no on-chain definition."""


@dataclass(frozen=True)
class TokenSpec:
    symbol: str
    network: Network
    contract: Optional[str]
    decimals: int

    @property
    def is_native(self) -> bool:
        return self.contract is None


def get_token_spec(network: Network, symbol: str) -> TokenSpec:
    """Resolve a (network, symbol) pair into the spec a payment must match."""
    native_symbol = NATIVE_SYMBOL_BY_NETWORK.get(network)
    if native_symbol is None:
        raise UnknownTokenError(f"network {network.value} has no payment RPC configured")

    if symbol.strip().upper() == native_symbol:
        return TokenSpec(
            symbol=native_symbol,
            network=network,
            contract=None,
            decimals=NATIVE_DECIMALS,
        )

    configured = get_settings().payment.tokens.get(f"{network.value}/{symbol.strip().lower()}")
    if configured is None:
        raise UnknownTokenError(
            f"token {symbol} on {network.value} is not configured in PAYMENT__TOKENS"
        )

    contract = configured.contract.strip()
    if not ADDRESS_PATTERN.match(contract):
        raise UnknownTokenError(
            f"token {symbol} on {network.value} has a malformed contract {contract}"
        )

    return TokenSpec(
        symbol=symbol.strip().upper(),
        network=network,
        contract=contract,
        decimals=configured.decimals,
    )
