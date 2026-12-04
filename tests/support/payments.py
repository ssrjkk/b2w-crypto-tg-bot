"""Chain answers and invoice keys shared by the payment tests.

The payloads are what a provider returns over JSON-RPC: hex quantities, a receipt
without a `confirmations` field, and an ERC-20 Transfer log whose recipient topic is
the invoice address.
"""

import re

# Public BIP-39 test vector; never use it for real deposits.
TEST_MNEMONIC = "abandon " * 11 + "about"
ADDRESS_PATTERN = re.compile(r"^0x[0-9a-fA-F]{40}$")
TX_HASH = "0x" + "cd" * 32
OTHER = "0x2222222222222222222222222222222222222222"
USDC = "0x3333333333333333333333333333333333333333"
TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"

INCLUDED_BLOCK = 100
CHAIN_HEAD = 112  # 13 confirmations, above the configured 12


def native_payment(recipient: str, wei: int) -> dict:
    """A mined native transfer, as a provider would return it."""
    return {
        "eth_getTransactionReceipt": {
            "status": "0x1",
            "blockNumber": hex(INCLUDED_BLOCK),
            "to": recipient,
            "logs": [],
        },
        "eth_getTransactionByHash": {"to": recipient, "value": hex(wei)},
        "eth_blockNumber": hex(CHAIN_HEAD),
    }


def token_payment(recipient: str, units: int, contract: str = USDC, sender: str = OTHER) -> dict:
    topics = [
        TRANSFER_TOPIC,
        "0x" + sender[2:].lower().rjust(64, "0"),
        "0x" + recipient[2:].lower().rjust(64, "0"),
    ]
    return {
        "eth_getTransactionReceipt": {
            "status": "0x1",
            "blockNumber": hex(INCLUDED_BLOCK),
            "to": contract,
            "logs": [{"address": contract, "topics": topics, "data": hex(units)}],
        },
        "eth_blockNumber": hex(CHAIN_HEAD),
    }
