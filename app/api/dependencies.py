"""FastAPI application dependencies."""

from typing import Optional

from app.config.settings import get_settings


class Database:
    """Simple async database wrapper for SQLite."""

    def __init__(self, path: str = "data/platform.db"):
        import aiosqlite

        self.path = path
        self._conn: Optional[aiosqlite.Connection] = None

    async def connect(self) -> None:
        """Initialize database connection."""
        import aiosqlite

        self._conn = await aiosqlite.connect(self.path)
        await self._create_tables()

    async def disconnect(self) -> None:
        """Close database connection."""
        if self._conn:
            await self._conn.close()

    async def execute(self, query: str, params: tuple = ()):
        """Execute a query."""
        if not self._conn:
            raise RuntimeError("Database not connected")
        return await self._conn.execute(query, params)

    async def fetchone(self, query: str, params: tuple = ()):
        """Fetch one row."""
        if not self._conn:
            raise RuntimeError("Database not connected")
        cursor = await self._conn.execute(query, params)
        row = await cursor.fetchone()
        if row:
            columns = [desc[0] for desc in cursor.description]
            return dict(zip(columns, row))
        return None

    async def fetchall(self, query: str, params: tuple = ()):
        """Fetch all rows."""
        if not self._conn:
            raise RuntimeError("Database not connected")
        cursor = await self._conn.execute(query, params)
        rows = await cursor.fetchall()
        if rows:
            columns = [desc[0] for desc in cursor.description]
            return [dict(zip(columns, row)) for row in rows]
        return []

    async def commit(self) -> None:
        """Commit transaction."""
        if self._conn:
            await self._conn.commit()

    async def _create_tables(self) -> None:
        """Create the schema from the SQLAlchemy models, which are the only source of it.

        This class used to carry its own `CREATE TABLE` text and the copies had already
        diverged: it wrote `dashboard_events.metadata` where the model reads
        `event_metadata`, so every dashboard event failed on the entry point that
        initializes here, and `risk_limits` was missing altogether.
        """
        from sqlalchemy.ext.asyncio import create_async_engine

        from app.models.base import Base

        url = self.path
        if not url.startswith("postgresql"):
            url = f"sqlite+aiosqlite:///{url}"
        engine = create_async_engine(url)
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
        finally:
            await engine.dispose()


_db_instance: Optional[Database] = None


async def get_database() -> Database:
    """Get database instance."""
    global _db_instance
    if _db_instance is None:
        settings = get_settings()
        _db_instance = Database(settings.database.path)
        await _db_instance.connect()
    return _db_instance
