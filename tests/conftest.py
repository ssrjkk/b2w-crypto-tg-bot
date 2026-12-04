"""Fixtures that give the suite real boundaries: an HTTP chain endpoint and a file-backed SQLite database."""

import pytest
import pytest_asyncio

from tests.support.chain import ChainServer
from tests.support.payments import TEST_MNEMONIC


@pytest.fixture
def chain():
    """A JSON-RPC endpoint on loopback; tests never patch the client to reach it."""
    server = ChainServer().start()
    try:
        yield server
    finally:
        server.stop()


@pytest_asyncio.fixture
async def real_db(tmp_path):
    """A file-backed SQLite database with the real schema, shared by every session.

    ``:memory:`` would quietly change what the suite can see: SQLAlchemy gives an
    in-memory URL a ``StaticPool``, so every session reuses one connection and the
    single-connection world hides write-visibility defects. A file plus a real pool
    is what production runs, and it is what the tests below assert against.
    """
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.orm import sessionmaker

    from app.models.base import Base

    url = f"sqlite+aiosqlite:///{tmp_path / 'test.db'}"
    engine = create_async_engine(url, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def db(real_db):
    """One bound session over the real database."""
    async with real_db() as session:
        yield session


@pytest.fixture
def payment_settings(chain):
    """A master key, a required-confirmation count and an RPC URL that resolves."""
    from app.config.settings import get_settings

    settings = get_settings()
    saved = (
        settings.payment.deposit_mnemonic,
        settings.payment.deposit_start_index,
        settings.payment.confirmations_required,
        settings.payment.rpc_url_arbitrum,
        settings.payment.tokens,
    )
    settings.payment.deposit_mnemonic = TEST_MNEMONIC
    settings.payment.deposit_start_index = 0
    settings.payment.confirmations_required = 12
    settings.payment.rpc_url_arbitrum = chain.url
    settings.payment.tokens = {}
    yield settings
    (
        settings.payment.deposit_mnemonic,
        settings.payment.deposit_start_index,
        settings.payment.confirmations_required,
        settings.payment.rpc_url_arbitrum,
        settings.payment.tokens,
    ) = saved
