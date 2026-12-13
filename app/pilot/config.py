"""Shared parsing of the closed pilot's process configuration."""

import re

CHAT_ID_MAX = (1 << 52) - 1
MAX_USERS = 50
TOKEN_PATTERN = re.compile(r"[0-9]+:[A-Za-z0-9_-]+")


def enabled(value: str) -> bool:
    return value.strip().lower() in {"1", "true"}


def parse_allowlist(raw: str) -> frozenset[int]:
    items = [item.strip() for item in raw.split(",")]
    if len(items) > MAX_USERS or any(not re.fullmatch(r"[0-9]{1,16}", item) for item in items):
        raise ValueError("B2W_PILOT_TELEGRAM_IDS requires 1–50 positive numeric IDs")
    ids = frozenset(map(int, items))
    if not all(1 <= uid <= CHAT_ID_MAX for uid in ids):
        raise ValueError("B2W_PILOT_TELEGRAM_IDS contains an invalid ID")
    return ids


def parse_token(raw: str) -> str:
    token = raw.strip()
    if not TOKEN_PATTERN.fullmatch(token):
        raise ValueError("B2W_PILOT_BOT_TOKEN is missing or invalid")
    return token
