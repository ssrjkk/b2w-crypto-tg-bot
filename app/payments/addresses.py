"""Deterministic BIP-44 deposit addresses for payment invoices."""

from dataclasses import dataclass

from eth_account import Account

# eth-account keeps BIP-39/BIP-32 derivation behind an opt-in flag because that
# code path is unaudited. Deriving deposit addresses is what this module exists
# for, so the flag is raised here once, loudly, instead of in every caller.
Account.enable_unaudited_hdwallet_features()

# Every network this platform accepts is EVM, so the same BIP-44 coin type (60)
# is used for all of them: one derived address receives on Ethereum, Arbitrum and
# Optimism alike. Index, not network, is what distinguishes deposit addresses.
ETH_COIN_TYPE = 60
MAX_ADDRESS_INDEX = 2**31 - 1


class DepositAddressError(RuntimeError):
    """Raised when a deposit address cannot be derived."""


@dataclass(frozen=True)
class DepositAddress:
    address: str
    index: int
    derivation_path: str


def derive_deposit_address(mnemonic: str, index: int) -> DepositAddress:
    """Derive the deposit address for `index` from the master key.

    Receiving needs no signing capability, but the address must belong to a key
    the platform can actually spend later, which a random hex string never does.
    """
    if not mnemonic or not mnemonic.strip():
        raise DepositAddressError(
            "DEPOSIT_MNEMONIC is not configured; refusing to hand out an unrecoverable address"
        )
    if index < 0 or index > MAX_ADDRESS_INDEX:
        raise DepositAddressError(f"deposit address index {index} is out of range")

    path = f"m/44'/{ETH_COIN_TYPE}'/0'/0/{index}"
    try:
        account = Account.from_mnemonic(mnemonic, account_path=path)
    except ValueError as exc:
        raise DepositAddressError(
            f"DEPOSIT_MNEMONIC is not a valid BIP-39 mnemonic: {exc}"
        ) from exc

    return DepositAddress(address=account.address, index=index, derivation_path=path)
